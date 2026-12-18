"""The common track interface: every built-in track is registered, and a new benchmark plugs in
without any change to the runner (freeze, baselines, rounds, isolated grading, report, reproduction)."""
from __future__ import annotations

import json
import random
import types
from pathlib import Path

import pytest

from solaceo_autonomous.campaign import runner, tracks
from solaceo_autonomous.campaign.budget import Budget
from solaceo_autonomous.campaign.core import CampaignError, write_json
from solaceo_autonomous.campaign.providers import ScriptedModel
from solaceo_autonomous.campaign.worker import handle

SCHEMA = {"type": "object", "properties": {"answer": {"type": "integer"}}, "required": ["answer"]}


class InProcessBackend:
    name = "in-process-test"

    def run(self, job, timeout_s):
        if job["kind"] == "probe_network":
            return {"network": False}, 0.0
        return json.loads(json.dumps(handle(job))), 0.0


def _toy_module() -> types.ModuleType:
    """A sums benchmark: the model slips on multiples of three; an exact-arithmetic check fixes it."""
    m = types.ModuleType("toy_sums")
    m.NAME, m.PHASE, m.DIMENSION = "toy_sums", 8, "tool_use"
    m.TASK_OUTPUT_TOKENS, m.BASELINE_ARM = 400, "direct"
    m.INCUMBENT = {"check": False}
    m.CANDIDATES = [("check", True, {"wrong"}, 0)]

    def freeze(sources, inputs, grader, seed, size):
        rng = random.Random(seed)
        groups, labels = {}, {}
        for group, n in (size or {"dev": 6, "A": 30, "B": 30}).items():
            groups[group] = {}
            for i in range(n):
                a, b = rng.randrange(100), rng.randrange(100)
                tid = f"{group}-{i}"
                groups[group][tid] = {"a": a, "b": b}
                labels[tid] = a + b
        write_json(inputs / "tasks.json", {"groups": groups})
        write_json(grader / "labels.json", labels)
        return {"upstream": {"name": "toy sums", "revision": "1", "authors": "test"},
                "splits": {g: sorted(rows) for g, rows in groups.items()}}

    def run_task(task, arm, options, call, prepared, root):
        reply = json.loads(call(f"What is {task['a']} + {task['b']}?", SCHEMA, 200))
        if options.get("check"):  # the tool: exact arithmetic overrides the model
            return {"answer": task["a"] + task["b"], "model_answer": reply["answer"]}
        return {"answer": reply["answer"]}

    def grade_in_worker(job):
        return {arm: {t: {"correct": a.get("answer") == job["labels"][t],
                          "category": "ok" if a.get("answer") == job["labels"][t] else "wrong"}
                      for t, a in answers.items()} for arm, answers in job["answers"].items()}

    m.freeze, m.run_task, m.grade_in_worker = freeze, run_task, grade_in_worker
    m.exposure_strings = lambda labels: {}
    m.regression_ok = lambda inc, cand: (all(cand[t]["correct"] for t in inc if inc[t]["correct"]), "ok")
    m.options_key = lambda options: "check" if options.get("check") else "plain"
    return m


@pytest.fixture()
def toy_track():
    track = tracks.register(tracks.Track(_toy_module()))
    track.sources = ("toy_seed_ok",)
    yield track
    tracks.unregister("toy_sums")


def _slip(prompt, schema):
    import re
    a, b = map(int, re.search(r"What is (\d+) \+ (\d+)\?", prompt).groups())
    return {"answer": a + b + (1 if (a + b) % 3 == 0 else 0)}


def test_every_builtin_track_is_registered_with_required_constants():
    assert {"proofwriter", "quixbugs", "planbench_world", "planbench_long", "planbench_research"} <= set(tracks.TRACKS)
    for name, track in tracks.TRACKS.items():
        assert track.name == name and track.PHASE in range(1, 11) and track.sources


def test_register_rejects_duplicates_and_incomplete_modules():
    with pytest.raises(CampaignError, match="already registered"):
        tracks.register(tracks.ProofWriterTrack(tracks.proofwriter))
    with pytest.raises(CampaignError, match="lacks"):
        tracks.register(tracks.Track(types.SimpleNamespace(NAME="half")))


def test_new_track_runs_end_to_end_without_runner_changes(tmp_path: Path, toy_track):
    root = tmp_path / "c"
    backend = InProcessBackend()
    manifest = runner.freeze_campaign(
        root, name="toy", seed=3, proofwriter_archive=None, quixbugs_repo=None, original_manifest=None,
        run_job=lambda j: backend.run(j, 60)[0], model_id="claude-haiku-5-5",
        track_caps={"toy_sums": {"paid_usd": "1", "modal_usd": "1"}}, extra_sources={"toy_seed_ok": True})
    assert list(manifest["tracks"]) == ["toy_sums"]
    ctx = runner.Context(root=root, manifest=manifest, model=ScriptedModel(_slip, model_id="claude-haiku-5-5"),
                         backend=backend, budget=Budget({}, {"toy_sums": {"paid_usd": "1", "modal_usd": "1"}}),
                         workers=2)
    report = runner.run_campaign(ctx, ["toy_sums"])
    ev = report["tracks"]["toy_sums"]
    assert ev["state"] == "completed"
    assert ev["frozen_arm"] == "check" and ev["baseline_arm"] == "direct"
    assert ev["rounds"][0]["accepted"] == "check"
    for group in ("A", "B"):
        assert ev["groups"][group]["candidate"]["k"] == 30
        assert ev["groups"][group]["baseline"]["k"] < 30
    assert ev["gate_passed"] and ev["regressions_ok"] and ev["gate_kind"] == "exact"
    assert report["reproducible"]
    assert runner.verify_reproduction(ctx)["byte_identical"]


def test_rating_ladder_stops_at_each_missing_bar():
    from solaceo_autonomous.campaign import rating
    win = {"n": 50, "candidate": {"k": 50, "n": 50, "rate": 1.0}, "baseline": {"k": 45, "n": 50, "rate": 0.9},
           "candidate_only": 5, "baseline_only": 0}
    below = {**win, "candidate": {"k": 40, "n": 50, "rate": 0.8}, "candidate_only": 0, "baseline_only": 5}
    tie = {**win, "candidate": {"k": 45, "n": 50, "rate": 0.9}, "candidate_only": 0, "baseline_only": 0}
    common = {"state": "completed", "paid_evidence": True, "kind": "improvement", "gate": False,
              "interventions": 0, "reproducible": True, "regressions_ok": True, "pooled": None, "pooled_p": 0.5}
    assert rating.ladder(integration_ok=False, groups={}, **{**common, "state": "blocked"})[0] == 0
    assert rating.ladder(integration_ok=False, groups={"A": win}, **common)[0] == 0
    assert rating.ladder(integration_ok=True, groups={"A": {"n": 0}}, **common)[0] == 4
    one = rating.ladder(integration_ok=True, groups={"A": win}, **common)
    assert one[0] == 5 and "only one held-aside group measured" in one[1]
    assert rating.ladder(integration_ok=True, groups={"A": win, "B": below}, **common)[0] == 6
    assert rating.ladder(integration_ok=True, groups={"A": tie, "B": tie}, **common)[0] == 7
    eight = rating.ladder(integration_ok=True, groups={"A": win, "B": win}, **common)
    assert eight[0] == 8 and "pooled evidence below the strong-result bar" in eight[1]
    nine = rating.ladder(integration_ok=True, groups={"A": win, "B": win}, **{**common, "pooled_p": 0.01})
    assert nine[0] == 9 and nine[1][-1].startswith("phase gate")


def test_planbench_regression_checks_flag_lost_tasks_and_duplicates():
    from solaceo_autonomous.campaign import planbench_long, planbench_world
    inc = {"t1": {"kind": "legal", "correct": True}, "t2": {"kind": "goal", "correct": True}}
    assert planbench_world.regression_ok(inc, inc) == (True, "ok")
    ok, why = planbench_world.regression_ok(inc, {**inc, "t1": {"kind": "legal", "correct": False}})
    assert not ok and "legal accuracy fell 1->0" in why
    kind = planbench_long.KINDS[0]
    inc = {"t": {"kind": kind, "correct": True, "duplicate_effects": 0}}
    assert planbench_long.regression_ok(inc, inc) == (True, "ok")
    assert not planbench_long.regression_ok(inc, {"t": {**inc["t"], "correct": False}})[0]
    assert planbench_long.regression_ok(inc, {"t": {**inc["t"], "duplicate_effects": 1}}) == (False, "duplicate effects")


def test_read_guard_ignores_descriptors_and_other_paths(tmp_path):
    from solaceo_autonomous.campaign.core import LabelExposure
    from solaceo_autonomous.campaign.guard import forbid_reads
    secret = tmp_path / "grader"
    secret.mkdir()
    (secret / "labels.json").write_text("{}")
    (tmp_path / "ok.txt").write_text("fine")
    with forbid_reads(secret):
        assert (tmp_path / "ok.txt").read_text() == "fine"
        with open(tmp_path / "ok.txt", "rb") as stream, open(stream.fileno(), closefd=False) as again:
            assert again.read() == "fine"
        with pytest.raises(LabelExposure):
            (secret / "labels.json").read_text()
    assert (secret / "labels.json").read_text() == "{}"


def test_renderer_names_logistics_and_depots_objects_and_resolves_vehicle_phrases():
    from solaceo_autonomous.campaign.planbench_world import Renderer
    logistics = Renderer("logistics", {
        "predicates": {"at": "{} is at {}", "in": "{} is in {}", "unused": ""},
        "actions": {"load-truck": "load {} into {} at {}", "load-airplane": "load {} into {} at {}"},
        "encoded_objects": {"l": "location_{}_{}", "p": "package_{}", "t": "truck_{}", "a": "airplane_{}"}})
    assert logistics.obj("l1-2") == "location_1_2" and logistics.obj("p3") == "package_3"
    assert logistics.from_published(("load-truck", "p3", "t1", "l1-2")) == ("load-truck", "p3", "t1", "l1-2")
    objects = ["p3", "t1", "a1", "l1-2"]
    assert logistics.fact(("unused", "p3")) is None
    assert logistics.state({("at", "p3", "l1-2"), ("unused", "p3")}) == ["package_3 is at location_1_2"]
    assert logistics.parse_fact("package_3 is at location_1_2.", objects) == ("at", "p3", "l1-2")
    assert logistics.parse_fact("package_3 is happy", objects) is None
    assert logistics.parse_action("load package_3 into airplane_1 at location_1_2", objects)[0] == "load-airplane"
    assert logistics.parse_action("load package_3 into truck_1 at location_1_2", objects)[0] == "load-truck"
    assert logistics.parse_action("fly away", objects) is None
    depots = Renderer("depots", {"predicates": {}, "actions": {"drive": "drive {} to {}"},
                                 "encoded_objects": {"truck": "truck{}", "depot": "depot{}"}})
    assert depots.action(("drive", "truck0", "depot1")) == "drive truck0 to depot1"


def test_freeze_adapters_refuse_missing_sources(tmp_path):
    with pytest.raises(CampaignError, match="original trial manifest"):
        tracks.TRACKS["proofwriter"].freeze({"proofwriter_archive": tmp_path}, tmp_path, tmp_path, 1, None, None)
    with pytest.raises(CampaignError, match="VAL binary"):
        tracks.TRACKS["planbench_world"].freeze({"planbench_repo": tmp_path}, tmp_path, tmp_path, 1, None, None)


def _clutrr_call(chains, relation="grandmother", fail=False):
    """Scripted model: extraction replies come from ``chains`` in turn; composition answers ``relation``."""
    from solaceo_autonomous.campaign.providers import ModelFailure
    replies = iter(chains)

    def call(prompt, schema, max_tokens):
        if fail:
            raise ModelFailure("refusal")
        if "chain" in schema["properties"]:
            reply = next(replies)
            return reply if isinstance(reply, str) else json.dumps({"chain": reply})
        return relation if relation == "not json" else json.dumps({"relation": relation})
    return call


def test_clutrr_run_task_paths():
    from solaceo_autonomous.campaign import clutrr
    task = {"story": "s", "people": ["Ann", "Bo"]}
    memory = {"memory": {"rules": {"mother|mother": {"grandmother": 3}}}}
    inc = dict(clutrr.INCUMBENT)
    run = clutrr.run_task
    assert run(task, "reset", inc, _clutrr_call([["mother", "mother"]]), None, Path(".")) == {
        "chain": ["mother", "mother"], "answer": "grandmother"}
    assert run(task, "reset", inc, _clutrr_call(["not json"]), None, Path("."))["error"] == "invalid_response"
    assert run(task, "reset", inc, _clutrr_call([["mother", "mother"]], "not json"), None, Path("."))[
        "error"] == "invalid_response"
    assert run(task, "reset", inc, _clutrr_call([], fail=True), None, Path(".")) == {"error": "refusal"}
    assert run(task, "x", inc, _clutrr_call([["mother", "mother"]]), None, Path("."))["error"] == "memory_missing"
    assert run(task, "x", inc, _clutrr_call([["mother", "mother"]]), memory, Path("."))["answer"] == "grandmother"
    stuck = run(task, "x", inc, _clutrr_call([["son", "wife"]]), memory, Path("."))
    assert stuck["error"] == "unknown_rule" and stuck["stuck_at"] == ["son", "wife"]
    fb = {**inc, "fallback": True}
    assert run(task, "x", fb, _clutrr_call([["son", "wife"]], "daughter-in-law"), memory, Path("."))[
        "answer"] == "daughter-in-law"
    assert run(task, "x", fb, _clutrr_call([["son", "wife"]], "not json"), memory, Path("."))[
        "error"] == "invalid_response"
    vote = {**inc, "validate_extraction": True}
    agree = _clutrr_call([["mother", "mother"], ["mother", "mother"]])
    assert run(task, "x", vote, agree, memory, Path("."))["answer"] == "grandmother"
    split = _clutrr_call([["mother", "mother"], ["son"], ["mother", "mother"]])
    assert run(task, "x", vote, split, memory, Path("."))["chain"] == ["mother", "mother"]
    none = _clutrr_call(["bad", ["nephew"], "bad"])  # nephew is not an edge word
    assert run(task, "x", vote, none, memory, Path("."))["error"] == "invalid_response"


def test_clutrr_grading_categories_and_regression_check():
    from solaceo_autonomous.campaign import clutrr
    label = {"target": "grandmother", "chain": ["mother", "mother"], "kind": "long", "k": 2}
    answers = {"t1": {"answer": "grandmother", "chain": ["mother", "mother"]},
               "t2": {"answer": "aunt", "chain": ["mother", "mother"]},
               "t3": {"answer": "grandmother", "chain": ["mother"]},
               "t4": {"error": "unknown_rule"}, "t5": {"state": "infra_failed"}}
    graded = clutrr.grade_in_worker({"labels": dict.fromkeys(answers, label), "answers": {"arm": answers}})["arm"]
    assert {t: g["category"] for t, g in graded.items()} == {
        "t1": "correct", "t2": "wrong_composition", "t3": "wrong_extraction", "t4": "unknown_rule",
        "t5": "infra_failed"}
    assert clutrr.exposure_strings({}) == {}
    assert clutrr.regression_ok(graded, graded) == (True, "ok")
    worse = {**graded, "t1": {**graded["t1"], "correct": False}}
    assert clutrr.regression_ok(graded, worse) == (False, "long accuracy fell 1->0")

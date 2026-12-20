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
from solaceo_autonomous.campaign.minif2f import lean_check as REAL_LEAN_CHECK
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
    graded = clutrr.grade_in_worker({"labels": {t: label for t in answers}, "answers": {"arm": answers}})["arm"]
    assert {t: g["category"] for t, g in graded.items()} == {
        "t1": "correct", "t2": "wrong_composition", "t3": "correct", "t4": "unknown_rule",
        "t5": "infra_failed"}
    # A right answer with a shortened chain counts as correct; the mismatch is only a diagnostic.
    assert graded["t3"]["chain_match"] is False and graded["t1"]["chain_match"] is True
    assert clutrr.exposure_strings({}) == {}
    assert clutrr.regression_ok(graded, graded) == (True, "ok")
    worse = {**graded, "t1": {**graded["t1"], "correct": False}}
    assert clutrr.regression_ok(graded, worse) == (False, "long accuracy fell 2->1")


# ------------------------------------------------------------------------------- BBH logic
def _bool_expr(rng):
    def term(depth):
        if depth == 0 or rng.random() < 0.3:
            return rng.choice(["True", "False"])
        op = rng.choice(["and", "or", "not"])
        return f"not ( {term(depth - 1)} )" if op == "not" else f"( {term(depth - 1)} {op} {term(depth - 1)} )"
    return term(3)


def _to_claim(expr: str):
    tokens = expr.replace("(", " ( ").replace(")", " ) ").split()

    def parse(i):
        if tokens[i] == "not":
            inner, i = parse(i + 1)
            return ["not", inner], i
        if tokens[i] == "(":
            left, i = parse(i + 1)
            if tokens[i] == ")":
                return left, i + 1
            op = tokens[i]
            right, i = parse(i + 1)
            return [op, left, right], i + 1
        return ("t" if tokens[i] == "True" else "f"), i + 1
    return parse(0)[0]


def _bbh_model(prompt, schema):
    import re
    expr = re.search(r"Problem:\n(.*) is\n", prompt).group(1)
    value = eval(expr)
    if "claim_json" in schema["properties"]:
        from solaceo_autonomous.claim_schema import SCHEMA_VERSION
        claim = {"schema": SCHEMA_VERSION, "mode": "entailment",
                 "payload": {"premises": ["t", ["not", "f"]], "conclusion": _to_claim(expr),
                             "claim": "entails" if value else "not_entails"}}
        return {"answer": str(value), "claim_json": json.dumps(claim)}
    slip = expr.count("not") >= 2  # the direct answer slips on double negation
    return {"answer": str(value != slip)}


@pytest.fixture()
def bbh_data(tmp_path, monkeypatch):
    from hashlib import sha256

    from solaceo_autonomous.campaign import bbh
    rng = random.Random(5)
    rows = []
    while len(rows) < 260:
        expr = _bool_expr(rng)
        rows.append({"input": f"{expr} is", "target": str(eval(expr))})
    data = tmp_path / "bbh"
    data.mkdir()
    raw = json.dumps({"canary": "x", "examples": rows}).encode()
    (data / "boolean_expressions.json").write_bytes(raw)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"commit": "test", "files": {
        "boolean_expressions.json": {"sha256": sha256(raw).hexdigest()}}}))
    monkeypatch.setattr(bbh, "TASKS", ("boolean_expressions",))
    monkeypatch.setattr(bbh, "MANIFEST_PATH", manifest)
    return data


def test_bbh_track_freezes_fresh_items_and_claims_beat_direct(tmp_path, bbh_data):
    root = tmp_path / "c"
    backend = InProcessBackend()
    caps = {"bbh_logic": {"paid_usd": "1", "modal_usd": "1"}}
    manifest = runner.freeze_campaign(
        root, name="bbh", seed=11, proofwriter_archive=None, quixbugs_repo=None, original_manifest=None,
        run_job=lambda j: backend.run(j, 60)[0], model_id="claude-haiku-5-5", track_caps=caps,
        sizes={"bbh_logic": {"dev": 8, "A": 30, "B": 30}}, extra_sources={"bbh_dir": bbh_data})
    section = manifest["tracks"]["bbh_logic"]
    assert section["phase"] == 2 and section["excluded_previously_sampled"]["boolean_expressions"] > 40
    from solaceo_autonomous import bbh_adapter
    used = {it["index"] for s in (0, 1) for it in bbh_adapter.load_items(bbh_data, "boolean_expressions", 40, s)}
    tasks = json.loads((root / "inputs/bbh_logic/tasks.json").read_text())["groups"]
    assert not used & {t["index"] for rows in tasks.values() for t in rows.values()}
    assert "target" not in json.dumps(tasks)
    ctx = runner.Context(root=root, manifest=manifest, model=ScriptedModel(_bbh_model, model_id="claude-haiku-5-5"),
                         backend=backend, budget=Budget({}, caps), workers=2)
    ev = runner.run_campaign(ctx, ["bbh_logic"])["tracks"]["bbh_logic"]
    assert ev["state"] == "completed", ev.get("reason")
    for group in ("A", "B"):
        assert ev["groups"][group]["candidate"]["k"] == 30
        assert ev["groups"][group]["baseline"]["k"] < 30
    assert ev["gate_passed"] and ev["regressions_ok"]
    assert runner.verify_reproduction(ctx)["byte_identical"]


def test_bbh_freeze_refuses_unpinned_data_and_grades_every_category(tmp_path, bbh_data):
    from solaceo_autonomous.campaign import bbh
    (bbh_data / "boolean_expressions.json").write_text("{}")
    with pytest.raises(CampaignError, match="pinned hash"):
        bbh.freeze({"bbh_dir": bbh_data}, tmp_path / "i", tmp_path / "g", 1)
    answers = {"a": {"answer": "True"}, "b": {"answer": None}, "c": {"answer": "False"},
               "d": {"answer": "False", "status": "verified", "claim_answer": "True"},
               "e": {"answer": "False", "status": "verified", "claim_answer": "False"},
               "f": {"answer": "False", "status": "refuted", "claim_answer": None},
               "g": {"error": "refusal"}, "h": {"state": "infra_failed"}}
    labels = {t: {"target": "True", "task": "boolean_expressions"} for t in answers}
    graded = bbh.grade_in_worker({"labels": labels, "answers": {"x": answers}})["x"]
    assert {t: g["category"] for t, g in graded.items()} == {
        "a": "correct", "b": "invalid_response", "c": "wrong", "d": "claim_answer_mismatch",
        "e": "verified_but_wrong", "f": "refuted_wrong", "g": "refusal", "h": "infra_failed"}
    assert bbh.regression_ok(graded, graded) == (True, "ok")
    worse = {**graded, "a": {**graded["a"], "correct": False}}
    assert not bbh.regression_ok(graded, worse)[0]
    assert bbh.options_key(bbh.INCUMBENT) == "claims[incumbent]"
    assert bbh.options_key({**bbh.INCUMBENT, "retries": 2}) == "claims[retries=2]"


# ---------------------------------------------------------------------------------- miniF2F
def _fake_lean(statement, name, body, **_):
    """Stands in for Lean: 'exact proved' verifies; anything else is rejected with an error."""
    if not body.strip():
        return {"status": "no_proof", "errors": "No proof was returned."}
    if body.strip() == "exact proved":
        return {"status": "verified", "errors": ""}
    return {"status": "rejected", "errors": f"Proof.lean:6:2: error: unknown tactic in {name}"}


def _minif2f_model(prompt, schema):
    import re
    name = re.search(r"theorem (thm_\d+)", prompt).group(1)
    hard = int(name.rsplit("_", 1)[1]) % 3 == 0
    if "Your previous attempt" in prompt or "attempt" in _minif2f_model.seen.get(name, ""):
        return {"proof": "exact proved"}
    _minif2f_model.seen[name] = "attempt"
    return {"proof": "omega" if hard else "exact proved"}


_minif2f_model.seen = {}


@pytest.fixture()
def minif2f_source(tmp_path, monkeypatch):
    from hashlib import sha256

    from solaceo_autonomous.campaign import minif2f
    text = "".join(f"theorem thm_{i} (n : ℕ) (h : n = {i}) :\n  n + 0 = {i} := by\n  sorry\n\n" for i in range(150))
    text += "theorem mathd_algebra_275 : True := by\n  sorry\n"  # seen by the 18 Dec pilot: excluded
    path = tmp_path / "Test.lean"
    path.write_text(text)
    monkeypatch.setitem(minif2f.SOURCE, "sha256", sha256(path.read_bytes()).hexdigest())
    monkeypatch.setattr(minif2f, "lean_check", _fake_lean)
    _minif2f_model.seen.clear()
    return path


def test_minif2f_track_retries_with_lean_and_regrades_from_scratch(tmp_path, minif2f_source):
    root = tmp_path / "c"
    backend = InProcessBackend()
    caps = {"minif2f": {"paid_usd": "1", "modal_usd": "1"}}
    manifest = runner.freeze_campaign(
        root, name="mf", seed=4, proofwriter_archive=None, quixbugs_repo=None, original_manifest=None,
        run_job=lambda j: backend.run(j, 60)[0], model_id="claude-haiku-5-5", track_caps=caps,
        sizes={"minif2f": {"dev": 6, "A": 30, "B": 30}}, extra_sources={"minif2f_test_lean": minif2f_source})
    section = manifest["tracks"]["minif2f"]
    assert "mathd_algebra_275" in section["excluded_seen"] and section["eligible"] == 150
    ctx = runner.Context(root=root, manifest=manifest, model=ScriptedModel(_minif2f_model, model_id="claude-haiku-5-5"),
                         backend=backend, budget=Budget({}, caps), workers=1)
    ev = runner.run_campaign(ctx, ["minif2f"])["tracks"]["minif2f"]
    assert ev["state"] == "completed", ev.get("reason")
    for group in ("A", "B"):
        assert ev["groups"][group]["candidate"]["k"] == 30
        assert ev["groups"][group]["baseline"]["k"] < 30
    assert ev["gate_passed"] and ev["regressions_ok"]
    assert ev["roadmap_rating"] <= 7  # integration-only scripted run
    assert runner.verify_reproduction(ctx)["byte_identical"]


def test_minif2f_lean_check_paths_and_freeze_refusal(tmp_path, minif2f_source):
    from solaceo_autonomous.campaign import minif2f
    assert minif2f.lean_check is _fake_lean  # the fixture's stand-in; test the real one via its runner hook
    real = REAL_LEAN_CHECK
    stmt = "theorem t (n : ℕ) : n + 0 = n"
    assert real(stmt, "t", "")["status"] == "no_proof"
    assert real(stmt, "t", "x" * 9000)["status"] == "rejected"
    assert "forbidden" in real(stmt, "t", "sorry")["errors"]
    ok = "'evaluation_claim' depends on axioms: [propext]"
    assert real(stmt, "t", "simp", runner=lambda c, d: (0, ok, ""))["status"] == "verified"
    assert real(stmt, "t", "simp", runner=lambda c, d: (0, "'evaluation_claim' does not depend on any axioms",
                                                         ""))["status"] == "verified"
    assert real(stmt, "t", "simp", runner=lambda c, d: (0, "depends on axioms: [sorryAx]", ""))["status"] == "axioms"
    bad = real(stmt, "t", "simp", runner=lambda c, d: (1, "", "/tmp/x/Proof.lean:6:2: error: nope"))
    assert bad["status"] == "rejected" and "error" in bad["errors"]

    def slow(c, d):
        import subprocess
        raise subprocess.TimeoutExpired(c, 190)
    assert real(stmt, "t", "simp", runner=slow)["status"] == "timeout"
    minif2f_source.write_text("changed")
    with pytest.raises(CampaignError, match="pinned hash"):
        minif2f.freeze({"minif2f_test_lean": minif2f_source}, tmp_path / "i", tmp_path / "g", 1)
    graded = minif2f.grade_in_worker(
        {"labels": {"x": {"name": "t", "statement": stmt, "kind": "formal_math"}},
         "answers": {"a": {"x": {"state": "infra_failed"}}}}, check=_fake_lean)
    assert graded["a"]["x"]["category"] == "infra_failed"
    assert minif2f.options_key({**minif2f.INCUMBENT, "feedback": True}) == "lean[feedback=True]"
    lost = minif2f.regression_ok({"x": {"correct": True}}, {"x": {"correct": False}})
    assert not lost[0] and "lost x" in lost[1]


def test_lean_jobs_never_run_in_the_linux_sandbox():
    from solaceo_autonomous.campaign.sandbox import LinuxNamespaceBackend
    try:
        backend = LinuxNamespaceBackend()
    except CampaignError:
        pytest.skip("unshare not available")
    with pytest.raises(CampaignError, match="Modal Lean worker"):
        backend.run({"kind": "grade_track", "needs": "lean"}, 5)


def test_minif2f_run_task_portfolio_feedback_and_failures():
    from solaceo_autonomous.campaign import minif2f
    from solaceo_autonomous.campaign.providers import ModelFailure
    task = {"name": "thm_3", "statement": "theorem thm_3 : True"}
    prompts = []

    def checks(job):
        body = job["items"][0]["body"]
        ok = body == minif2f.PORTFOLIO or body == "exact proved"
        return [{"status": "verified" if ok else "rejected", "errors": "" if ok else "line 6: error: no"}]

    def model(replies):
        it = iter(replies)

        def call(prompt, schema, max_tokens):
            prompts.append(prompt)
            reply = next(it)
            if isinstance(reply, Exception):
                raise reply
            return reply
        return call

    out = minif2f.run_task(task, "x", {**minif2f.INCUMBENT, "portfolio": True}, model([]), checks)
    assert out["proof"] == minif2f.PORTFOLIO and out["log"][0]["source"] == "portfolio"

    def no_portfolio(job):
        return [{"status": "rejected", "errors": "e"}] if job["items"][0]["body"] == minif2f.PORTFOLIO else checks(job)
    replies = [json.dumps({"proof": "omega"}), json.dumps({"proof": "exact proved"})]
    out = minif2f.run_task(task, "x", {**minif2f.INCUMBENT, "portfolio": True, "feedback": True}, model(replies),
                           no_portfolio)
    assert out["proof"] == "exact proved" and "Your previous attempt was:\nomega" in prompts[-1]
    replies = [ModelFailure("output_limit"), "not json", json.dumps({"proof": "simp"})]
    out = minif2f.run_task(task, "x", {**minif2f.INCUMBENT, "retries": 2}, model(replies), checks)
    assert [e.get("error") for e in out["log"]] == ["output_limit", "invalid_response", None]
    assert minif2f.run_task(task, "direct", {}, model([ModelFailure("refusal")]), checks)["error_note"] == "refusal"
    assert minif2f.check_job([])["needs"] == "lean"


def test_retry_infra_failures_reruns_only_those_tasks_and_counts_an_intervention(tmp_path, minif2f_source):
    from solaceo_autonomous.campaign.core import InfraError
    root = tmp_path / "c"
    backend = InProcessBackend()
    caps = {"minif2f": {"paid_usd": "1", "modal_usd": "1"}}
    manifest = runner.freeze_campaign(
        root, name="mf", seed=4, proofwriter_archive=None, quixbugs_repo=None, original_manifest=None,
        run_job=lambda j: backend.run(j, 60)[0], model_id="claude-haiku-5-5", track_caps=caps,
        sizes={"minif2f": {"dev": 3, "A": 5, "B": 5}}, extra_sources={"minif2f_test_lean": minif2f_source})
    outage = {"on": True}

    def flaky(prompt, schema):
        if outage["on"] and "thm_" in prompt and "Your previous" not in prompt and not prompt.startswith("x"):
            import re
            name = re.search(r"theorem (thm_\d+)", prompt).group(1)
            if name in flaky.down:
                raise InfraError("URLError: DNS")
        return _minif2f_model(prompt, schema)

    ctx = runner.Context(root=root, manifest=manifest, model=ScriptedModel(flaky, model_id="claude-haiku-5-5"),
                         backend=backend, budget=Budget({}, caps), workers=1)
    a_tasks = sorted(json.loads((root / "inputs/minif2f/tasks.json").read_text())["groups"]["A"].values(),
                     key=lambda t: t["name"])
    flaky.down = {a_tasks[0]["name"], a_tasks[1]["name"]}
    first = runner.run_campaign(ctx, ["minif2f"])["tracks"]["minif2f"]
    assert first["categories"]["A"][first["frozen_arm"]]["infra_failed"] == 2
    assert runner.retry_infra_failures(root, "minif2f", reason="test")["moved"] >= 2
    assert runner.retry_infra_failures(root, "minif2f", reason="again")["moved"] == 0
    outage["on"] = False
    report = runner.run_campaign(ctx, ["minif2f"])
    again = report["tracks"]["minif2f"]
    assert again["categories"]["A"][again["frozen_arm"]].get("infra_failed", 0) == 0
    assert report["interventions"] == 1
    assert (root / "receipts/minif2f.infra_retried.jsonl").exists()


def test_track_whose_model_calls_all_fail_is_blocked_not_rated(tmp_path: Path, toy_track):
    """Campaign 4 (18 Dec): every Claude call returned HTTP 400 (no API credit), yet four tracks were
    graded on empty answers and rated 6-7. An arm with no successful task must stop the track."""
    from solaceo_autonomous.campaign.core import InfraError
    root = tmp_path / "c"
    backend = InProcessBackend()
    caps = {"toy_sums": {"paid_usd": "1", "modal_usd": "1"}}
    manifest = runner.freeze_campaign(
        root, name="toy", seed=3, proofwriter_archive=None, quixbugs_repo=None, original_manifest=None,
        run_job=lambda j: backend.run(j, 60)[0], model_id="claude-haiku-5-5",
        track_caps=caps, extra_sources={"toy_seed_ok": True})
    outage = {"on": True}

    def model(prompt, schema):
        if outage["on"]:
            raise InfraError("Claude API request failed with HTTP 400.")
        return _slip(prompt, schema)

    ctx = runner.Context(root=root, manifest=manifest, model=ScriptedModel(model, model_id="claude-haiku-5-5"),
                         backend=backend, budget=Budget({}, caps), workers=2)
    report = runner.run_campaign(ctx, ["toy_sums"])
    ev = report["tracks"]["toy_sums"]
    assert ev["state"] == "blocked"
    assert "InfraOutage" in ev["reason"] and "nothing was measured" in ev["reason"]
    assert ev["roadmap_rating"] <= 3
    # After the outage, the owner-approved retry reruns the failed tasks and the track completes.
    outage["on"] = False
    assert runner.retry_infra_failures(root, "toy_sums", reason="credit restored")["moved"] > 0
    again = runner.run_campaign(ctx, ["toy_sums"])["tracks"]["toy_sums"]
    assert again["state"] == "completed"


def test_partial_infra_failures_still_grade(tmp_path: Path, toy_track):
    from solaceo_autonomous.campaign.core import InfraError
    root = tmp_path / "c"
    backend = InProcessBackend()
    caps = {"toy_sums": {"paid_usd": "1", "modal_usd": "1"}}
    manifest = runner.freeze_campaign(
        root, name="toy", seed=3, proofwriter_archive=None, quixbugs_repo=None, original_manifest=None,
        run_job=lambda j: backend.run(j, 60)[0], model_id="claude-haiku-5-5",
        track_caps=caps, extra_sources={"toy_seed_ok": True})

    def model(prompt, schema):
        if int(prompt.split("What is ")[1].split(" +")[0]) % 5 == 0:
            raise InfraError("URLError: DNS")
        return _slip(prompt, schema)

    ctx = runner.Context(root=root, manifest=manifest, model=ScriptedModel(model, model_id="claude-haiku-5-5"),
                         backend=backend, budget=Budget({}, caps), workers=2)
    assert runner.run_campaign(ctx, ["toy_sums"])["tracks"]["toy_sums"]["state"] == "completed"

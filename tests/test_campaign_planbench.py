"""Acceptance checks for the Phase 3 world-model track (PlanBench domains, VAL outcomes).

A tiny synthetic blocksworld stands in for PlanBench, and a small Python stand-in for VAL's
``Validate -v`` stands in for the real validator, so the tests need no network, no C++ build and
no paid model. The real freeze checks the published PDDL against real VAL on every task.
"""
from __future__ import annotations

import json
import subprocess
import sys
from itertools import pairwise
from pathlib import Path
from random import Random

import pytest
import yaml

from solaceo_autonomous.campaign import planbench_world as pw
from solaceo_autonomous.campaign import runner
from solaceo_autonomous.campaign.budget import Budget
from solaceo_autonomous.campaign.core import LabelExposure
from solaceo_autonomous.campaign.providers import ScriptedModel
from solaceo_autonomous.campaign.receipts import ReceiptStore
from solaceo_autonomous.campaign.worker import handle

SIZES = {"dev_train": 3, "dev": 3, "A": 3, "B": 3}
CAPS = {"planbench_world": {"paid_usd": "1", "modal_usd": "1"}}
DOMAIN = """(define (domain blocksworld-4ops)
  (:requirements :strips)
  (:predicates (clear ?x) (ontable ?x) (handempty) (holding ?x) (on ?x ?y))
  (:action pick-up :parameters (?ob)
    :precondition (and (clear ?ob) (ontable ?ob) (handempty))
    :effect (and (holding ?ob) (not (clear ?ob)) (not (ontable ?ob)) (not (handempty))))
  (:action put-down :parameters (?ob)
    :precondition (holding ?ob)
    :effect (and (clear ?ob) (handempty) (ontable ?ob) (not (holding ?ob))))
  (:action stack :parameters (?ob ?underob)
    :precondition (and (clear ?underob) (holding ?ob))
    :effect (and (handempty) (clear ?ob) (on ?ob ?underob) (not (clear ?underob)) (not (holding ?ob))))
  (:action unstack :parameters (?ob ?underob)
    :precondition (and (on ?ob ?underob) (clear ?ob) (handempty))
    :effect (and (holding ?ob) (clear ?underob) (not (on ?ob ?underob)) (not (clear ?ob)) (not (handempty)))))
"""
CONFIG = {
    "domain_file": "blocksworld/generated_domain.pddl", "instance_dir": "blocksworld/generated_basic",
    "instances_template": "instance-{}.pddl",
    "domain_intro": "I am playing with a set of blocks. I can pick up, put down, stack and unstack blocks.",
    "predicates": {"ontable": "the {} is on the table", "clear": "the {} is clear", "handempty": "the hand is empty",
                   "holding": "the hand is currently holding {}", "on": "the {} is on top of the {}"},
    "actions": {"pick-up": "pick up the {}", "put-down": "put down the {}", "stack": "stack the {} on top of the {}",
                "unstack": "unstack the {} from on top of the {}"},
    "encoded_objects": {"a": "red block", "b": "blue block", "c": "orange block", "d": "yellow block"},
}
FAKE_VAL = r'''
import re, sys
sys.path.insert(0, SRC)
from solaceo_autonomous.campaign.planbench_world import _sexprs
_, flag, domain, problem, plan = sys.argv
(d,) = _sexprs(open(domain).read())
acts = {}
for part in d[2:]:
    if part[0] == ":action":
        f = dict(zip(part[2::2], part[3::2]))
        lits = lambda b: (b[1:] if b and b[0] == "and" else [b]) if b else []
        acts[part[1]] = ([t for t in f[":parameters"] if t.startswith("?")], lits(f[":precondition"]), lits(f[":effect"]))
(p,) = _sexprs(open(problem).read())
sec = {x[0]: x for x in p[2:]}
state = {tuple(a) for a in sec[":init"][1:]}
g = sec[":goal"][1]
goal = {tuple(a) for a in (g[1:] if g[0] == "and" else [g])}
print("Plan Validation details\n-----------------------")
for n, step in enumerate(_sexprs(open(plan).read()), 1):
    params, pre, eff = acts[step[0]]
    b = dict(zip(params, step[1:]))
    gr = lambda a: tuple(b.get(t, t) for t in a)
    if not all(gr(a) in state for a in pre):
        print("Plan failed to execute"); print("Plan invalid"); sys.exit(0)
    print(f"Checking next happening (time {n})")
    dels = [gr(a[1]) for a in eff if a[0] == "not"]
    adds = [gr(a) for a in eff if a[0] != "not"]
    for a in dels: print("Deleting (" + " ".join(a) + ")")
    for a in adds: print("Adding (" + " ".join(a) + ")")
    state = (state - set(dels)) | set(adds)
print("Plan executed successfully - checking goal")
print("Plan valid" if goal <= state else "Goal not satisfied\nPlan invalid")
'''


def _git(path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(path), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"],
                   check=True)


@pytest.fixture()
def planbench(tmp_path):
    repo = tmp_path / "LLMs-Planning"
    root = repo / "plan-bench"
    (root / "configs").mkdir(parents=True)
    (root / "configs" / "blocksworld.yaml").write_text(yaml.safe_dump(CONFIG))
    (root / "instances" / "blocksworld" / "generated_basic").mkdir(parents=True)
    (root / "instances" / CONFIG["domain_file"]).write_text(DOMAIN)
    rng, rows = Random(3), []
    colour = {k: v.split()[0] for k, v in CONFIG["encoded_objects"].items()}
    for iid in range(1, 41):
        tower = rng.sample("abcd", rng.choice((2, 3, 4)))
        init = "".join(f"(ontable {b})(clear {b})" for b in "abcd")
        goal = "".join(f"(on {top} {low})" for low, top in pairwise(tower))
        (root / "instances" / CONFIG["instance_dir"] / f"instance-{iid}.pddl").write_text(
            f"(define (problem p{iid}) (:domain blocksworld-4ops) (:objects a b c d)\n"
            f"(:init (handempty){init})\n(:goal (and {goal})))\n")
        plan = "".join(f"(pick-up {colour[top]})\n(stack {colour[top]} {colour[low]})\n"
                       for low, top in pairwise(tower))
        rows.append({"instance_id": iid, "ground_truth_plan": plan})
    (root / "prompts" / "blocksworld").mkdir(parents=True)
    (root / "prompts" / "blocksworld" / "task_1_plan_generation.json").write_text(json.dumps({"instances": rows}))
    _git(repo)
    val_repo = tmp_path / "VAL"
    (val_repo / "build" / "bin").mkdir(parents=True)
    val = val_repo / "build" / "bin" / "Validate"
    src = str(Path(pw.__file__).resolve().parents[2])
    val.write_text(f"#!{sys.executable}\nSRC = {src!r}\n" + FAKE_VAL)
    val.chmod(0o755)
    _git(val_repo)
    return repo, val


class InProcessBackend:
    name = "in-process-test"

    def run(self, job, timeout_s):
        if job["kind"] == "probe_network":
            return {"network": False}, 0.0
        return json.loads(json.dumps(handle(job))), 0.0


def _freeze(root: Path, planbench) -> dict:
    repo, val = planbench
    return runner.freeze_campaign(root, name="test", seed=11, proofwriter_archive=None, quixbugs_repo=None,
                                  original_manifest=None, run_job=None, model_id="claude-haiku-5-5",
                                  track_caps=CAPS, planbench_repo=repo, val_binary=val,
                                  sizes={"planbench_world": SIZES}, planbench_domains=("blocksworld",), planbench_tracks=("planbench_world",))


def smart(prompt: str, schema: dict):
    """The Solaceo arm transcribes the description into the published action model; direct guesses."""
    props = schema["properties"]
    if "actions" in props:
        return pw.gold_model(DOMAIN, CONFIG["predicates"])
    if "legal" in props:
        return {"legal": True}
    if "reached" in props:
        return {"reached": True}
    return {"added": [], "deleted": []}


def _ctx(root: Path, model, execution: dict | None = None) -> runner.Context:
    manifest = json.loads((root / "manifest.json").read_text())
    budget = Budget(execution or {}, {t: s["caps"] for t, s in manifest["tracks"].items()})
    return runner.Context(root=root, manifest=manifest, model=model, backend=InProcessBackend(), budget=budget,
                          workers=2)


def test_freeze_labels_come_from_the_validator_and_pass_the_scorer_check(tmp_path, planbench):
    manifest = _freeze(tmp_path / "c", planbench)
    section = manifest["tracks"]["planbench_world"]
    assert section["scorer_check"] == {"published_model_agrees_with_val": "12/12"}
    assert section["published_plans_rejected_by_val"] == []
    assert {g: len(t) for g, t in section["splits"].items()} == {"dev": 3, "A": 3, "B": 3}
    inputs = (tmp_path / "c" / "inputs" / "planbench_world" / "tasks.json").read_text()
    labels = json.loads((tmp_path / "c" / "grader" / "planbench_world" / "labels.json").read_text())
    assert set(labels) == {t for g in ("dev", "A", "B") for t in section["splits"][g]}
    assert '"legal": ' not in inputs and '"reached": ' not in inputs  # held-aside labels stay in grader/


def test_val_verdict_is_not_fooled_by_the_validation_header():
    out = pw.val_outcome("plan validation details\nplan executed successfully - checking goal\n"
                         "goal not satisfied\nplan invalid\n", set())
    assert out == {"executed": True, "valid": False, "states": [set()]}


def test_world_model_campaign_learns_once_resumes_and_reproduces(tmp_path, planbench):
    root = tmp_path / "c"
    _freeze(root, planbench)
    calls = {"n": 0}

    def dying(prompt, schema):
        calls["n"] += 1
        if calls["n"] > 4:
            raise KeyboardInterrupt  # a crash mid-run, like a lost machine
        return smart(prompt, schema)

    with pytest.raises(KeyboardInterrupt):
        runner.run_campaign(_ctx(root, ScriptedModel(dying)), ["planbench_world"])
    assert len(ReceiptStore(root / "receipts" / "planbench_world.jsonl")._rows) >= 1
    runner.run_campaign(_ctx(root, ScriptedModel(smart)), ["planbench_world"])
    store = ReceiptStore(root / "receipts" / "planbench_world.jsonl")
    keys = [(r["stage"], r["group"], r["arm"], r["task"]) for r in store.rows()]
    assert len(keys) == len(set(keys))
    prepares = [r for r in store.rows("prepare")]
    assert [(r["arm"], r["task"]) for r in prepares] == [("worldmodel[incumbent]", "blocksworld")]
    report = json.loads((root / "reports" / "campaign_report.json").read_text())
    ev = report["tracks"]["planbench_world"]
    assert ev["state"] == "completed" and ev["frozen_arm"] == "worldmodel[incumbent]"
    for kind, row in ev["by_category"].items():
        for group in ("A", "B"):
            assert row["groups"][group]["candidate"]["k"] == row["groups"][group]["n"] == 1, kind
    assert ev["roadmap_rating"] == 3  # scripted model: integration evidence only
    assert runner.verify_reproduction(_ctx(root, ScriptedModel(smart)))["byte_identical"]


def test_prepare_stage_cannot_read_grader_files(tmp_path, planbench):
    root = tmp_path / "c"
    _freeze(root, planbench)

    def peeking(unit, arm, options, call, campaign_root):
        (campaign_root / "grader" / "planbench_world" / "labels.json").read_text()

    original = pw.prepare
    pw.prepare = peeking
    try:
        with pytest.raises(LabelExposure):
            runner.run_arm(_ctx(root, ScriptedModel(smart)), "planbench_world", "dev", "worldmodel[incumbent]",
                           dict(pw.INCUMBENT))
    finally:
        pw.prepare = original


# ----------------------------------------------------------------------- Phase 6: interrupted planning

LONG_SIZES = {"dev_train": 4, "dev": 2, "A": 2, "B": 2}


def smart_long(prompt: str, schema: dict):
    if "plan" in schema["properties"]:
        return {"plan": []}  # the fixed planner writes nothing useful
    return smart(prompt, schema)


def _freeze_long(root: Path, planbench):
    repo, val = planbench
    return runner.freeze_campaign(root, name="test", seed=11, proofwriter_archive=None, quixbugs_repo=None,
                                  original_manifest=None, run_job=None, model_id="claude-haiku-5-5",
                                  track_caps={"planbench_long": CAPS["planbench_world"]}, planbench_repo=repo,
                                  val_binary=val, sizes={"planbench_long": LONG_SIZES},
                                  planbench_domains=("blocksworld",), planbench_tracks=("planbench_long",))


def test_pools_for_phases_are_disjoint_and_long_pool_has_the_longest_plans(planbench, monkeypatch):
    monkeypatch.setattr(pw, "LONG_FRACTION", 0.3)
    parts = pw.partition(planbench[0], 5, "blocksworld")
    assert not (set(parts["world_model"]) & set(parts["research"]) | set(parts["long_horizon"]) &
                (set(parts["world_model"]) | set(parts["research"])))
    plans = pw.load_domain(planbench[0], "blocksworld")[3]
    length = lambda i: len(pw.parse_plan(plans[i]))
    assert min(map(length, parts["long_horizon"])) >= max(map(length, parts["world_model"] + parts["research"]))


def test_long_horizon_resume_beats_restart_and_vals_checks_the_whole_plan(tmp_path, planbench, monkeypatch):
    monkeypatch.setattr(pw, "LONG_FRACTION", 0.7)
    root = tmp_path / "c"
    manifest = _freeze_long(root, planbench)
    section = manifest["tracks"]["planbench_long"]
    assert section["scorer_check"] == {"empty_continuation_fails": "12/12", "published_continuation_passes": "12/12"}
    ctx = _ctx(root, ScriptedModel(smart_long))
    ctx.val_binary = planbench[1]
    report = runner.run_campaign(ctx, ["planbench_long"])
    ev = report["tracks"]["planbench_long"]
    assert ev["state"] == "completed", ev.get("reason")
    interrupted = ev["resume_vs_restart"]
    assert all(g["candidate"]["k"] == g["n"] for g in interrupted.values())  # resume completes every task
    assert all(g["baseline"]["k"] < g["n"] for g in interrupted.values())  # restart repeats executed work
    assert ev["duplicate_effects"][ev["frozen_arm"]] == 0 and ev["budget_overruns"] == 0
    assert ev["roadmap_rating"] == 3 and runner.verify_reproduction(ctx)["byte_identical"]


# ---------------------------------------------------------------------- Phase 5: autonomous research
def test_research_policy_records_experiments_and_fixed_order_gets_the_same_budget(tmp_path, planbench, monkeypatch):
    from solaceo_autonomous.campaign import planbench_research as pr
    # A tight search budget makes some development tasks fail so the policies have something to choose.
    monkeypatch.setattr(pr, "INCUMBENT", {**pr.INCUMBENT, "node_limit": 1})
    monkeypatch.setattr(runner.TRACKS["planbench_research"], "INCUMBENT", pr.INCUMBENT)
    repo, val = planbench
    root = tmp_path / "c"
    runner.freeze_campaign(root, name="test", seed=11, proofwriter_archive=None, quixbugs_repo=None,
                           original_manifest=None, run_job=None, model_id="claude-haiku-5-5",
                           track_caps={"planbench_research": CAPS["planbench_world"]}, planbench_repo=repo,
                           val_binary=val, sizes={"planbench_research": {"dev_train": 4, "dev": 3, "A": 3, "B": 3}},
                           planbench_domains=("blocksworld",), planbench_tracks=("planbench_research",))
    ctx = _ctx(root, ScriptedModel(smart_long))
    ctx.val_binary = val
    report = runner.run_campaign(ctx, ["planbench_research"])
    ev = report["tracks"]["planbench_research"]
    assert ev["state"] == "completed", ev.get("reason")
    experiments = sum(len(r["candidates"]) for r in ev["rounds"])
    assert experiments >= 1 and len(ev["fixed_order_rounds"]) == min(experiments, len(pr.FIXED_ORDER))
    for round_ in ev["rounds"]:
        for c in round_["candidates"]:
            assert {"hypothesis", "expected_gain", "stop_condition", "outcome"} <= set(c)
    assert ev["baseline_arm"] == ev["fixed_order_arm"] and ev["gate_kind"] == "improvement"
    assert runner.verify_reproduction(ctx)["byte_identical"]


# ------------------------------------------------------------------------------- Phase 4: CLUTRR
def _clutrr_dir(tmp_path: Path) -> Path:
    import csv
    repo = tmp_path / "clutrr_data"
    data = repo / "gen_train234_test2to10"
    data.mkdir(parents=True)
    head = ["id", "story", "query", "target_text", "task_name", "edge_types"]

    def rows(name, ks, per_k, start):
        with (data / f"{name}.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(head)
            for k in ks:
                for i in range(per_k):
                    writer.writerow([f"{start}{k}{i:02d}-xxxxxxxx", f"[A] has {k} brothers in a line. [B]",
                                     "('A', 'B')", "brother", f"task_1.{k}", str(["brother"] * k)])

    rows("train", (2, 3), 3, "t")
    rows("validation", (2, 3), 2, "v")
    rows("test", range(2, 8), 3, "s")
    _git(repo)
    return data


def smart_clutrr(prompt: str, schema: dict):
    import re
    props = schema["properties"]
    if "chain" in props:
        return {"chain": ["brother"] * int(re.search(r"has (\d+) brothers", prompt).group(1))}
    return {"relation": "brother"}


def test_clutrr_consolidated_rules_generalise_to_longer_chains_and_reset_is_scored_separately(tmp_path):
    from solaceo_autonomous.campaign import clutrr
    rules = clutrr.consolidate([[["brother", "brother"], "brother"], [["brother"] * 3, "brother"]])
    assert clutrr.reduce_with_rules(["brother"] * 9, rules, 1) == ["brother"]
    assert clutrr.reduce_with_rules(["brother", "uncle"], rules, 1) == ["brother", "uncle"]
    root = tmp_path / "c"
    one = {"long_per_k": {"dev": 1, "A": 1, "B": 1}, "retention_per_k": {"dev": 1, "A": 1, "B": 1}}
    manifest = runner.freeze_campaign(root, name="test", seed=3, proofwriter_archive=None, quixbugs_repo=None,
                                      original_manifest=None, run_job=None, model_id="claude-haiku-5-5",
                                      track_caps={"clutrr": CAPS["planbench_world"]}, sizes={"clutrr": one},
                                      clutrr_dir=_clutrr_dir(tmp_path))
    assert manifest["tracks"]["clutrr"]["training_rows"] == 10
    report = runner.run_campaign(_ctx(root, ScriptedModel(smart_clutrr)), ["clutrr"])
    ev = report["tracks"]["clutrr"]
    assert ev["state"] == "completed", ev.get("reason")
    assert ev["categories"]["A"]["consolidated[incumbent]"] == {"correct": 6}
    assert ev["accuracy_by_chain_length"]["k7"] == {"correct": 2, "n": 2}
    assert ev["roadmap_rating"] == 3 and runner.verify_reproduction(_ctx(root, ScriptedModel(smart_clutrr)))["byte_identical"]

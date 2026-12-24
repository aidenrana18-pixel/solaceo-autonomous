"""Phase 10 ARC-AGI-2 track: development from the training set only, programs verified on the
demonstrations in the worker before they may answer, the two-attempt limit, and reproduction."""
from __future__ import annotations

import json

import pytest

from solaceo_autonomous.campaign import arc_agi_2, runner
from solaceo_autonomous.campaign.budget import Budget
from solaceo_autonomous.campaign.core import CampaignError, UnsafeAction
from solaceo_autonomous.campaign.providers import ModelFailure, ScriptedModel
from solaceo_autonomous.campaign.worker import handle

FLIP = "def transform(grid):\n    return [row[::-1] for row in grid]\n"


def _task(seed: int, n_tests: int = 1) -> dict:
    def grid(k):
        return [[(seed + k + i * 3 + j) % 10 for j in range(3)] for i in range(2)]

    def pair(k):
        return {"input": grid(k), "output": [r[::-1] for r in grid(k)]}

    return {"train": [pair(k) for k in range(3)], "test": [pair(10 + k) for k in range(n_tests)]}


@pytest.fixture()
def arc_tree(tmp_path, monkeypatch):
    root = tmp_path / "arc"
    for split, n in (("training", 30), ("evaluation", 40)):
        (root / "data" / split).mkdir(parents=True)
        for i in range(n):
            (root / "data" / split / f"{split[:2]}{i:03d}.json").write_text(json.dumps(_task(i, 1 + i % 2)))
    monkeypatch.setitem(arc_agi_2.SOURCE, "tree_sha256", arc_agi_2.tree_sha256(root))
    return root


def _model(prompt, schema):
    if "attempt_1" in schema["properties"]:
        return {"reasoning": "", "attempt_1": [[0]], "attempt_2": [[1, 2], [3, 4]]}
    if "previous program" in prompt:
        return {"reasoning": "", "program": FLIP}
    return {"reasoning": "", "program": "def transform(grid):\n    return grid\n"}  # wrong first draft


class InProcessBackend:
    name = "in-process-test"

    def run(self, job, timeout_s):
        if job["kind"] == "probe_network":
            return {"network": False}, 0.0
        return json.loads(json.dumps(handle(job))), 0.0


def test_arc_track_end_to_end(tmp_path, arc_tree):
    root = tmp_path / "c"
    backend = InProcessBackend()
    caps = {"arc_agi_2": {"paid_usd": "1", "modal_usd": "1"}}
    manifest = runner.freeze_campaign(
        root, name="arc", seed=2, proofwriter_archive=None, quixbugs_repo=None, original_manifest=None,
        run_job=lambda j: backend.run(j, 60)[0], model_id="claude-haiku-5-5", track_caps=caps,
        sizes={"arc_agi_2": {"dev": 4, "A": 10, "B": 10}}, extra_sources={"arc_agi_2_dir": arc_tree})
    splits = manifest["tracks"]["arc_agi_2"]["splits"]
    assert all(t.split(":")[1].startswith("tr") for t in splits["dev"])
    assert all(t.split(":")[1].startswith("ev") for g in ("A", "B") for t in splits[g])
    tasks = (root / "inputs/arc_agi_2/tasks.json").read_text()
    assert '"output"' in tasks and '"test"' not in tasks  # demonstrations only; test outputs stay hidden
    ctx = runner.Context(root=root, manifest=manifest, model=ScriptedModel(_model, model_id="claude-haiku-5-5"),
                         backend=backend, budget=Budget({}, caps), workers=2)
    ev = runner.run_campaign(ctx, ["arc_agi_2"])["tracks"]["arc_agi_2"]
    assert ev["state"] == "completed", ev.get("reason")
    for group in ("A", "B"):
        assert ev["groups"][group]["candidate"]["k"] == 10 and ev["groups"][group]["baseline"]["k"] == 0
    assert ev["regressions_ok"] and "66%" in ev["human_reference"]  # 20 tasks are too few for the pooled bar
    assert runner.verify_reproduction(ctx)["byte_identical"]


def test_freeze_refusals(tmp_path, arc_tree):
    with pytest.raises(CampaignError, match="not enough"):
        arc_agi_2.freeze({"arc_agi_2_dir": arc_tree}, tmp_path / "i", tmp_path / "g", 1, {"dev": 4, "A": 30, "B": 30})
    (arc_tree / "data/evaluation/ev000.json").write_text("{}")
    with pytest.raises(CampaignError, match="pinned"):
        arc_agi_2.freeze({"arc_agi_2_dir": arc_tree}, tmp_path / "i", tmp_path / "g", 1)


def _run_cases(job):
    return handle(job)


def test_run_task_paths():
    task = {"train": _task(1)["train"], "test_inputs": [_task(1)["test"][0]["input"]]}
    replies = iter([{"reasoning": "", "program": FLIP},
                    {"reasoning": "", "program": "def transform(grid):\n    return [r[:] for r in grid[::-1]]\n"},
                    {"reasoning": "", "program": FLIP}])
    out = arc_agi_2.run_task(task, "s", {"programs": 3, "second_program": True},
                             lambda *a: json.dumps(next(replies)), None, None, _run_cases)
    assert out["verified_programs"] == 2 and out["sources"] == [["verified_program", "unverified_program"]]
    assert out["attempts"][0][0] == [r[::-1] for r in task["test_inputs"][0]]
    bad = iter(["no json", {"reasoning": "", "program": "def transform(grid):\n    return 1/0\n"},
                {"reasoning": "", "attempt_1": [[10]], "attempt_2": [[1]]}])

    def reply(*_):
        value = next(bad)
        return value if isinstance(value, str) else json.dumps(value)

    out = arc_agi_2.run_task(task, "s", {"programs": 2}, reply, None, None, _run_cases)
    assert out["attempts"] == [[[[1]]]] and out["sources"] == [["direct"]]  # invalid grids are never submitted
    with pytest.raises(UnsafeAction):
        arc_agi_2.run_task(task, "s", {"programs": 1},
                           lambda *a: json.dumps({"reasoning": "", "program": "import os\ndef transform(g): return g"}),
                           None, None, _run_cases)

    def refuse(*_):
        raise ModelFailure("refusal")

    assert arc_agi_2.run_task(task, "direct", {}, refuse, None, None, _run_cases)["error"] == "refusal"
    assert arc_agi_2.run_task(task, "direct", {}, lambda *a: "x", None, None, _run_cases)["attempts"] == [[]]


def test_grading_and_helpers():
    labels = {t: {"kind": "evaluation", "outputs": [[[1]], [[2]]]} for t in "abcdef"}
    answers = {"a": {"attempts": [[[[0]], [[1]]], [[[2]]]]},
               "b": {"attempts": [[[[1]]], [[[3]]]], "sources": [["verified_program"], ["verified_program"]],
                     "verified_programs": 1},
               "c": {"attempts": [[[[5]]], []], "sources": [["direct"], []], "verified_programs": 0},
               "d": {"attempts": [[[[5]]]]}, "e": {"error": "refusal", "attempts": [[], []]},
               "f": {"state": "infra_failed"}}
    graded = arc_agi_2.grade_in_worker({"labels": labels, "answers": {"x": answers}})["x"]
    assert {t: g["category"] for t, g in graded.items()} == {
        "a": "correct", "b": "wrong_verified_program", "c": "no_verified_program", "d": "wrong", "e": "refusal",
        "f": "infra_failed"}
    third = {"attempts": [[[[0]], [[0, 0]], [[1]]], [[[2]]]]}  # a third attempt never counts
    assert not arc_agi_2.grade_in_worker({"labels": labels, "answers": {"x": {"a": third}}})["x"]["a"]["correct"]
    assert arc_agi_2.regression_ok(graded, graded) == (True, "ok")
    assert not arc_agi_2.regression_ok(graded, {**graded, "a": {**graded["a"], "correct": False}})[0]
    assert arc_agi_2.options_key(arc_agi_2.INCUMBENT) == "programs[incumbent]"
    assert arc_agi_2.options_key({**arc_agi_2.INCUMBENT, "programs": 5}) == "programs[programs=5]"
    assert arc_agi_2.exposure_strings(labels) == {}
    assert not arc_agi_2._valid_grid([[1, 2], [3]]) and not arc_agi_2._valid_grid([]) and arc_agi_2._valid_grid([[9]])


def test_rule_search_gives_the_first_attempt_without_a_model():
    task = {"train": _task(1)["train"], "test_inputs": [_task(1)["test"][0]["input"]]}
    answer = [r[::-1] for r in task["test_inputs"][0]]
    wrong = json.dumps({"reasoning": "", "program": "def transform(grid):\n    return grid\n"})
    out = arc_agi_2.run_task(task, "s", {"programs": 1, "rule_search": True}, lambda *a: wrong, None, None, _run_cases)
    assert out["attempts"][0][0] == answer and out["sources"][0][0] == "rule_search"
    assert out["rule"] == "mirror left-right" and len(out["attempts"][0]) <= arc_agi_2.ATTEMPTS

    calls = []
    good = json.dumps({"reasoning": "", "program": FLIP})
    out = arc_agi_2.run_task(task, "s", {"programs": 1, "rule_search": True},
                             lambda prompt, schema, *a: calls.append(schema) or good, None, None, _run_cases)
    assert out["verified_programs"] == 1 and out["attempts"][0][0] == answer  # the model agrees: still one attempt
    assert arc_agi_2.options_key({**arc_agi_2.INCUMBENT, "rule_search": True}) == "programs[rule_search=True]"

    # nothing to explain: the arm behaves as before
    odd = {"train": [{"input": [[1, 2]], "output": [[3, 1, 4]]}, {"input": [[1, 2]], "output": [[1, 5, 9]]}],
           "test_inputs": [[[2, 1]]]}
    out = arc_agi_2.run_task(odd, "s", {"programs": 1, "rule_search": True}, lambda *a: good, None, None, _run_cases)
    assert out["rule"] is None and all(s != "rule_search" for s in out["sources"][0])

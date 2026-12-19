"""Phase 7 MMLU-Pro calibration track: freezing, sampling, Platt recalibration on development only,
metrics with tied confidences, and an end-to-end campaign whose report reproduces byte for byte."""
from __future__ import annotations

import json
import re
from hashlib import sha256

import pytest

from solaceo_autonomous.campaign import mmlu_pro, runner
from solaceo_autonomous.campaign.budget import Budget
from solaceo_autonomous.campaign.core import CampaignError
from solaceo_autonomous.campaign.providers import ModelFailure, ScriptedModel
from solaceo_autonomous.campaign.worker import handle

TRACK = "mmlu_pro_calibration"


class InProcessBackend:
    name = "in-process-test"

    def run(self, job, timeout_s):
        if job["kind"] == "probe_network":
            return {"network": False}, 0.0
        return json.loads(json.dumps(handle(job))), 0.0


def _rows(n=260):
    srcs = ("ori_mmlu-high_school_mathematics", "theoremQA-Math", "scibench-calculus")
    rows = [{"question_id": 1000 + i, "question": f"What is {i} + 0? (item {i})",
             "options": [str(i), str(i + 1), str(i + 2), str(i + 3)], "answer": "A", "answer_index": 0,
             "category": "math", "src": srcs[i % 3], "cot_content": ""} for i in range(n)]
    rows.append({**rows[0], "question_id": 1, "category": "physics"})  # another category: never sampled
    return rows


@pytest.fixture()
def mmlu_dir(tmp_path, monkeypatch):
    path = tmp_path / "mmlu" / "test-00000-of-00001.parquet"
    path.parent.mkdir()
    path.write_bytes(b"stand-in parquet")
    monkeypatch.setitem(mmlu_pro.SOURCE, "sha256", sha256(path.read_bytes()).hexdigest())
    monkeypatch.setattr(mmlu_pro, "read_parquet", lambda p: _rows())
    _model.calls.clear()
    return path.parent


def _model(prompt, schema):
    """Right and sure on most items; on every fourth item wrong, with answers that change between draws."""
    item = int(re.search(r"\(item (\d+)\)", prompt).group(1))
    _model.calls[item] = _model.calls.get(item, 0) + 1
    if item % 4:
        return {"reasoning": "add zero", "answer": "A", "confidence": 0.9}
    return {"reasoning": "guess", "answer": "BCD"[_model.calls[item] % 3], "confidence": 0.9}


_model.calls = {}


def test_mmlu_pro_track_end_to_end(tmp_path, mmlu_dir):
    root = tmp_path / "c"
    backend = InProcessBackend()
    caps = {TRACK: {"paid_usd": "1", "modal_usd": "1"}}
    manifest = runner.freeze_campaign(
        root, name="mmlu", seed=5, proofwriter_archive=None, quixbugs_repo=None, original_manifest=None,
        run_job=lambda j: backend.run(j, 60)[0], model_id="claude-haiku-5-5", track_caps=caps,
        extra_sources={"mmlu_pro_dir": mmlu_dir})
    section = manifest["tracks"][TRACK]
    assert section["phase"] == 7 and section["eligible"] == 260
    assert {g: len(v) for g, v in section["splits"].items()} == {"dev": 40, "A": 80, "B": 80}
    tasks = (root / "inputs" / TRACK / "tasks.json").read_text()
    assert '"answer"' not in tasks and "q1\"" not in tasks  # labels stay with the grader; physics left out
    ctx = runner.Context(root=root, manifest=manifest, model=ScriptedModel(_model, model_id="claude-haiku-5-5"),
                         backend=backend, budget=Budget({}, caps), workers=2)
    ev = runner.run_campaign(ctx, [TRACK])["tracks"][TRACK]
    assert ev["state"] == "completed", ev.get("reason")
    for group in ("A", "B"):
        cal = ev["calibration"][group]
        assert cal["brier_lower"] and cal["selective_error_lower"]
        assert cal["candidate"]["error_at_80_coverage"] < cal["baseline"]["error_at_80_coverage"]
        assert cal["baseline"]["accuracy"] == cal["candidate"]["accuracy"] < 1  # same answers, better confidence
    assert ev["gate_passed"] and ev["regressions_ok"] and ev["pooled_brier_sign_flip_p"] < 0.05
    assert runner.verify_reproduction(ctx)["byte_identical"]


def test_freeze_refuses_unpinned_data(tmp_path, mmlu_dir):
    (mmlu_dir / "test-00000-of-00001.parquet").write_bytes(b"changed")
    with pytest.raises(CampaignError, match="pinned hash"):
        mmlu_pro.freeze({"mmlu_pro_dir": mmlu_dir}, tmp_path / "i", tmp_path / "g", 1)


def test_freeze_refuses_too_few_items(tmp_path, mmlu_dir):
    with pytest.raises(CampaignError, match="needed"):
        mmlu_pro.freeze({"mmlu_pro_dir": mmlu_dir}, tmp_path / "i", tmp_path / "g", 1, {"dev": 300})


def test_run_task_parses_votes_and_failures():
    task = {"question": "q", "options": ["1", "2", "3"]}
    replies = iter([{"reasoning": "", "answer": "(b)", "confidence": 80}, "not json",
                    {"reasoning": "", "answer": "B", "confidence": 0.6}])

    def call(prompt, schema, tokens):
        r = next(replies)
        return r if isinstance(r, str) else json.dumps(r)

    out = mmlu_pro.run_task(task, "conf[incumbent]", {"samples": 3}, call, None, None)
    assert out["answer"] == "B" and out["agreement"] == round(2 / 3, 6) and out["mean_stated"] == 0.7
    assert out["confidence"] == round(0.5 * 2 / 3 + 0.35, 6) and out["draws"][1] is None
    bad = iter([{"reasoning": "", "answer": "Z", "confidence": 0.9}])
    assert mmlu_pro.run_task(task, "direct", {}, lambda *a: json.dumps(next(bad)), None, None) == {
        "error": "invalid_response"}

    def refuse(*_):
        raise ModelFailure("refusal")

    assert mmlu_pro.run_task(task, "direct", {}, refuse, None, None) == {"error": "refusal"}
    assert mmlu_pro.run_task(task, "x", {"samples": 2}, refuse, None, None) == {"error": "invalid_response"}
    nan = iter([{"reasoning": "", "answer": "A", "confidence": "high"}])
    assert mmlu_pro.run_task(task, "direct", {}, lambda *a: json.dumps(next(nan)), None, None)["error"]


def test_grading_categories_and_platt():
    labels = {t: {"answer": "A", "kind": "mmlu"} for t in "abcdef"}
    answers = {"a": {"answer": "A", "confidence": 0.9}, "b": {"answer": "B", "confidence": 0.2},
               "c": {"answer": "A", "confidence": 0.3}, "d": {"answer": "B", "confidence": 0.8},
               "e": {"error": "refusal"}, "f": {"state": "infra_failed"}}
    graded = mmlu_pro.grade_in_worker({"labels": labels, "answers": {"x": answers}})["x"]
    assert {t: g["category"] for t, g in graded.items()} == {
        "a": "correct", "b": "abstain_right", "c": "underconfident_right", "d": "overconfident_wrong",
        "e": "refusal", "f": "infra_failed"}
    assert [graded[t]["correct"] for t in "abcdef"] == [True, True, False, False, False, False]
    shifted = mmlu_pro.grade_in_worker({"labels": labels, "answers": {"x": answers}, "platt": {"x": [1.0, 3.0]}})
    assert shifted["x"]["c"]["category"] == "correct"
    a, b = mmlu_pro.platt_fit([(0.9, True)] * 5 + [(0.9, False)] * 5)
    assert abs(mmlu_pro.platt_apply(0.9, (a, b)) - 0.5) < 0.05
    assert mmlu_pro.platt_fit([]) == (1.0, 0.0)
    assert mmlu_pro.kind_of("scibench-stat") == "scibench" and mmlu_pro.kind_of("ori_mmlu-x") == "mmlu"
    assert mmlu_pro.exposure_strings(labels) == {}
    assert mmlu_pro.options_key(mmlu_pro.INCUMBENT) == "conf[incumbent]"
    assert mmlu_pro.options_key({**mmlu_pro.INCUMBENT, "samples": 5}) == "conf[samples=5]"


def test_metrics_share_ties_and_regression():
    tied = {f"t{i}": {"confidence": 0.9, "accurate": i < 6} for i in range(10)}
    m = mmlu_pro.metrics(tied)
    assert m["error_at_80_coverage"] == 0.4 and m["accuracy"] == 0.6  # ties shared, not ordered by id
    ranked = {**tied, **{f"t{i}": {"confidence": 0.1, "accurate": False} for i in (6, 7)}}
    assert mmlu_pro.metrics(ranked)["error_at_80_coverage"] == 0.25
    assert mmlu_pro.metrics({}) == {"n": 0}
    assert mmlu_pro.metrics({"x": {"confidence": None, "accurate": False}})["brier"] == 0.0
    rose = f"development Brier rose {mmlu_pro.metrics(ranked)['brier']}->{mmlu_pro.metrics(tied)['brier']}"
    assert mmlu_pro.regression_ok(ranked, tied) == (False, rose)
    assert mmlu_pro.regression_ok(tied, ranked) == (True, "ok")

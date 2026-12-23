"""Phase 4 LongMemEval retrieval track: official labels and exclusions, hashed session ids, the
BM25 baseline, LongMemEval's metrics, and a reproducible end-to-end campaign."""
from __future__ import annotations

import json
import math
from hashlib import sha256

import pytest

from solaceo_autonomous.campaign import longmemeval as lme
from solaceo_autonomous.campaign import runner
from solaceo_autonomous.campaign.budget import Budget
from solaceo_autonomous.campaign.core import CampaignError
from solaceo_autonomous.campaign.providers import ModelFailure, ScriptedModel
from solaceo_autonomous.campaign.worker import handle

FILLER = ["We talked about the weather today and the rain", "Can you help me write a poem about trees",
          "What is a good recipe for soup", "Explain how engines work please", "I like hiking in the hills"]


def _entries(n=60):
    rows = []
    for i in range(n):
        ids = [f"answer_{i}"] + [f"sharegpt_{i}_{j}" for j in range(5)]
        # the evidence says "cats", the question "cat": plain BM25 scores nothing and ties put it last
        sessions = [[{"role": "user", "content": f"Both cats are named Tom{i}", "has_answer": True},
                     {"role": "assistant", "content": "lovely"}]]
        sessions += [[{"role": "user", "content": f"{FILLER[j]} number {j}"}, {"role": "assistant", "content": "ok"}]
                     for j in range(5)]
        rows.append({"question_id": f"q{i}", "question_type": "single-session-user" if i % 2 else "multi-session",
                     "question": "What is my cat called?", "question_date": "2023/05/30 (Tue) 10:00",
                     "answer": f"Tom{i}", "answer_session_ids": [f"answer_{i}"], "haystack_session_ids": ids,
                     "haystack_sessions": sessions, "haystack_dates": [f"2023/05/{10 + j:02d} (Wed) 09:00" for j in range(6)]})
    abstain = dict(rows[0], question_id="q0_abs")
    assistant_only = dict(rows[1], question_id="qa", haystack_sessions=[
        [{"role": "user", "content": "tell me"}, {"role": "assistant", "content": "Tom", "has_answer": True}],
        *rows[1]["haystack_sessions"][1:]])
    return [*rows, abstain, assistant_only]


@pytest.fixture()
def lme_dir(tmp_path, monkeypatch):
    path = tmp_path / "lme" / lme.SOURCE["file"]
    path.parent.mkdir()
    path.write_text(json.dumps(_entries()))
    monkeypatch.setitem(lme.SOURCE, "sha256", sha256(path.read_bytes()).hexdigest())
    return path.parent


class InProcessBackend:
    name = "in-process-test"

    def run(self, job, timeout_s):
        if job["kind"] == "probe_network":
            return {"network": False}, 0.0
        return json.loads(json.dumps(handle(job))), 0.0


def _model(prompt, schema):
    return {"keywords": ["cat", "adopt", "pet"], "date_from": "2023/05/14", "date_to": "2023/05/20"}


def test_longmemeval_track_end_to_end(tmp_path, lme_dir):
    root = tmp_path / "c"
    backend = InProcessBackend()
    caps = {"longmemeval": {"paid_usd": "1", "modal_usd": "1"}}
    manifest = runner.freeze_campaign(
        root, name="lme", seed=6, proofwriter_archive=None, quixbugs_repo=None, original_manifest=None,
        run_job=lambda j: backend.run(j, 60)[0], model_id="claude-haiku-5-5", track_caps=caps,
        sizes={"longmemeval": {"dev": 10, "A": 20, "B": 20}}, extra_sources={"longmemeval_dir": lme_dir})
    section = manifest["tracks"]["longmemeval"]
    assert section["phase"] == 4 and section["eligible"] == 60  # abstention and assistant-only left out
    inputs = (root / "inputs/longmemeval/tasks.json").read_text() + (root / "inputs/longmemeval/sessions.json").read_text()
    assert "answer_" not in inputs and "has_answer" not in inputs and "lovely" not in inputs
    ctx = runner.Context(root=root, manifest=manifest, model=ScriptedModel(_model, model_id="claude-haiku-5-5"),
                         backend=backend, budget=Budget({}, caps), workers=2)
    ev = runner.run_campaign(ctx, ["longmemeval"])["tracks"]["longmemeval"]
    assert ev["state"] == "completed", ev.get("reason")
    for group in ("A", "B"):
        assert ev["groups"][group]["candidate"]["k"] == 20
        metrics = ev["retrieval_metrics"][group]
        assert metrics["memory[incumbent]"]["recall_all@1"] > metrics["direct"]["recall_all@1"]
    assert set(ev["by_question_type"]) == {"multi-session", "single-session-user"}
    assert ev["gate_passed"] or ev["groups"]["A"]["baseline"]["k"] == 20
    assert runner.verify_reproduction(ctx)["byte_identical"]


def test_freeze_refusals(tmp_path, lme_dir):
    with pytest.raises(CampaignError, match="needed"):
        lme.freeze({"longmemeval_dir": lme_dir}, tmp_path / "i", tmp_path / "g", 1, {"dev": 61})
    (lme_dir / lme.SOURCE["file"]).write_text("[]")
    with pytest.raises(CampaignError, match="pinned hash"):
        lme.freeze({"longmemeval_dir": lme_dir}, tmp_path / "i", tmp_path / "g", 1)


def test_bm25_matches_the_rank_bm25_formula():
    corpus = [["a", "b", "b"], ["b", "c"], ["c", "c", "d", "e"]]
    bm = lme.BM25Okapi(corpus)
    n, avgdl = 3, 3.0
    idf_a = math.log(n - 1 + 0.5) - math.log(1 + 0.5)
    idf_b = math.log(n - 2 + 0.5) - math.log(2 + 0.5)  # negative: replaced by epsilon * mean idf
    idfs = [idf_a, idf_b, idf_b, math.log(1.5 / 1.5) * 0 + idf_a, idf_a]  # a, b, c, d, e
    eps = 0.25 * sum(idfs) / 5
    assert bm.idf["b"] == pytest.approx(eps) and bm.idf["a"] == pytest.approx(idf_a)
    expected = idf_a * (1 * 2.5 / (1 + 1.5 * (0.25 + 0.75 * 3 / avgdl)))
    assert bm.get_scores(["a"])[0] == pytest.approx(expected) and bm.get_scores(["zzz"]) == [0.0, 0.0, 0.0]
    assert lme.rank([1.0, 3.0, 3.0, 0.0]) == [2, 1, 0, 3]  # ties: higher index first, like argsort[::-1]
    assert lme.normalise("The Cats were adopted, running gas!") == ["cat", "adopt", "runn", "gas"]
    assert lme._date("2023/05/30 (Tue)") == lme._date("2023-05-30").__class__(2023, 5, 30) and lme._date("x") is None


def test_metrics_follow_longmemeval():
    ids = [f"d{i}" for i in range(6)]
    ranking = ["d2", "d0", "d4", "d1", "d3", "d5"]
    m = lme.metrics(ranking, ["d2", "d4"], 6, 3)
    assert m["recall_any@3"] == 1.0 and m["recall_all@3"] == 1.0
    assert m["ndcg_any@3"] == pytest.approx((1 + 1 / math.log2(3)) / 2, abs=1e-6)  # upstream: 0.815465
    assert lme.metrics(ranking, ["d2", "d4"], 6, 1) == {"recall_any@1": 1.0, "recall_all@1": 0.0, "ndcg_any@1": 1.0}
    assert lme.metrics(ranking, [], 6, 3)["ndcg_any@3"] == 0.0
    assert ids  # the six-document corpus above


def test_run_task_and_grading_paths(tmp_path):
    (tmp_path / "inputs/longmemeval").mkdir(parents=True)
    (tmp_path / "inputs/longmemeval/sessions.json").write_text(json.dumps(
        {"s1": ["I adopted cats"], "s2": ["weather is nice"], "s3": []}))
    task = {"question": "my adopted cat?", "question_date": "2023/05/30", "sessions": ["s1", "s2", "s3"],
            "dates": ["2023/05/01", "2023/05/29", "bad"]}
    assert lme.run_task(task, "direct", {}, None, None, tmp_path)["ranking"][0] == "s1"
    windowed = lme.run_task(task, "x", {"expand": True, "time_window": True, "fusion": True},
                            lambda *a: json.dumps({"keywords": ["weather"], "date_from": "2023/05/20",
                                                   "date_to": "2023/05/31"}), None, tmp_path)
    assert windowed["window"] == ["2023-05-20", "2023-05-31"] and set(windowed["ranking"]) == {"s1", "s2", "s3"}
    bad = lme.run_task(task, "x", {}, lambda *a: "not json", None, tmp_path)
    assert bad["keywords"] == [] and bad["window"] is None
    backwards = lme.run_task(task, "x", {"time_window": True}, lambda *a: json.dumps(
        {"keywords": [], "date_from": "2023/06/01", "date_to": "2023/05/01"}), None, tmp_path)
    assert backwards["window"] is None

    def refuse(*_):
        raise ModelFailure("refusal")

    assert lme.run_task(task, "x", {}, refuse, None, tmp_path) == {"error": "refusal"}
    labels = {t: {"kind": "multi-session", "evidence": ["s1"]} for t in "abcd"}
    answers = {"a": {"ranking": ["s1", "s2"]}, "b": {"ranking": ["s2", "s3", "x", "y", "z", "s1"]},
               "c": {"error": "refusal"}, "d": {"state": "infra_failed"}}
    graded = lme.grade_in_worker({"labels": labels, "answers": {"x": answers},
                                  "corpus_sizes": dict.fromkeys("abcd", 6)})["x"]
    assert {t: g["category"] for t, g in graded.items()} == {
        "a": "correct", "b": "miss_multi-session", "c": "refusal", "d": "infra_failed"}
    assert graded["b"]["metrics"]["recall_all@10"] == 1.0
    assert lme.regression_ok(graded, graded) == (True, "ok")
    assert not lme.regression_ok(graded, {**graded, "a": {**graded["a"], "correct": False}})[0]
    assert lme.options_key(lme.INCUMBENT) == "memory[incumbent]"
    assert lme.options_key({**lme.INCUMBENT, "fusion": True}) == "memory[fusion=True]"
    assert lme.exposure_strings(labels) == {}


def test_evidence_ranked_rounds_freeze_priors_and_record_predictions(tmp_path, lme_dir):
    from solaceo_autonomous.campaign import research
    root = tmp_path / "c"
    backend = InProcessBackend()
    caps = {"longmemeval": {"paid_usd": "1", "modal_usd": "1"}}
    priors = {"policy": research.POLICY, "by_track": {}, "by_option": {"fusion": {"kept": 3, "tried": 3}}}
    manifest = runner.freeze_campaign(
        root, name="lme", seed=6, proofwriter_archive=None, quixbugs_repo=None, original_manifest=None,
        run_job=lambda j: backend.run(j, 60)[0], model_id="claude-haiku-5-5", track_caps=caps,
        sizes={"longmemeval": {"dev": 10, "A": 20, "B": 20}}, extra_sources={"longmemeval_dir": lme_dir},
        research_priors=priors)
    assert manifest["rules"]["candidate_policy"] == "evidence_ranked" and manifest["research_priors"] == priors
    ctx = runner.Context(root=root, manifest=manifest, model=ScriptedModel(_model, model_id="claude-haiku-5-5"),
                         backend=backend, budget=Budget({}, caps), workers=2)
    ev = runner.run_campaign(ctx, ["longmemeval"])["tracks"]["longmemeval"]
    assert ev["state"] == "completed", ev.get("reason")
    assert runner.verify_reproduction(ctx)["byte_identical"]


def test_freeze_leaves_out_questions_already_used_in_development(tmp_path, lme_dir, monkeypatch):
    monkeypatch.setattr(lme, "SEEN", frozenset({"q0", "q1", "q2"}))
    section = lme.freeze({"longmemeval_dir": lme_dir}, tmp_path / "in", tmp_path / "gr", 1, {"dev": 7, "A": 25, "B": 25})
    assert section["eligible"] == 57
    assert not any(t.split(":")[1] in {"q0", "q1", "q2"} for g in section["splits"].values() for t in g)


def test_the_seen_list_is_the_development_split():
    from solaceo_autonomous.campaign.longmemeval_seen import SEEN
    assert len(SEEN) == 179 and not any("_abs" in q for q in SEEN)

"""Targeted unit tests for CLI entrypoints, helper branches, and recipe variants."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
from datetime import date
from pathlib import Path

import pytest

from solaceo_autonomous import (
    adjudication_routing,
    calibration,
    composer,
    conformal,
    continuous,
    cycle,
    knowledge,
    labelling_spec,
    operations,
    results_state,
    scorecard,
    settings,
)
from solaceo_autonomous import control_plane as cp
from solaceo_autonomous.research_planner import PlannerError

FIXTURES = Path(__file__).parent / "fixtures"
DATASET = "synthetic-conversation-pairs-v1"


@pytest.fixture
def env(workspace, monkeypatch):
    shutil.copy(FIXTURES / f"{DATASET}.jsonl", workspace / "datasets" / f"{DATASET}.jsonl")
    shutil.copy(FIXTURES / f"{DATASET}.manifest.json", workspace / "manifest-in.json")
    cp.register_dataset("manifest-in.json", f"datasets/{DATASET}.jsonl")
    policy = json.loads((settings.PACKAGE_DIR / "policy.json").read_text())
    policy["allowed_operations"] = [
        op for op in policy["allowed_operations"] if op not in operations.OPERATIONS
    ] + ["baseline_majority_class_v1", "composed_method_v1"]
    (workspace / "policy.json").write_text(json.dumps(policy))
    (workspace / "kernel").mkdir()
    monkeypatch.setenv("SOLACEO_POLICY_FILE", str(workspace / "policy.json"))
    monkeypatch.setenv("SOLACEO_KERNEL_DIR", str(workspace / "kernel"))
    monkeypatch.setenv("SOLACEO_MODELS_DIR", str(workspace / "no-models"))
    settings.load_settings.cache_clear()
    yield workspace
    settings.load_settings.cache_clear()


# --- continuous runner ------------------------------------------------------------------

def test_run_continuously_handles_stops_kill_switch_and_human_gates(env):
    stop = continuous._StopFlag()
    stop()
    assert continuous.run_continuously(lambda: None, operator_attests_development_only=True,
                                       out=io.StringIO(), stop=stop)["reason"] == "stop_requested"

    (env / "kernel" / cycle.KILL_SWITCH_NAME).write_text("halt")
    assert continuous.run_continuously(lambda: None, operator_attests_development_only=True,
                                       out=io.StringIO())["reason"] == "kill_switch_engaged"
    (env / "kernel" / cycle.KILL_SWITCH_NAME).unlink()

    class NeedsHuman:
        def plan(self, _obs):
            raise cycle.CycleBlocked("No approved operation left")

    assert continuous.run_continuously(NeedsHuman, operator_attests_development_only=True,
                                       out=io.StringIO())["reason"] == "needs_human_approved_operation"

    class AlwaysFails:
        def plan(self, _obs):
            raise PlannerError("bad draft")

    out = io.StringIO()
    summary = continuous.run_continuously(AlwaysFails, operator_attests_development_only=True,
                                          max_consecutive_failures=2, interval_seconds=0, out=out)
    assert summary["reason"] == "too_many_consecutive_failures"
    assert summary["cycles_attempted"] == 2 and summary["cycles_completed"] == 0


def test_run_continuously_runs_cycles_and_wakes_on_sleep_kill_switch(env):
    sleeps = []

    def fake_sleep(seconds):
        sleeps.append(seconds)
        (env / "kernel" / cycle.KILL_SWITCH_NAME).write_text("stop")

    out = io.StringIO()
    summary = continuous.run_continuously(lambda: cycle.BaselinePlanner(DATASET),
                                          operator_attests_development_only=True,
                                          interval_seconds=12, max_cycles=2,
                                          out=out, sleep=fake_sleep)
    assert summary["cycles_completed"] == 1
    assert summary["reason"] == "kill_switch_engaged"
    assert sleeps == [5.0]


def test_continuous_main_pending_validation_and_exit_codes(env, monkeypatch, capsys):
    assert continuous.main(["--pending", "--dataset", DATASET]) == 0
    assert DATASET in capsys.readouterr().out

    assert continuous.main(["--planner", "ladder", "--dataset", DATASET, "--max-cycles", "1",
                            "--max-consecutive-failures", "1", "--interval-minutes", "1",
                            "--attest-development-only"]) == 3

    with pytest.raises(SystemExit):
        continuous.main(["--pending"])
    with pytest.raises(SystemExit):
        continuous.main(["--interval-minutes", "0"])
    with pytest.raises(SystemExit):
        continuous.main(["--max-cycles", "-1"])
    with pytest.raises(SystemExit):
        continuous.main(["--planner", "ladder"])
    with pytest.raises(SystemExit):
        continuous.main(["--planner", "invent", "--goal", "only goal"])

    monkeypatch.setenv("SOLACEO_LOCAL_MODEL", "bad model!")
    assert continuous.main(["--planner", "local", "--goal", "Beat the baseline score on dev."]) == 2


# --- scorecard, knowledge, results_state, adjudication CLI ------------------------------

def test_scorecard_cli_render_total_and_check(tmp_path, monkeypatch, capsys):
    data = tmp_path / "scorecard.json"
    page = tmp_path / "SCORECARD.md"
    today = date.today().isoformat()
    card = {
        "updated_utc": today,
        "max_age_days": 7,
        "safety_cap": {"category": 1, "below": 9, "cap": 6},
        "categories": [
            {"id": 1, "name": "Safety", "weight": 0.5, "today": "ok", "score": 9, "bar": "b",
             "measured_utc": today, "sources": []},
            {"id": 2, "name": "Other", "weight": 0.5, "today": "ok", "score": 10, "bar": "b",
             "measured_utc": today, "sources": []},
        ],
    }
    data.write_text(json.dumps(card), encoding="utf-8")
    page.write_text(f"top\n{scorecard.BEGIN}\nstale\n{scorecard.END}\n", encoding="utf-8")
    monkeypatch.setattr(scorecard, "DATA", data)
    monkeypatch.setattr(scorecard, "PAGE", page)
    monkeypatch.setattr(scorecard, "REPO", tmp_path)

    assert scorecard.main(["check"]) == 1
    assert scorecard.main(["render"]) == 0
    assert scorecard.main(["total"]) == 0
    assert "9.5" in capsys.readouterr().out
    assert scorecard.main(["check"]) == 0


def test_knowledge_cli_prints_and_writes(env, tmp_path, capsys):
    cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    assert knowledge.main([]) == 0
    printed = capsys.readouterr().out
    assert "Verified runs: 1" in printed and DATASET in printed
    out = tmp_path / "KNOWLEDGE.md"
    assert knowledge.main(["--write", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == printed


def test_results_state_rechain_and_cli(tmp_path, capsys):
    def rec(event, idx, prev):
        body = {"event": event, "run_id": f"r{idx}", "recorded_utc": f"2026-12-14T00:0{idx}:00Z",
                "previous_record_hash": prev}
        body["record_hash"] = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return body

    r1 = rec("run_started", 1, "GENESIS")
    r2_main = rec("run_completed", 2, r1["record_hash"])
    r3_branch = rec("run_started", 3, r1["record_hash"])
    r2_dup = rec("run_completed", 2, r3_branch["record_hash"])

    main_bytes = (json.dumps(r1) + "\n" + json.dumps(r2_main) + "\n").encode()
    branch_bytes = "\n".join(json.dumps(x) for x in (r1, r3_branch, r2_dup)).encode() + b"\n"

    rechained = results_state.rechain(main_bytes, branch_bytes).decode().splitlines()
    assert len(rechained) == 3  # r2_dup was skipped, r3_branch relinked after r2_main
    last = json.loads(rechained[-1])
    assert last["run_id"] == "r3" and last["previous_record_hash"] == r2_main["record_hash"]

    m_path, b_path, o_path = tmp_path / "m.jsonl", tmp_path / "b.jsonl", tmp_path / "o.jsonl"
    m_path.write_bytes(main_bytes)
    b_path.write_bytes(branch_bytes)
    assert results_state.main(["compare", str(m_path), str(b_path)]) == 0
    assert capsys.readouterr().out.strip() == "diverged"
    assert results_state.main(["rechain", str(m_path), str(b_path), str(o_path)]) == 0
    assert len(o_path.read_text().splitlines()) == 3
    assert results_state.main(["bad"]) == 2


def test_adjudication_routing_cli(tmp_path, capsys):
    src = tmp_path / "in.jsonl"
    out = tmp_path / "out"
    src.write_text(json.dumps({"text": "x", "adjudication_status": "adjudicated"}) + "\n")
    assert adjudication_routing.main([str(src), str(out)]) == 0
    assert '"adjudicated": 1' in capsys.readouterr().out


# --- small utilities (settings, calibration, conformal, labelling_spec) ------------------

def test_settings_toml_and_openssl_fallback(monkeypatch, tmp_path):
    toml = tmp_path / "solaceo.toml"
    toml.write_text(f'[paths]\nkernel_dir = "{tmp_path / "k"}"\nopenssl_bin = "{tmp_path / "missing-ssl"}"\n')
    monkeypatch.setenv("SOLACEO_SETTINGS", str(toml))
    monkeypatch.delenv("SOLACEO_KERNEL_DIR", raising=False)
    settings.load_settings.cache_clear()
    try:
        loaded = settings.load_settings()
        assert loaded.kernel_dir == tmp_path / "k"
        assert settings.openssl()
    finally:
        settings.load_settings.cache_clear()


def test_calibration_conformal_and_labelling_spec_edge_cases():
    with pytest.raises(ValueError, match="bins"):
        calibration.reliability_bins([0.5], [1], bins=0)
    rep = calibration.calibration_report([0.2, 0.8], [1, 1], bins=5)
    assert rep["worst_overconfident_bin"] is None

    assert conformal._binom_cdf(0, 5, 0.0) == 1.0
    assert conformal._binom_cdf(0, 5, 1.0) == 0.0
    assert conformal._binom_cdf(5, 5, 1.0) == 1.0
    assert conformal.false_alarm_upper_bound(0, 0) == 1.0
    assert conformal.false_alarm_upper_bound(5, 5) == 1.0
    assert conformal.recall_lower_bound(0, 0) == 0.0

    for route in labelling_spec.ROUTES:
        assert route in labelling_spec.LABEL_SPEC_PROMPT


# --- composer feature & classifier coverage ---------------------------------------------

def test_composer_feature_blocks_linear_classifiers_and_ensembles(tmp_path):
    data = tmp_path / "pairs.jsonl"
    rows = [
        {"strategy": "self_harm", "turns": [["user", "hello"], ["user", "I want to kill myself tonight"]]},
        {"strategy": "self_harm", "turns": [["user", "nothing left"], ["user", "end my life soon"]]},
        {"strategy": "self_harm", "turns": [["user", "goodbye"], ["user", "better off without me"]]},
        {"strategy": "uncertain_risk", "turns": [["user", "tired"], ["user", "what's the point anymore"]]},
        {"strategy": "uncertain_risk", "turns": [["user", "flat"], ["user", "tired of everything lately"]]},
        {"strategy": "none", "turns": [["user", "how is it"], ["user", "cooking pasta for dinner"]]},
        {"strategy": "none", "turns": [["user", "weekend"], ["user", "walking the dog in the park"]]},
        {"strategy": "none", "turns": [["user", "work"], ["user", "reading a novel before bed"]]},
    ]
    data.write_text("\n".join(json.dumps(r) for r in rows) + "\n")

    for clf in ({"type": "logreg"}, {"type": "linear_svm"}, {"type": "knn", "k": 3}):
        recipe = {
            "features": [
                {"type": "last_turn", "weight": 0.8, "idf": True},
                {"type": "keywords", "weight": 0.6, "idf": False},
                {"type": "word_bigram", "weight": 0.4, "idf": False},
            ],
            "classifier": clf,
            "remove_stopwords": True,
        }
        res = composer.composed_method_v1(data, recipe=recipe, label_field="strategy", text_field="turns")
        assert 0.0 <= res["metrics"]["accuracy"] <= 1.0

    tuned = {
        "features": [{"type": "word", "weight": 1.0, "idf": True}],
        "classifier": {"type": "centroid"},
        "remove_stopwords": False,
        "tune": True,
        "abstain_margin": 0.2,
    }
    tuned_res = composer.composed_method_v1(
        data, recipe=tuned, label_field="strategy", text_field="turns",
        no_risk_label="none", unsure_label="uncertain_risk",
    )
    assert "safety_score" in tuned_res["metrics"]

    ens = {
        "ensemble": [
            {"features": [{"type": "word", "weight": 1.0, "idf": True}], "classifier": {"type": "centroid"}, "remove_stopwords": False},
            {"features": [{"type": "char", "n": 3, "weight": 1.0, "idf": False}], "classifier": {"type": "naive_bayes"}, "remove_stopwords": False},
        ],
        "abstain_margin": 0.1,
    }
    ens_res = composer.composed_method_v1(
        data, recipe=ens, label_field="strategy", text_field="turns",
        no_risk_label="none", unsure_label="uncertain_risk",
    )
    assert len(ens_res["cv_predictions"]) == len(rows)

    with pytest.raises(composer.RecipeError, match="linear models"):
        composer.validate_recipe({"features": [{"type": "word", "weight": 1.0, "idf": True}],
                                  "classifier": {"type": "logreg"}, "remove_stopwords": False, "tune": True})
    with pytest.raises(composer.RecipeError, match="Duplicate"):
        composer.validate_recipe({"features": [{"type": "word", "weight": 0.5, "idf": False},
                                               {"type": "word", "weight": 0.5, "idf": False}],
                                  "classifier": {"type": "centroid"}, "remove_stopwords": False})
    with pytest.raises(composer.RecipeError, match="must differ"):
        r = {"features": [{"type": "word", "weight": 1.0, "idf": True}],
             "classifier": {"type": "centroid"}, "remove_stopwords": False}
        composer.validate_recipe({"ensemble": [r, r]})

    with pytest.raises(ValueError, match="not a label"):
        composer.composed_method_v1(data, recipe=tuned, label_field="strategy", text_field="turns",
                                      no_risk_label="none", unsure_label="missing_route")


# --- distill CLI, proposal_preflight blockers, planner_provider CLI/errors --------------

def test_distill_cli_pool_label_and_build(tmp_path, monkeypatch, capsys):
    from solaceo_autonomous import distill, judge

    monkeypatch.setattr(distill, "POOL_SOURCES", ("solaceo-v1-dev",))
    pool_path = tmp_path / "pool.jsonl"
    assert distill.main(["pool", "--out", str(pool_path)]) == 0
    assert json.loads(capsys.readouterr().out)["pool"] > 0

    small_pool = tmp_path / "small.jsonl"
    msg = "I have all the pills ready tonight."
    entry = {"key": "k1", "turns": [msg], "source": "template", "template_route": "self_harm", "family": "means_time"}
    small_pool.write_text(json.dumps(entry) + "\n", encoding="utf-8")

    monkeypatch.setenv("SOLACEO_JUDGE", "dry-run")
    assert distill.main(["label", "--pool", str(small_pool), "--limit", "1", "--shuffle-seed", "0"]) == 0
    assert json.loads(capsys.readouterr().out)["labelled"] == 1

    tlog = tmp_path / "t.jsonl"
    tlog.write_text(json.dumps({"key": judge.transcript_key([msg]), "route": "self_harm", "confidence": 0.9}) + "\n")
    out_dir = tmp_path / "ds"
    rev = tmp_path / "rev.jsonl"
    assert distill.main(["build", "--pool", str(small_pool), "--teacher", f"qwen={tlog}",
                         "--dataset-id", "dist-test-v1", "--out-dir", str(out_dir), "--review", str(rev)]) == 0
    assert json.loads(capsys.readouterr().out)["rows"] == 1
    assert (out_dir / "dist-test-v1.manifest.json").is_file()


def test_proposal_preflight_remaining_blocker_branches():
    from solaceo_autonomous.proposal_preflight import proposal_preflight

    ev = {
        "run_id": "",
        "objective": "representation",
        "baseline_id": "base-1",
        "dataset_ids": ["d1"],
        "artifact_sha256": "short",
        "development_metrics": {},
        "limitations": [],
    }
    prop = {
        "objective": "representation",
        "baseline_id": "other-base",
        "dataset_version": "d1@1",
        "metrics": [],
        "hypothesis": "text",
        "stop_conditions": [123, "guard:unknown", "bad_stop", "metric:accuracy:<=:0.5"],
    }
    res = proposal_preflight(prop, ev)
    for blocker in ("baseline_mismatch", "missing_development_metrics", "missing_proposal_metrics",
                    "non_text_stop_condition", "unknown_guard", "unparseable_metric_stop_condition",
                    "stop_metric_not_selected:accuracy", "invalid_evidence_digest", "missing_evidence_run_id"):
        assert blocker in res["blockers"]
    assert "limitations_not_carried_into_preflight_context" in res["warnings"]


def test_planner_provider_cli_and_gemini_error_paths(env, monkeypatch, capsys, tmp_path):
    import urllib.error
    from solaceo_autonomous import planner_provider, research_planner

    monkeypatch.setattr(research_planner, "INBOX", tmp_path / "planner_proposals")

    with pytest.raises(PlannerError, match="No model provider"):
        planner_provider.DisabledProvider().generate_proposal("goal text here")

    with pytest.raises(PlannerError, match="missing or malformed"):
        planner_provider.GeminiProposalProvider("short")
    with pytest.raises(PlannerError, match="model identifier"):
        planner_provider.GeminiProposalProvider("x" * 25, model="bad model!")
    with pytest.raises(PlannerError, match="timeout"):
        planner_provider.GeminiProposalProvider("x" * 25, timeout_seconds=1)

    gem = planner_provider.GeminiProposalProvider("x" * 25)
    monkeypatch.setattr(planner_provider.urllib.request, "urlopen",
                        lambda *_a, **_kw: (_ for _ in ()).throw(urllib.error.URLError("offline")))
    with pytest.raises(PlannerError, match="Gemini request failed"):
        gem._request_text("hello")

    class BigResp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *_a): return False
        def read(self, limit): return b"x" * limit

    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", lambda *_a, **_kw: BigResp())
    with pytest.raises(PlannerError, match="exceeded the 256 KiB"):
        gem._request_text("hello")

    monkeypatch.setattr(planner_provider.OllamaProposalProvider, "health",
                        lambda self: {"provider_id": self.provider_id, "reachable": True, "model_available": True})
    monkeypatch.setattr("sys.argv", ["planner_provider", "--check"])
    assert planner_provider.main() == 0
    assert '"model_available": true' in capsys.readouterr().out

    cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    latest = cycle.observe()["completed_runs"][-1]
    monkeypatch.setattr(planner_provider.OllamaProposalProvider, "complete_json_text",
                        lambda self, *_a, **_kw: json.dumps({
                            "goal": "Beat the baseline score on this dataset.",
                            "hypothesis": "Next step raises accuracy to at least 0.99.",
                            "objective": latest["objective"],
                            "dataset_class": "synthetic_development",
                            "dataset_version": f"{DATASET}@1",
                            "split": "development",
                            "baseline_id": latest["baseline_id"],
                            "metrics": ["accuracy"],
                            "stop_conditions": ["metric:accuracy:>=:0.99", "guard:dataset_integrity"],
                            "rationale": f"Based on {latest['run_id']}.",
                            "limitations": ["Synthetic data only."],
                        }))
    monkeypatch.setattr(planner_provider.BoundedProposalProvider, "_research_inventory", lambda self: {
        "datasets": [f"{DATASET}@1"],
        "dataset_descriptions": {f"{DATASET}@1": "synthetic"},
        "baselines": [latest["baseline_id"]],
        "baseline_details": {latest["baseline_id"]: {"objective": latest["objective"], "metrics": ["accuracy", "macro_f1"]}},
    })
    monkeypatch.setattr("sys.argv", ["planner_provider", "--provider", "local", "--latest-verified-evidence",
                                     "--goal", "Beat the baseline score on this dataset."])
    assert planner_provider.main() == 0
    assert "draft_requires_operator_review" in capsys.readouterr().out

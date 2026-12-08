from solaceo_autonomous.proposal_preflight import proposal_preflight


def evidence():
    return {
        "run_id": "contrastive-representation-003",
        "objective": "representation",
        "baseline_id": "contrastive-representation-benchmark-v3",
        "dataset_ids": ["contrastive-dev-v3"],
        "artifact_sha256": "a" * 64,
        "development_metrics": {
            "fixed-heuristic": {"accuracy": 0.78125, "macro_f1": 0.787476, "pair_consistency": 0.6875},
            "tfidf-centroid": {"accuracy": 0.8125, "macro_f1": 0.804167, "pair_consistency": 0.625},
            "hashed-ngram": {"accuracy": 0.65625, "macro_f1": 0.629761, "pair_consistency": 0.5625},
        },
        "limitations": ["Assistant-authored synthetic labels only."],
    }


def proposal():
    return {
        "objective": "representation",
        "baseline_id": "contrastive-representation-benchmark-v3",
        "dataset_version": "contrastive-dev-v3@3",
        "metrics": ["macro_f1"],
        "hypothesis": "Increasing macro_f1 to 0.82 will improve synthetic representation quality.",
        "stop_conditions": ["metric:macro_f1:>=:0.82", "guard:dataset_integrity"],
    }


def test_preflight_accepts_measurable_target_above_all_observed_controls():
    result = proposal_preflight(proposal(), evidence())
    assert result["status"] == "ready_for_operator_review"
    assert result["ready_for_operator_review"] is True
    assert result["observed_metric_maxima"]["macro_f1"] == 0.804167
    assert result["execution_enabled"] is False
    assert result["human_review_required"] is True


def test_preflight_blocks_target_not_above_best_observed_control():
    candidate = proposal()
    candidate["hypothesis"] = "Increasing macro_f1 to 0.80 will improve quality."
    candidate["stop_conditions"][0] = "metric:macro_f1:>=:0.80"
    result = proposal_preflight(candidate, evidence())
    assert "target_not_above_best_observed:macro_f1" in result["blockers"]


def test_preflight_blocks_hypothesis_and_stop_target_mismatch():
    candidate = proposal()
    candidate["hypothesis"] = "Increasing macro_f1 to 0.83 will improve quality."
    result = proposal_preflight(candidate, evidence())
    assert "hypothesis_target_not_aligned:macro_f1" in result["blockers"]


def test_preflight_blocks_metric_not_in_evidence():
    candidate = proposal()
    candidate["metrics"] = ["per_class_f1"]
    candidate["stop_conditions"][0] = "metric:per_class_f1:>=:0.82"
    candidate["hypothesis"] = "Increasing per_class_f1 to 0.82 will improve quality."
    result = proposal_preflight(candidate, evidence())
    assert "metric_not_observed:per_class_f1" in result["blockers"]


def test_preflight_blocks_unknown_metric_direction_and_less_equal():
    candidate = proposal()
    candidate["metrics"] = ["calibration_error"]
    candidate["stop_conditions"][0] = "metric:calibration_error:<=:0.10"
    result = proposal_preflight(candidate, evidence())
    assert "metric_not_observed:calibration_error" in result["blockers"]
    assert "metric_direction_unregistered:calibration_error" in result["blockers"]


def test_preflight_blocks_dataset_and_objective_mismatch():
    candidate = proposal()
    candidate["dataset_version"] = "other-dataset@1"
    candidate["objective"] = "retrieval"
    result = proposal_preflight(candidate, evidence())
    assert "dataset_mismatch" in result["blockers"]
    assert "objective_mismatch" in result["blockers"]

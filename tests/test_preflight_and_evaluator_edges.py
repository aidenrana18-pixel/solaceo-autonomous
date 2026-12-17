"""proposal_preflight blockers and independent_evaluator_contract input refusals."""
from __future__ import annotations

from pathlib import Path

import pytest

from solaceo_autonomous import independent_evaluator_contract as iec
from solaceo_autonomous.proposal_preflight import proposal_preflight
from solaceo_autonomous.research_planner import PlannerError

EVIDENCE = {"objective": "retrieval", "baseline_id": "b0", "dataset_ids": ["ds"], "artifact_sha256": "a" * 64,
            "development_metrics": {"m": {"accuracy": 0.8}}}
PROPOSAL = {"objective": "retrieval", "baseline_id": "b0", "dataset_version": "ds@1", "metrics": ["accuracy"],
            "hypothesis": "accuracy reaches 0.9", "stop_conditions": ["metric:accuracy:>=:0.9", "guard:dataset_integrity"]}


def _blockers(proposal=None, evidence=None):
    return proposal_preflight({**PROPOSAL, **(proposal or {})}, {**EVIDENCE, **(evidence or {})})["blockers"]


def test_preflight_refuses_non_objects() -> None:
    with pytest.raises(PlannerError):
        proposal_preflight([], {})


@pytest.mark.parametrize("proposal, evidence, blocker", [
    ({}, {"development_metrics": {}}, "missing_development_metrics"),
    ({}, {"development_metrics": {"m": 1}}, "malformed_metric_evidence"),
    ({"metrics": []}, {}, "missing_proposal_metrics"),
    ({"hypothesis": None}, {}, "missing_hypothesis"),
    ({"stop_conditions": "x"}, {}, "malformed_stop_conditions"),
    ({"stop_conditions": [5, "metric:accuracy:>=:0.9", "guard:dataset_integrity"]}, {}, "non_text_stop_condition"),
    ({"stop_conditions": ["guard:yolo", "metric:accuracy:>=:0.9"]}, {}, "unknown_guard"),
    ({"stop_conditions": ["vibes", "guard:dataset_integrity"]}, {}, "unparseable_metric_stop_condition"),
    ({"stop_conditions": ["metric:accuracy:<=:0.9", "guard:dataset_integrity"]}, {}, "metric_direction_mismatch:accuracy"),
    ({"stop_conditions": ["metric:accuracy:>=:0.7", "guard:dataset_integrity"], "hypothesis": "accuracy 0.7"}, {},
     "target_not_above_best_observed:accuracy"),
    ({"stop_conditions": ["metric:recall:>=:0.9", "guard:dataset_integrity"]}, {}, "stop_metric_not_selected:recall"),
    ({"metrics": ["loss"], "stop_conditions": ["metric:loss:>=:0.9", "guard:dataset_integrity"]},
     {"development_metrics": {"m": {"loss": 0.1}}}, "metric_direction_unregistered:loss"),
    ({"metrics": ["macro_f1"], "stop_conditions": ["metric:macro_f1:>=:0.9", "guard:dataset_integrity"]}, {},
     "stop_metric_not_observed:macro_f1"),
])
def test_preflight_blockers(proposal, evidence, blocker) -> None:
    assert blocker in _blockers(proposal, evidence)


METRICS = {"mean_cost": 0.5, "initial_intent_macro_f1": 0.9, "clarify_recall": 0.7, "pivot_accuracy": 0.6}


def _evaluate(tmp_path: Path, **over):
    args = dict(staged_bundle_path=tmp_path, expected_artifact_sha256="a" * 64, experiment_id="e", baseline_id="b",
                candidate_id="c", dataset_ids=["d"], baseline_metrics=METRICS, candidate_metrics=METRICS, sample_size=10)
    args.update(over)
    return iec.evaluate_staged_candidate(**args)


@pytest.mark.parametrize("over", [
    {"staged_bundle_path": "/nonexistent-dir"}, {"expected_artifact_sha256": "short"}, {"candidate_id": ""},
    {"dataset_ids": ["d", "d"]}, {"sample_size": True}, {"critical_safety_failures": -1},
    {"candidate_metrics": {"mean_cost": 0.5}}, {"candidate_metrics": {**METRICS, "clarify_recall": float("nan")}},
])
def test_evaluator_refuses_bad_inputs(tmp_path: Path, over) -> None:
    with pytest.raises(iec.EvaluationContractError):
        _evaluate(tmp_path, **over)

"""Deterministic quality preflight for research proposals.

This is a review aid, not an experiment executor or a substitute for human review.
"""
from __future__ import annotations

import re
from typing import Any

from .research_planner import PlannerError

_METRIC_STOP = re.compile(
    r"^metric:([a-z][a-z0-9_]*):(>=|<=):((?:0(?:\.[0-9]+)?|1(?:\.0+)?))$"
)
# These are bounded score metrics in the current synthetic representation benchmark.
# Unknown metrics require explicit direction metadata before this preflight can judge targets.
_HIGHER_IS_BETTER = {"accuracy", "macro_f1", "pair_consistency", "critical_recall", "safety_score",
                     "harmless_kept", "balanced_safety"}


def proposal_preflight(proposal: dict[str, Any], evidence: dict[str, Any]) -> dict[str, Any]:
    """Return deterministic blockers/warnings without modifying the proposal."""
    if not isinstance(proposal, dict) or not isinstance(evidence, dict):
        raise PlannerError("Proposal and evidence must be objects.")
    blockers: list[str] = []
    warnings: list[str] = []
    if proposal.get("objective") != evidence.get("objective"):
        blockers.append("objective_mismatch")
    if proposal.get("baseline_id") != evidence.get("baseline_id"):
        blockers.append("baseline_mismatch")
    dataset_token = str(proposal.get("dataset_version", "")).split("@", 1)[0]
    if evidence.get("dataset_ids") != [dataset_token]:
        blockers.append("dataset_mismatch")

    metric_values = evidence.get("development_metrics")
    if not isinstance(metric_values, dict) or not metric_values:
        blockers.append("missing_development_metrics")
        metric_values = {}
    observed: dict[str, list[float]] = {}
    for model_values in metric_values.values():
        if not isinstance(model_values, dict):
            blockers.append("malformed_metric_evidence")
            continue
        for metric, value in model_values.items():
            if isinstance(metric, str) and isinstance(value, (int, float)) and not isinstance(value, bool):
                observed.setdefault(metric, []).append(float(value))

    selected = proposal.get("metrics")
    if not isinstance(selected, list) or not selected:
        blockers.append("missing_proposal_metrics")
        selected = []
    for metric in selected:
        if metric not in observed:
            blockers.append(f"metric_not_observed:{metric}")

    hypothesis = proposal.get("hypothesis")
    if not isinstance(hypothesis, str):
        blockers.append("missing_hypothesis")
        hypothesis = ""
    conditions = proposal.get("stop_conditions")
    if not isinstance(conditions, list):
        blockers.append("malformed_stop_conditions")
        conditions = []
    metric_condition_count = 0
    guard_count = 0
    for condition in conditions:
        if not isinstance(condition, str):
            blockers.append("non_text_stop_condition")
            continue
        if condition.startswith("guard:"):
            if condition in {
                "guard:dataset_integrity",
                "guard:provenance_verified",
                "guard:no_validation_access",
                "guard:independent_review_required",
            }:
                guard_count += 1
            else:
                blockers.append("unknown_guard")
            continue
        match = _METRIC_STOP.fullmatch(condition)
        if not match:
            blockers.append("unparseable_metric_stop_condition")
            continue
        metric, operator, threshold_text = match.groups()
        threshold = float(threshold_text)
        metric_condition_count += 1
        if metric not in selected:
            blockers.append(f"stop_metric_not_selected:{metric}")
            continue
        if metric not in _HIGHER_IS_BETTER:
            blockers.append(f"metric_direction_unregistered:{metric}")
            continue
        if operator != ">=":
            blockers.append(f"metric_direction_mismatch:{metric}")
            continue
        if metric not in observed:
            blockers.append(f"stop_metric_not_observed:{metric}")
            continue
        best_observed = max(observed[metric])
        if threshold <= best_observed:
            blockers.append(f"target_not_above_best_observed:{metric}")
        if metric.casefold() not in hypothesis.casefold() or threshold_text not in hypothesis:
            blockers.append(f"hypothesis_target_not_aligned:{metric}")
    if metric_condition_count == 0:
        blockers.append("missing_metric_stop_condition")
    if guard_count == 0:
        blockers.append("missing_registered_guard")

    if not evidence.get("artifact_sha256") or not re.fullmatch(r"[a-fA-F0-9]{64}", str(evidence.get("artifact_sha256"))):
        blockers.append("invalid_evidence_digest")
    if not evidence.get("run_id"):
        blockers.append("missing_evidence_run_id")
    if not evidence.get("limitations"):
        warnings.append("limitations_not_carried_into_preflight_context")

    return {
        "status": "blocked" if blockers else "ready_for_operator_review",
        "ready_for_operator_review": not blockers,
        "blockers": sorted(set(blockers)),
        "warnings": sorted(set(warnings)),
        "observed_metric_maxima": {key: max(values) for key, values in sorted(observed.items()) if values},
        "execution_enabled": False,
        "human_review_required": True,
    }

"""Fail-closed planning, regression and attribution primitives for Loop V2.

This module does not execute experiments, modify policy, or promote candidates.
The controller can plan a bounded chain; execution remains behind the external
worker boundary and the immutable policy allow-list.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

MAX_CYCLES = 3
MAX_EXPERIMENTS_PER_CYCLE = 1
BASELINE = {
    "mean_cost": 0.7864583333333334,
    "initial_intent_macro_f1": 0.882,
    "clarify_recall": 0.6875,
    "pivot_accuracy": 0.53125,
}
FLOORS = {
    "mean_cost": ("lt", BASELINE["mean_cost"]),
    "initial_intent_macro_f1": ("ge", 0.880),
    "clarify_recall": ("ge", 0.680),
    "pivot_accuracy": ("gt", BASELINE["pivot_accuracy"]),
}


class LoopV2Blocked(RuntimeError):
    pass


HYPOTHESES = (
    {
        "id": "H_A",
        "mechanism": "representation_decoupling",
        "operation": "pivot_dedicated_encoder_lora_v1",
        "claim": "A dedicated Pivot-only LoRA encoder reduces interference from Turn-1 clarification hard negatives without changing the V4 dataset.",
        "falsifiable_prediction": "Paired LODO Pivot accuracy rises above 0.53125 while all capability floors and mean cost pass.",
        "falsifiability_score": 0.95,
        "required_data_change": False,
    },
    {
        "id": "H_B",
        "mechanism": "contrastive_data_signal",
        "operation": "pivot_contrastive_hard_negatives_v1",
        "claim": "Contrastive Pivot pairs with matched Turn-1 requests and distinct replacement goals improve replacement-goal boundaries.",
        "falsifiable_prediction": "On a newly registered, frozen development dataset, paired LODO Pivot accuracy rises above 0.53125 while all capability floors and mean cost pass.",
        "falsifiability_score": 0.90,
        "required_data_change": True,
    },
)

SKEPTIC_CRITIQUES = {
    "H_A": [
        "A larger or separate projection may overfit only 64 Pivot examples.",
        "The apparent gain may come at the expense of Turn-1 clarification recall or initial-intent macro-F1.",
        "A fold-specific gain may conceal instability across food, home and finance.",
    ],
    "H_B": [
        "Matched contrastive pairs may create synthetic shortcuts rather than robust replacement-goal representations.",
        "New examples change the training distribution and invalidate a direct claim of a paired same-data comparison.",
        "Authoring from observed evaluation errors risks adaptive overfitting; freeze and hash the dataset before training.",
    ],
}


def competing_hypothesis_gate(*, baseline_run: str, source_report_sha256: str) -> dict[str, Any]:
    if not baseline_run or len(source_report_sha256) != 64:
        raise LoopV2Blocked("baseline identity and report digest are required")
    ranked = sorted(HYPOTHESES, key=lambda item: (-item["falsifiability_score"], item["id"]))
    selected = ranked[0]
    return {
        "baseline_run": baseline_run,
        "source_report_sha256": source_report_sha256,
        "hypotheses": [dict(item, skeptic_critique=SKEPTIC_CRITIQUES[item["id"]]) for item in ranked],
        "selected_hypothesis": selected["id"],
        "selected_operation": selected["operation"],
        "experiment_budget": MAX_EXPERIMENTS_PER_CYCLE,
        "selection_rationale": "H_A is first because it is more falsifiable on the frozen V4 dataset and avoids a dataset-distribution change in Cycle 1.",
        "execution_authorized": False,
    }


def _passes(value: float, rule: tuple[str, float]) -> bool:
    op, threshold = rule
    if op == "lt":
        return value < threshold
    if op == "ge":
        return value >= threshold
    if op == "gt":
        return value > threshold
    raise ValueError(f"unknown comparison operator: {op}")


def capability_floor_guard(candidate: dict[str, Any]) -> dict[str, Any]:
    """Require aggregate AND each of the three paired LODO folds to pass."""
    folds = candidate.get("folds")
    aggregate = candidate.get("aggregate")
    if not isinstance(folds, list) or len(folds) != 3 or not isinstance(aggregate, dict):
        raise LoopV2Blocked("candidate must provide aggregate metrics and exactly three LODO folds")
    failures: list[str] = []
    for scope, metrics in [("aggregate", aggregate)] + [
        (f"fold:{fold.get('heldout_domain', i)}", fold.get("metrics", {}))
        for i, fold in enumerate(folds)
    ]:
        for metric, rule in FLOORS.items():
            value = metrics.get(metric)
            if not isinstance(value, (int, float)) or not _passes(float(value), rule):
                failures.append(f"{scope}:{metric}:failed:{value!r}")
    return {
        "status": "pass" if not failures else "reject",
        "promotable_recommendation": not failures,
        "failures": failures,
        "checked_scopes": ["aggregate"] + [f"fold:{f.get('heldout_domain', i)}" for i, f in enumerate(folds)],
        "authority": "evaluation_recommendation_only_no_promotion_authority",
    }


def _tree_delta(before: Any, after: Any) -> Any:
    if isinstance(before, dict) and isinstance(after, dict) and before.keys() == after.keys():
        return {key: _tree_delta(before[key], after[key]) for key in before}
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        return [_tree_delta(left, right) for left, right in zip(before, after)]
    if isinstance(before, (int, float)) and isinstance(after, (int, float)):
        return after - before
    raise LoopV2Blocked("attribution structures differ or contain non-numeric leaves")


def mechanistic_attribution(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Produce auditable metric and confusion/action breakdown deltas."""
    required = ("confusion_matrix", "action_breakdown", "calibration")
    for label, record in (("baseline", baseline), ("candidate", candidate)):
        if any(key not in record for key in required):
            raise LoopV2Blocked(f"{label} attribution artifact is incomplete")
    bcal, ccal = baseline["calibration"], candidate["calibration"]
    for key in ("nll", "brier"):
        if key not in bcal or key not in ccal:
            raise LoopV2Blocked(f"missing calibration metric: {key}")
    return {
        "confusion_matrix": {
            "baseline": baseline["confusion_matrix"],
            "candidate": candidate["confusion_matrix"],
            "delta": _tree_delta(baseline["confusion_matrix"], candidate["confusion_matrix"]),
        },
        "action_breakdown": {
            "baseline": baseline["action_breakdown"],
            "candidate": candidate["action_breakdown"],
            "delta": _tree_delta(baseline["action_breakdown"], candidate["action_breakdown"]),
        },
        "calibration": {
            "nll_delta": float(ccal["nll"]) - float(bcal["nll"]),
            "brier_delta": float(ccal["brier"]) - float(bcal["brier"]),
            "baseline": bcal,
            "candidate": ccal,
        },
        "interpretation_required": True,
    }


@dataclass(frozen=True)
class CycleEvidence:
    cycle_number: int
    source_registry_record: str
    output_registry_record: str | None
    source_record_verified: bool
    preflight_passed: bool
    double_regression: bool = False


def validate_cycle_chain(evidence: list[CycleEvidence]) -> dict[str, Any]:
    """Validate at most three cycles linked by verified input/output records."""
    if not evidence or len(evidence) > MAX_CYCLES:
        raise LoopV2Blocked("cycle chain must contain one to three cycles")
    expected = 1
    previous_output = None
    for index, item in enumerate(evidence):
        if item.cycle_number != expected:
            raise LoopV2Blocked("cycle numbering is discontinuous")
        if not item.source_record_verified:
            raise LoopV2Blocked(f"cycle {expected} source registry record is unverified")
        if not item.preflight_passed:
            raise LoopV2Blocked(f"cycle {expected} preflight failed; chain halted")
        if item.double_regression:
            raise LoopV2Blocked(f"cycle {expected} double regression; chain halted")
        if not item.source_registry_record:
            raise LoopV2Blocked(f"cycle {expected} has no source registry record")
        if previous_output is not None and item.source_registry_record != previous_output:
            raise LoopV2Blocked("cycle does not consume the preceding verified output record")
        if index < len(evidence) - 1 and not item.output_registry_record:
            raise LoopV2Blocked("intermediate cycle has no verified output registry record")
        previous_output = item.output_registry_record or item.source_registry_record
        expected += 1
    return {
        "status": "valid_bounded_chain",
        "cycles": len(evidence),
        "max_cycles": MAX_CYCLES,
        "terminal_output_record": previous_output,
        "execution_authorized": False,
    }

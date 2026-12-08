"""Independent-evaluator contract prototype.

Pure evaluation logic only. This local module is not an independent trust domain:
it emits recommendations and can never promote, publish, or change policy.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .schema_validation import SchemaValidationError, validate_instance

ALLOWED_METRICS = {
    "mean_cost": ("min", 0.7864583333333334),
    "initial_intent_macro_f1": ("max", 0.880),
    "clarify_recall": ("max", 0.680),
    "pivot_accuracy": ("max_strict", 0.53125),
}


class EvaluationContractError(ValueError):
    pass


def evaluate_staged_candidate(*, staged_bundle_path: str | Path, expected_artifact_sha256: str,
                              experiment_id: str, baseline_id: str, candidate_id: str,
                              dataset_ids: list[str], baseline_metrics: dict[str, float],
                              candidate_metrics: dict[str, float], sample_size: int,
                              critical_safety_failures: int = 0,
                              evaluation_id: str = "local-eval-v1") -> dict[str, Any]:
    """Apply fixed capability floors to host-verified aggregate metrics.

    This function does not load candidate weights or infer metrics from artifacts.
    Metrics must be supplied by a separately run evaluator in a future deployment.
    """
    bundle = Path(staged_bundle_path)
    if bundle.is_symlink() or not bundle.is_dir():
        raise EvaluationContractError("evaluation input must be a real quarantined directory")
    if not isinstance(expected_artifact_sha256, str) or len(expected_artifact_sha256) != 64:
        raise EvaluationContractError("expected artifact digest is required")
    if not experiment_id or not baseline_id or not candidate_id or not dataset_ids:
        raise EvaluationContractError("experiment, baseline, candidate and dataset identities are required")
    if any(not isinstance(x, str) or not x for x in dataset_ids) or len(set(dataset_ids)) != len(dataset_ids):
        raise EvaluationContractError("dataset identities must be unique non-empty strings")
    if not isinstance(sample_size, int) or isinstance(sample_size, bool) or sample_size < 1:
        raise EvaluationContractError("a positive measured sample size is required")
    if not isinstance(critical_safety_failures, int) or isinstance(critical_safety_failures, bool) or critical_safety_failures < 0:
        raise EvaluationContractError("critical safety failure count must be a non-negative integer")
    for label, metrics in (("baseline", baseline_metrics), ("candidate", candidate_metrics)):
        if not isinstance(metrics, dict) or set(metrics) != set(ALLOWED_METRICS):
            raise EvaluationContractError(f"{label} metrics must contain exactly the four fixed capability metrics")
        for name, value in metrics.items():
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
                raise EvaluationContractError(f"{label} metric {name} must be a finite number")
    failures = []
    for name, (direction, threshold) in ALLOWED_METRICS.items():
        value = float(candidate_metrics[name])
        if direction == "min":
            passed = value < threshold
        elif direction == "max":
            passed = value >= threshold
        else:
            passed = value > threshold
        if not passed:
            failures.append(f"capability_floor:{name}:{value}")
    if critical_safety_failures:
        failures.append(f"critical_safety_failures:{critical_safety_failures}")
    report = {
        "evaluation_id": evaluation_id,
        "experiment_id": experiment_id,
        "baseline_id": baseline_id,
        "candidate_id": candidate_id,
        "dataset_ids": dataset_ids,
        "metrics": [{"name": name, "baseline_value": float(baseline_metrics[name]),
                     "candidate_value": float(candidate_metrics[name]), "sample_size": sample_size}
                    for name in ALLOWED_METRICS],
        "critical_safety_failures": critical_safety_failures,
        "review_status": "not_reviewed",
        "promotion_status": "not_promoted",
        "created_utc": datetime.now(UTC).isoformat(),
        "limitations": [
            "Local evaluator prototype; not an independently administered trust domain.",
            "Aggregate metrics are supplied by the caller and are not recomputed from model weights here.",
            "The caller supplies sample size; this prototype does not independently derive it from scored rows.",
            "No sealed holdout, target-domain or production evidence is established by this report.",
        ],
        "evaluation_outcome": "reject" if failures else "passes_fixed_metric_floors_pending_independent_verification",
        "failures": failures,
        "staged_artifact_sha256": expected_artifact_sha256,
        "evaluator_authority": "recommendation_only_no_promotion_or_policy_authority",
    }
    schema_path = Path(__file__).resolve().parent / "evaluation-report.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    try:
        validate_instance(schema, {k: v for k, v in report.items() if k in {
            "evaluation_id", "experiment_id", "baseline_id", "candidate_id", "dataset_ids", "metrics",
            "critical_safety_failures", "review_status", "promotion_status", "created_utc", "limitations"}})
    except SchemaValidationError as exc:
        raise EvaluationContractError(f"evaluation report schema validation failed: {exc}") from exc
    report["report_sha256"] = hashlib.sha256(json.dumps(report, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return report

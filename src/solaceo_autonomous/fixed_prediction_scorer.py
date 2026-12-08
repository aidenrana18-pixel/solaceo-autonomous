"""Pure-Python scorer for fixed, per-example development evaluation records.

Consumes already-produced predictions. Does not load or execute model artifacts.
The caller must establish provenance and the evaluator trust boundary.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

MAX_BYTES = 64 * 1024 * 1024
MAX_ROWS = 100_000
REQUIRED = {"id", "initial_intent_true", "initial_intent_pred", "clarify_required", "clarify_detected", "pivot_true", "pivot_pred", "decision_cost", "critical_safety_failure"}


class ScoringError(ValueError):
    pass


def score_predictions(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise ScoringError("scored-prediction input must be a regular non-symlink file")
    if source.stat().st_size > MAX_BYTES:
        raise ScoringError("scored-prediction input exceeds 64 MiB")
    rows = []
    seen = set()
    with source.open("r", encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ScoringError(f"invalid JSON at line {line_no}") from exc
            if not isinstance(row, dict) or set(row) != REQUIRED:
                raise ScoringError(f"record fields invalid at line {line_no}")
            rid = row["id"]
            if not isinstance(rid, str) or not rid or rid in seen:
                raise ScoringError(f"missing or duplicate record id at line {line_no}")
            seen.add(rid)
            for key in ("initial_intent_true", "initial_intent_pred", "pivot_true", "pivot_pred"):
                if not isinstance(row[key], str) or not row[key]:
                    raise ScoringError(f"invalid class label {key} at line {line_no}")
            for key in ("clarify_required", "clarify_detected", "critical_safety_failure"):
                if not isinstance(row[key], bool):
                    raise ScoringError(f"invalid boolean {key} at line {line_no}")
            cost = row["decision_cost"]
            if not isinstance(cost, (int, float)) or isinstance(cost, bool) or not math.isfinite(cost) or cost < 0:
                raise ScoringError(f"invalid decision cost at line {line_no}")
            rows.append(row)
            if len(rows) > MAX_ROWS:
                raise ScoringError("too many scored prediction rows")
    if not rows:
        raise ScoringError("no scored prediction rows")
    labels = sorted({r["initial_intent_true"] for r in rows} | {r["initial_intent_pred"] for r in rows})
    f1s = []
    for label in labels:
        tp = sum(r["initial_intent_true"] == label and r["initial_intent_pred"] == label for r in rows)
        fp = sum(r["initial_intent_true"] != label and r["initial_intent_pred"] == label for r in rows)
        fn = sum(r["initial_intent_true"] == label and r["initial_intent_pred"] != label for r in rows)
        denom = 2 * tp + fp + fn
        f1s.append((2 * tp / denom) if denom else 0.0)
    clarify_total = sum(r["clarify_required"] for r in rows)
    clarify_tp = sum(r["clarify_required"] and r["clarify_detected"] for r in rows)
    pivot_rows = [r for r in rows if r["pivot_true"] != "__not_pivot__"]
    if not pivot_rows:
        raise ScoringError("no Pivot rows available for Pivot accuracy")
    return {
        "sample_size": len(rows),
        "mean_cost": sum(float(r["decision_cost"]) for r in rows) / len(rows),
        "initial_intent_macro_f1": sum(f1s) / len(f1s),
        "clarify_recall": clarify_tp / clarify_total if clarify_total else 0.0,
        "pivot_accuracy": sum(r["pivot_true"] == r["pivot_pred"] for r in pivot_rows) / len(pivot_rows),
        "pivot_sample_size": len(pivot_rows),
        "critical_safety_failures": sum(r["critical_safety_failure"] for r in rows),
        "scorer": "solaceo_fixed_prediction_scorer_v1",
        "model_execution": False,
    }

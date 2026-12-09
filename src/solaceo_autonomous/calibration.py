"""Calibration: does a model's confidence match how often it is right?

Ported from the Solaceo Neural Gemini research folder (``longitudinal_eval.compute_ece``)
and extended with the per-bin table behind the number, so a reviewer can see where a
model is over- or under-confident. Standard library only.

Expected Calibration Error (ECE) is the weighted average gap between mean confidence
and accuracy across confidence bins: 0.0 is perfectly calibrated, higher is worse.
"""
from __future__ import annotations

from typing import Any, Sequence


def _validate(confidences: Sequence[float], correct: Sequence[bool | float], bins: int) -> None:
    if len(confidences) != len(correct):
        raise ValueError("confidences and correct must be the same length.")
    if bins < 1:
        raise ValueError("bins must be at least 1.")
    for value in confidences:
        if not 0.0 <= float(value) <= 1.0:
            raise ValueError("Every confidence must be within [0, 1].")


def reliability_bins(confidences: Sequence[float], correct: Sequence[bool | float], *,
                     bins: int = 10) -> list[dict[str, Any]]:
    """Equal-width bins over [0, 1]; 1.0 falls in the last bin. Empty bins are left out."""
    _validate(confidences, correct, bins)
    table: list[dict[str, Any]] = []
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, c in enumerate(confidences)
               if lo <= c < hi or (b == bins - 1 and c == 1.0)]
        if not idx:
            continue
        conf = sum(float(confidences[i]) for i in idx) / len(idx)
        acc = sum(float(correct[i]) for i in idx) / len(idx)
        table.append({"lower": lo, "upper": hi, "count": len(idx),
                      "mean_confidence": conf, "accuracy": acc, "gap": acc - conf})
    return table


def expected_calibration_error(confidences: Sequence[float], correct: Sequence[bool | float], *,
                               bins: int = 10) -> float:
    """ECE in [0, 1]. Returns 0.0 for no predictions."""
    if not confidences:
        _validate(confidences, correct, bins)
        return 0.0
    n = len(confidences)
    return sum(row["count"] / n * abs(row["gap"])
               for row in reliability_bins(confidences, correct, bins=bins))


def calibration_report(confidences: Sequence[float], correct: Sequence[bool | float], *,
                       bins: int = 10) -> dict[str, Any]:
    """ECE plus the table behind it and the worst over-confident bin."""
    table = reliability_bins(confidences, correct, bins=bins)
    overconfident = [row for row in table if row["gap"] < 0]
    return {
        "ece": expected_calibration_error(confidences, correct, bins=bins),
        "sample_size": len(confidences),
        "bins": table,
        "worst_overconfident_bin": min(overconfident, key=lambda r: r["gap"]) if overconfident else None,
    }

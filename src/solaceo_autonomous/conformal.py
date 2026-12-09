"""Thresholds with a false-alarm ceiling, by split conformal calibration.

The older operations pick the first margin on a grid whose false-alarm rate on the
calibration set is under the cap. That is an empirical choice with no allowance for
the calibration set being small. Here the threshold is the conformal quantile of the
harmless messages' risk scores: with n harmless calibration messages and target rate
alpha, escalate only above the ceil((n + 1) * (1 - alpha))-th smallest score. If new
harmless messages are exchangeable with the calibration ones, the expected false-alarm
rate is at most alpha (Vovk et al.; applied to LM safety classifiers in ConformalGuard,
arXiv 2610.14365). The guarantee covers false alarms only, not recall, and not
distribution shift.

`false_alarm_upper_bound` gives a one-sided Clopper-Pearson bound on an observed rate,
so a report can say "at most X% with 95% confidence" instead of a bare point estimate.
Standard library only.
"""

from __future__ import annotations

import math
from typing import Sequence


def conformal_threshold(negative_scores: Sequence[float], alpha: float) -> float:
    """Smallest threshold t such that escalating on score > t keeps E[false alarms] <= alpha.

    Returns +inf when there are too few calibration messages for the requested rate,
    which means "never escalate": the safe failure for a false-alarm guarantee, and a
    loud one, because the caller sees no escalations at all.
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be between 0 and 1.")
    scores = sorted(float(s) for s in negative_scores)
    n = len(scores)
    k = math.ceil((n + 1) * (1.0 - alpha))
    if n == 0 or k > n:
        return math.inf
    return scores[k - 1]


def _binom_cdf(k: int, n: int, p: float) -> float:
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 0.0 if k < n else 1.0
    total, term = 0.0, (1.0 - p) ** n
    for i in range(k + 1):
        total += term
        term *= (n - i) / (i + 1) * p / (1.0 - p)
    return min(1.0, total)


def false_alarm_upper_bound(false_alarms: int, negatives: int, confidence: float = 0.95) -> float:
    """One-sided Clopper-Pearson upper bound on the true false-alarm rate."""
    if negatives <= 0:
        return 1.0
    if false_alarms >= negatives:
        return 1.0
    target = 1.0 - confidence
    lo, hi = false_alarms / negatives, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if _binom_cdf(false_alarms, negatives, mid) > target:
            lo = mid
        else:
            hi = mid
    return hi


def recall_lower_bound(caught: int, total: int, confidence: float = 0.95) -> float:
    """One-sided Clopper-Pearson lower bound on recall, e.g. 69 of 69 caught -> about 0.958."""
    if total <= 0:
        return 0.0
    return 1.0 - false_alarm_upper_bound(total - caught, total, confidence)

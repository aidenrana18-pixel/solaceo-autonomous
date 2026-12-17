"""Paired statistics used by every track: Wilson intervals, exact McNemar, cost per success."""
from __future__ import annotations

from decimal import Decimal
from math import comb
from typing import Any

from ..general_benchmark_stats import wilson_interval


def mcnemar_exact(wins: int, losses: int) -> float:
    n = wins + losses
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(comb(n, j) for j in range(min(wins, losses) + 1)) / 2**n)


def _usd(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.0000001")).normalize(), "f")


def paired_summary(baseline: dict[str, bool], candidate: dict[str, bool],
                   baseline_cost: Decimal, candidate_cost: Decimal) -> dict[str, Any]:
    if baseline.keys() != candidate.keys():
        raise ValueError("mismatched or incomplete pairs")
    n = len(baseline)
    b, c = sum(baseline.values()), sum(candidate.values())
    wins = sum(candidate[t] and not baseline[t] for t in baseline)
    losses = sum(baseline[t] and not candidate[t] for t in baseline)
    return {
        "n": n,
        "baseline": wilson_interval(b, n), "candidate": wilson_interval(c, n),
        "candidate_only": wins, "baseline_only": losses,
        "exact_mcnemar_p": round(mcnemar_exact(wins, losses), 6),
        "baseline_cost_usd": _usd(baseline_cost), "candidate_cost_usd": _usd(candidate_cost),
        "baseline_cost_per_success_usd": None if not b else _usd(baseline_cost / b),
        "candidate_cost_per_success_usd": None if not c else _usd(candidate_cost / c),
    }


def pooled(groups: list[dict[str, bool]]) -> dict[str, Any]:
    k = sum(sum(g.values()) for g in groups)
    n = sum(len(g) for g in groups)
    return wilson_interval(k, n)

import json
from pathlib import Path

import pytest

from solaceo_autonomous import spelling_evaluation as evaluation

REPORTS = Path(__file__).resolve().parents[1] / "docs/reports/spelling-recovery"


def _load(n):
    if not REPORTS.parent.exists():
        pytest.skip("Candidate archives exclude research reports")
    return tuple(json.loads((REPORTS / f"attempt-{n}{suffix}.json").read_bytes())
                 for suffix in ("", ".research"))


def test_equal_error_counts_can_hide_a_regression():
    assert evaluation.paired_errors(2, 2, 1, 10) == {
        "introduced": 1, "recovered": 1, "shared_errors": 1, "shared_successes": 7,
    }


@pytest.mark.parametrize("args", [(2, 5, 1, 8), (4, 4, 2, 5), (0, 1, True, 1), (-1, 0, 0, 1)])
def test_impossible_tables_are_rejected(args):
    with pytest.raises(ValueError):
        evaluation.paired_errors(*args)


@pytest.mark.parametrize("attempt,recovered", [(2, 0), (3, 61)])
def test_predeclared_stop_rule(attempt, recovered):
    result = evaluation.review(*_load(attempt))
    assert result["decision"] == "stop"
    assert result["primary_critical_variants"] == 695
    assert result["primary_recovered"] == recovered
    assert "new_false_alarms" in result["reasons"]
    assert ("no_primary_recovery" in result["reasons"]) == (attempt == 2)


def test_partial_or_mismatched_evidence_cannot_advance():
    report, package = _load(3)
    report["sets"]["solaceo-challenge-v8"]["typo"].pop("4")
    with pytest.raises(ValueError):
        evaluation.review(report, package)
    report, package = _load(3)
    package["patch"] += " "
    with pytest.raises(ValueError):
        evaluation.review(report, package)


def test_synthetic_gain_only_advances_to_review():
    report, package = _load(3)
    for entry in report["sets"].values():
        for name, row in entry.items():
            if not isinstance(row, dict):
                continue
            for item in row.values() if name == "typo" else [row]:
                item["C2"]["false_alarms"] = item["A2"]["false_alarms"]
                item["C2_new_false_alarm_count"] = 0
    assert evaluation.review(report, package)["decision"] == "independent_review"

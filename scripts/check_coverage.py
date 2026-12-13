"""Fail if test coverage drops below the scorecard's floors (docs/SCORECARD.md, category 6).

    python -m pytest -q --cov=solaceo_autonomous --cov-report=json:coverage.json
    python scripts/check_coverage.py coverage.json

The safety-path modules decide whether a message is escalated, so each must stay at or above
SAFETY_FLOOR on its own; an overall average cannot hide a gap there. Raise OVERALL_FLOOR as
coverage improves; never lower either floor to make a run pass.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

OVERALL_FLOOR = 85.0
SAFETY_FLOOR = 90.0
SAFETY_MODULES = (
    "backstop_v11", "calibration", "conformal", "cues", "ensemble", "judge",
    "multitask_student", "pathway_router", "safety_net", "trajectory",
)


def lowest_modules(report: dict, limit: int = 5) -> list[tuple[str, float]]:
    items = [(Path(name).stem, data["summary"]["percent_covered"]) for name, data in report["files"].items()]
    items.sort(key=lambda item: (item[1], item[0]))
    return items[:limit]


def check(report: dict) -> list[str]:
    files = {Path(name).stem: data["summary"]["percent_covered"] for name, data in report["files"].items()}
    problems = []
    total = report["totals"]["percent_covered"]
    if total < OVERALL_FLOOR:
        problems.append(f"overall coverage {total:.1f}% is below {OVERALL_FLOOR}%")
    for module in SAFETY_MODULES:
        if module not in files:
            problems.append(f"safety module {module} has no coverage data")
        elif files[module] < SAFETY_FLOOR:
            problems.append(f"safety module {module} is at {files[module]:.1f}%, below {SAFETY_FLOOR}%")
    return problems


def main(argv: list[str]) -> int:
    report = json.loads(Path(argv[1] if len(argv) > 1 else "coverage.json").read_text(encoding="utf-8"))
    problems = check(report)
    for p in problems:
        print(f"coverage: {p}")
    if problems:
        low = ", ".join(f"{name}={pct:.1f}%" for name, pct in lowest_modules(report))
        if low:
            print(f"lowest modules: {low}")
    else:
        print(f"coverage: {report['totals']['percent_covered']:.1f}% overall; safety modules all at or above {SAFETY_FLOOR}%")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

"""Bring docs/reports/confidence/evidence.jsonl up to date with signals added later. No model calls.

    PYTHONPATH=src python scripts/refresh_confidence_evidence.py --campaign DIR --answers FILE

* ``text_check`` on the CLUTRR rows: the current ``story_checker``, given only the story, the two people and the
  saved answer. DIR is the frozen campaign-2c folder (inputs/ only is read), FILE the saved answers per task and arm.
* ``refused`` on the general-suite rows: tool calls the environment turned down while the agent worked, from
  benchmarks/results. The agent saw every one of these refusals before it gave its answer.

Outcomes ("correct") are never changed, and are used here only to tell saved episodes of one task apart.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from solaceo_autonomous import story_checker
from solaceo_autonomous.confidence import no_answer

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs" / "reports" / "confidence" / "evidence.jsonl"
ARMS = {"direct": "reset", "solver": "consolidated[incumbent]"}


def episodes() -> dict[tuple, list[int]]:
    """(task, dimension, stated confidence, success) -> how many calls were refused, one entry per episode."""
    seen, out = set(), defaultdict(list)
    for path in sorted((ROOT / "benchmarks" / "results").glob("*.json")):
        saved = json.loads(path.read_text(encoding="utf-8"))
        reports = saved.get("reports") if isinstance(saved, dict) else None
        for report in (reports.values() if isinstance(reports, dict) else reports or []):
            if not isinstance(report, dict) or "claude" not in str(report.get("agent_id")):
                continue
            for e in report.get("episodes", []):
                key = (report["agent_id"], report.get("created_utc"), e["task_id"])
                if key in seen:  # the same run is saved in more than one file
                    continue
                seen.add(key)
                out[e["task_id"], e["dimension"], e["confidence"], e["success"]].append(
                    e["invalid_calls"] + e["constraint_violations"])
    return {k: sorted(v) for k, v in out.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, required=True)
    parser.add_argument("--answers", type=Path, required=True)
    args = parser.parse_args()
    groups = json.loads((args.campaign / "inputs/clutrr/tasks.json").read_text(encoding="utf-8"))["groups"]
    tasks = {name: row for group in groups.values() for name, row in group.items()}
    answers = json.loads(args.answers.read_text(encoding="utf-8"))
    runs = episodes()
    rows = [json.loads(line) for line in EVIDENCE.read_text(encoding="utf-8").splitlines()]
    for row in rows:
        e = row["evidence"]
        if row["source"] == "clutrr" and not no_answer(e):
            task = tasks[row["task"]]
            verdict = story_checker.check(task["story"], task["people"],
                                          answers[row["task"]][ARMS[e["group"]]]["answer"])["check"]
            e.pop("text_check", None)
            if verdict != "not_checked":
                e["text_check"] = verdict
        elif row["source"] == "general_suite":
            refused = runs[row["task"], e["group"], e.get("stated"), row["correct"]].pop()
            e.pop("refused", None)
            if refused:
                e["refused"] = refused
    EVIDENCE.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")


if __name__ == "__main__":
    main()

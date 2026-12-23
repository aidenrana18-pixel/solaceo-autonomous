"""Score the independent story checker on saved campaign 2c answers. No model calls.

    PYTHONPATH=src python scripts/eval_story_checker.py --campaign DIR --answers FILE --bad-labels FILE

DIR is the frozen campaign-2c folder (inputs/ and grader/), FILE the saved answers per task and arm.
The checker sees the story, the two people and the answer. Labels are used here only, for counting.
The patterns were written on groups dev and A and on campaign 2 stories that are not in 2c.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from solaceo_autonomous import story_checker

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "reports" / "story-checker" / "results.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, required=True)
    parser.add_argument("--answers", type=Path, required=True)
    parser.add_argument("--bad-labels", type=Path, required=True)
    args = parser.parse_args()
    groups = json.loads((args.campaign / "inputs/clutrr/tasks.json").read_text())["groups"]
    labels = json.loads((args.campaign / "grader/clutrr/labels.json").read_text())
    answers = json.loads(args.answers.read_text())
    bad = set(json.loads(args.bad_labels.read_text()))
    report: dict = {"checker_sha256": hashlib.sha256(Path(story_checker.__file__).read_bytes()).hexdigest(),
                    "groups": {}, "wrong_or_rejected": {}, "label_disagrees_with_story": {}}
    for name, split in (("practice", ("dev", "A")), ("test", ("B",))):
        for arm in ("consolidated[incumbent]", "reset"):
            counts: dict[str, Counter] = {"right": Counter(), "wrong": Counter(), "no_answer": Counter()}
            for group in split:
                for task, row in sorted(groups[group].items()):
                    if task in bad:
                        continue
                    target, answer = labels[task]["target"], answers[task][arm].get("answer")
                    if not answer:
                        found = story_checker.check(row["story"], row["people"], target)
                        counts["no_answer"]["story_alone_gives_label" if found["check"] == "passed" else "other"] += 1
                        continue
                    result = story_checker.check(row["story"], row["people"], answer)
                    outcome = "right" if answer == target else "wrong"
                    counts[outcome][result["check"]] += 1
                    if outcome == "wrong" or result["check"] == "failed":
                        report["wrong_or_rejected"].setdefault(arm, {})[task] = {
                            "answer": answer, "label": target, "check": result["check"],
                            "reason": result["reason"], "story_gives": result["answers"]}
            report["groups"][f"{name}:{arm}"] = {k: dict(sorted(v.items())) for k, v in counts.items()}
    for group in groups.values():
        for task, row in sorted(group.items()):
            result = story_checker.check(row["story"], row["people"], labels[task]["target"])
            if result["check"] == "failed":
                report["label_disagrees_with_story"][task] = {
                    "label": labels[task]["target"], "story_gives": result["answers"], "already_listed": task in bad}
    OUT.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    print(json.dumps({"groups": report["groups"], "labels": report["label_disagrees_with_story"]}, indent=1))


if __name__ == "__main__":
    main()

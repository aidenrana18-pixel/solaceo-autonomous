"""Score the independent logic checker on saved results. No model calls.

    PYTHONPATH=src python scripts/eval_logic_checker.py --campaign DIR --evidence FILE --bbh DIR [--practice-only]

DIR is the frozen campaign-1 folder, FILE is docs/reports/confidence/evidence.jsonl from the
confidence work (which answers were right), and the last DIR holds the BIG-Bench Hard files.
ProofWriter: dev and A are practice, B is the test. BBH: items sampled by the earlier trials
(seeds 0 and 1) and the first three of each file are practice, the rest are the test.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from solaceo_autonomous import bbh_adapter, logic_checker

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "reports" / "logic-checker" / "results.json"
SOLVERS = {"web_of_lies": logic_checker.check_liars, "logical_deduction_three_objects": logic_checker.check_ordering,
           "logical_deduction_five_objects": logic_checker.check_ordering}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--bbh", type=Path, required=True)
    parser.add_argument("--practice-only", action="store_true")
    args = parser.parse_args()
    tasks = json.loads((args.campaign / "inputs/proofwriter/tasks.json").read_text())
    labels = json.loads((args.campaign / "grader/proofwriter/labels.json").read_text())
    verdicts, counts = {}, defaultdict(Counter)
    for group, rows in tasks.items():
        split = "test" if group == "B" else "practice"
        if split == "test" and args.practice_only:
            continue
        for row in rows:
            found = logic_checker.check_theory(row["theory"], row["question"], labels[row["id"]]["label"])
            verdicts[row["id"]] = found
            counts[f"{split}:proofwriter:checker_alone_vs_label"][found["check"]] += 1
    for line in args.evidence.read_text().splitlines():
        row = json.loads(line)
        if row["source"] != "proofwriter" or row["task"] not in verdicts or row["evidence"].get("error"):
            continue
        # The saved evidence says right or wrong, not which wrong label was given. A reading that gives the
        # published label rejects every wrong answer; one that gives another label may or may not.
        alone = verdicts[row["task"]]["check"]
        verdict = {"passed": "confirmed" if row["correct"] else "rejected",
                   "failed": "rejected" if row["correct"] else "cannot_tell"}.get(alone, "not_checked")
        counts[f"{row['split']}:proofwriter:{row['evidence']['group']}"][
            f"{'right' if row['correct'] else 'wrong'}:{verdict}"] += 1
    for task, check in SOLVERS.items():
        practice = {0, 1, 2} | {i["index"] for seed in (0, 1) for i in bbh_adapter.load_items(args.bbh, task, 40, seed)}
        for index, item in enumerate(json.loads((args.bbh / f"{task}.json").read_text())["examples"]):
            split = "practice" if index in practice else "test"
            if split == "test" and args.practice_only:
                continue
            found = check(item["input"], item["target"])
            counts[f"{split}:{task}:checker_alone_vs_label"][found["check"]] += 1
            verdicts[f"{task}/{index}"] = found
    report = {"checker_sha256": hashlib.sha256(Path(logic_checker.__file__).read_bytes()).hexdigest(),
              "counts": {k: dict(sorted(v.items())) for k, v in sorted(counts.items())},
              "not_passed": {k: v for k, v in sorted(verdicts.items()) if v["check"] != "passed"}}
    print(json.dumps(report, indent=1))
    if not args.practice_only:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()

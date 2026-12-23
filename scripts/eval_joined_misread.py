"""Does rereading the rules catch a misread permission? ProofWriter theories, one deliberate mistake each. No model.

    PYTHONPATH=src python scripts/eval_joined_misread.py --data DIR --n 500

Each logic form gets one random slip (a fact or rule lost, or a "not" added or dropped) that changes the answer. The rows
follow the ones used by joined_tasks.py. A correct logic form of the same theory shows how often the check cries wolf.
"""
import argparse
import copy
import json
import random
from collections import Counter
from itertools import islice
from pathlib import Path

from solaceo_autonomous import horn_logic, logic_checker
from solaceo_autonomous.campaign.proofwriter import gold_formalization


def slip(gold: dict, rng: random.Random) -> dict:
    bad = copy.deepcopy(gold)
    rows = [("facts", i) for i in range(len(bad["facts"]))] + [("rules", i) for i in range(len(bad["rules"]))]
    key, i = rng.choice(rows)

    def turn(atom: str) -> str:
        return atom[1:] if atom.startswith("-") else "-" + atom

    if rng.random() < 0.5:
        del bad[key][i]
    elif key == "facts":
        bad[key][i] = turn(bad[key][i])
    else:
        bad[key][i]["then"] = turn(bad[key][i]["then"])
    return bad


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, required=True)
    p.add_argument("--n", type=int, default=500)
    a = p.parse_args()
    rng, count = random.Random(20261222), Counter()
    with next(a.data.glob("*/OWA/depth-5/meta-train.jsonl")).open() as lines:
        for line in islice(lines, 1500, None):
            if count["theories"] >= a.n:
                break
            theory = json.loads(line)
            q = theory["questions"][rng.choice(sorted(theory["questions"]))]
            gold, label = gold_formalization(theory, q), str(q["answer"]).lower()
            for _ in range(40):
                try:
                    got = horn_logic.classify(bad := slip(gold, rng))
                except ValueError:
                    continue
                if got != label:
                    break
            else:
                continue
            count["theories"] += 1
            text = theory["theory"], q["question"]
            caught = logic_checker.check_theory(*text, horn_logic.classify(bad))["check"] == "failed"
            count["misread_caught"] += caught
            count["wrongly_allowed_without_check"] += got == "true"
            count["wrongly_allowed_with_check"] += got == "true" and not caught
            count["false_alarm_on_correct_reading"] += logic_checker.check_theory(*text, label)["check"] == "failed"
    print(json.dumps(count, indent=1))


if __name__ == "__main__":
    main()

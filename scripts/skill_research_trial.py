"""Run the Phase 5 follow-up with two skill hypotheses in a common paired design."""
import argparse
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

from skill_transfer_trial import SKILLS, collect, freeze, score

PROCEDURES = {
    "prerequisite-budget": "Expand prerequisites transitively for each chosen set. First write the "
    "IDs and all their prerequisites as a union. Compare promising combinations starting with "
    "the highest-value feasible items. For each combination, recalculate cost and value on the "
    "union and try replacing costly items that share few prerequisites. Explicitly recompute "
    "the budget and total value of your best two feasible sets before returning.",
    "service-window": "Work from the least-covered window. Branch on each service covering it, remove "
    "all the windows that service covers, and repeat. Keep the cheapest complete solution. "
    "Prune branches already costing more than your best complete set. Recompute the combined "
    "coverage and cost for the winner and check the tie breakers.",
}


def grade(tasks, data):
    runs = {}
    expected = {"control", "concise", "procedure"}
    for pair in data["pairs"]:
        if pair["answers"].keys() != expected:
            raise ValueError("Expected the three predeclared arms")
    for baseline, candidate in (("control", "concise"), ("control", "procedure"), ("concise", "procedure")):
        pairs = [{"id": pair["id"], "answers": {
            "control": pair["answers"][baseline], "retrieval": pair["answers"][candidate],
        }} for pair in data["pairs"]]
        runs[f"{candidate}_vs_{baseline}"] = score(tasks, {**data, "pairs": pairs})
    return {"comparisons": runs, "model_spend_usd": data["spend_usd"],
            "provider_errors": dict(Counter(
                answer["error"] for pair in data["pairs"]
                for answer in pair["answers"].values() if "error" in answer
            ))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "collect"])
    parser.add_argument("path", type=Path)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--env", type=Path)
    parser.add_argument("--rerun", action="store_true")
    args = parser.parse_args()
    if args.action == "freeze":
        if args.seed is None:
            parser.error("freeze requires --seed")
        result = freeze(args.seed, per_family=4 if args.rerun else 6, choices=11 if args.rerun else 13, arms=("control", "concise", "procedure"))
    else:
        if args.env is None:
            parser.error("collect requires --env")
        key = next(line.split("=", 1)[1].strip().strip("'\042")
                   for line in args.env.read_text().splitlines() if line.startswith("ANTHROPIC_API_KEY="))
        result = collect(json.loads(args.path.read_text()), key,
                         skill_arms={"concise": SKILLS, "procedure": PROCEDURES},
                         max_tokens=4600 if args.rerun else 2200,
                         worker_budget=Decimal(".04") if args.rerun else Decimal(".025"))
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

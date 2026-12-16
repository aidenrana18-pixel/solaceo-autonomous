"""Freeze fresh synthetic tasks, collect paired answers, and score without a model."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from itertools import combinations
import json
from math import comb
from pathlib import Path
from random import Random
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from solaceo_autonomous.grounded_memory import retrieve_skills, synthesize_skill
from solaceo_autonomous.planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider

SKILLS = {
    "prerequisite-budget": "Count shared prerequisites once. Check the closure of every "
    "candidate subset before totaling costs and benefits. Compare feasible combinations "
    "instead of taking the highest-value option first.",
    "service-window": "List eligible coverage by window. Compare candidate sets that "
    "cover all windows. Check overlap, capacity, and total cost, then verify the cheapest set.",
}
ARMS = ("control", "retrieval")
SCHEMA = {"type": "object", "properties": {"selected": {"type": "array", "items": {"type": "string"}}},
          "required": ["selected"], "additionalProperties": False}


def optimum(task):
    rows = task["rows"]
    options = []
    for length in range(len(rows) + 1):
        for group in combinations(rows, length):
            ids = tuple(row["id"] for row in group)
            cost = sum(row["cost"] for row in group)
            if task["family"] == "prerequisite-budget":
                if cost <= task["budget"] and all(set(row["requires"]) <= set(ids) for row in group):
                    options.append((-sum(row["value"] for row in group), cost, ids))
            elif set().union(*(set(row["windows"]) for row in group)) == set(task["windows"]):
                options.append((cost, length, ids))
    return list(min(options)[-1])


def freeze(seed, *, per_family=8, choices=9, arms=ARMS):
    rng = Random(seed)
    tasks = []
    for family in SKILLS:
        for index in range(per_family):
            names = sorted(rng.sample(["".join(p) for p in product_ids()], choices))
            rows = [{"id": name, "cost": rng.randint(2, 9)} for name in names]
            task = {"id": f"{family}-{index + 1}", "family": family, "rows": rows}
            if family == "prerequisite-budget":
                task["budget"] = rng.randint(15, 24) + (choices - 9) * 2
                for i, row in enumerate(rows):
                    row["value"] = rng.randint(0, 18)
                    row["requires"] = sorted(rng.sample(names[:i], rng.randint(0, min(i, 2))))
            else:
                task["windows"] = list(range(7))
                for i, row in enumerate(rows):
                    row["windows"] = sorted({i % 7, *rng.sample(task["windows"], rng.randint(1, 3))})
            order = list(arms)
            rng.shuffle(order)
            task["order"] = order
            tasks.append(task)
    return tasks


def product_ids():
    return ((first, second) for first in "ABCDEFGH" for second in "JKLMNPQR")


def prompt(task):
    if task["family"] == "prerequisite-budget":
        goal = ("Select a subset maximizing total value subject to the budget. Every required "
                "item must be selected and paid for, recursively. Count each item once. "
                "Break ties by lower cost, then the lexicographically first sorted ID list.")
    else:
        goal = ("Cover every window by selecting services. Minimize total cost. Break ties by "
                "fewer services, then the lexicographically first sorted ID list. A service "
                "covers only its listed windows and costs the stated amount once.")
    data = {k: v for k, v in task.items() if k not in {"order", "id", "family"}}
    return f"{goal}\nReturn only the selected IDs.\n{json.dumps(data)}"


def collect(tasks, key, *, skill_arms=None, max_tokens=2200, worker_budget=Decimal(".025")):
    if skill_arms is None:
        skill_arms = {"retrieval": SKILLS}
    with TemporaryDirectory(prefix="skill-transfer-") as directory:
        path = Path(directory) / "skills.jsonl"
        claims = {}
        for arm, skills in skill_arms.items():
            arm_store = path.with_name(arm + ".jsonl")
            for family, content in skills.items():
                synthesize_skill(skill_name=family, checklist=content,
                                 provenance="frozen-study-design", memory_path=arm_store)
            claims[arm] = {
                family: retrieve_skills(family.replace("-", " "), limit=1,
                                        memory_path=arm_store)["entries"][0]["claim"]
                for family in skills
            }
    groups = [tasks[i::4] for i in range(4)]

    def worker(group):
        provider = ClaudeCodingProvider(key, CHEAPEST_CLAUDE_MODEL, run_budget_usd=worker_budget)
        results = []
        for task in group:
            pair = {}
            for arm in task["order"]:
                question = prompt(task)
                if arm in claims:
                    question += "\nRelevant stored skill: " + claims[arm][task["family"]]
                try:
                    pair[arm] = json.loads(provider.complete_json_text(question, SCHEMA, max_tokens=max_tokens))
                except (OSError, ValueError, RuntimeError) as exc:
                    message = str(exc)
                    reason = (
                        "output_limit" if "output limit" in message else
                        "budget_limit" if "budget" in message.lower() else
                        "rate_limit" if "HTTP 429" in message else
                        "request_error" if "request failed" in message else type(exc).__name__
                    )
                    pair[arm] = {"error": reason}
            results.append({"id": task["id"], "answers": pair})
        return results, provider.budget_report()

    with ThreadPoolExecutor(max_workers=4) as pool:
        batches = list(pool.map(worker, groups))
    return {"model": CHEAPEST_CLAUDE_MODEL, "pairs": [item for pairs, _ in batches for item in pairs],
            "spend_usd": sum(budget["spent_usd"] for _, budget in batches)}


def score(tasks, responses):
    by_id = {pair["id"]: pair["answers"] for pair in responses["pairs"]}
    if len(by_id) != len(responses["pairs"]) or set(by_id) != {t["id"] for t in tasks}:
        raise ValueError("Pair manifest mismatch")
    families = {name: Counter() for name in SKILLS}
    for task in tasks:
        pair = by_id[task["id"]]
        if set(pair) != set(ARMS):
            raise ValueError("Incomplete trial arm")
        results = []
        for arm in ARMS:
            selected = pair[arm].get("selected")
            if not isinstance(selected, list) or any(not isinstance(item, str) for item in selected):
                results.append(None)
            else:
                results.append(sorted(selected) == optimum(task))
        control, retrieval = results
        families[task["family"]][
            "incomplete" if None in results else
            "both" if control and retrieval else "control_only" if control else
            "retrieval_only" if retrieval else "neither"
        ] += 1
    totals = sum(families.values(), Counter())
    gains = totals["retrieval_only"]
    losses = totals["control_only"]
    discordant = gains + losses
    p = min(1.0, 2 * sum(comb(discordant, i) for i in range(min(gains, losses) + 1)) / 2**discordant)
    return {"tasks": len(tasks), "families": families, "totals": totals, "exact_mcnemar_p": p,
            "control_correct": totals["both"] + losses, "retrieval_correct": totals["both"] + gains,
            "model": responses["model"], "spend_usd": responses["spend_usd"],
            "decision": "inconclusive" if totals["incomplete"] else
                        "replicate" if gains and not losses else "no_clear_gain"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "collect", "score"])
    parser.add_argument("path", type=Path)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--env", type=Path)
    args = parser.parse_args()
    if args.action == "freeze":
        if args.seed is None:
            parser.error("freeze requires --seed")
        result = freeze(args.seed)
    else:
        tasks = json.loads(args.path.read_text())
        if args.action == "collect":
            if args.env is None:
                parser.error("collect requires the local credential file")
            key = next(line.split("=", 1)[1].strip().strip("'\042")
                       for line in args.env.read_text().splitlines() if line.startswith("ANTHROPIC_API_KEY="))
            result = collect(tasks, key)
        else:
            result = score(tasks, json.loads(args.answers.read_text()))
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

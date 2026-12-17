"""Phases 4-5: does a stored skill transfer better as advice or as a tool?

Three arms answer the same fresh, harder tasks, written in prose (no JSON to copy):
  control  - no skill;
  advice   - the stored text checklist (Codex's earlier skill, retrieved from memory);
  tool     - the model only formalizes the task; a stored exact solver picks the answer.

Grading needs no model: `optimum` from scripts/skill_transfer_trial.py is the reference.

    python scripts/skill_tool_trial.py freeze tasks.json --seed N [--per-family 20 --choices 14]
    python scripts/skill_tool_trial.py collect tasks.json --env assistant/.env > answers.json
    python scripts/skill_tool_trial.py score tasks.json --answers answers.json
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
from math import comb
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skill_transfer_trial import SKILLS, freeze as freeze_json, optimum  # noqa: E402

from solaceo_autonomous.planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider  # noqa: E402

ARMS = ("control", "advice", "tool")
ANSWER = {"type": "object", "properties": {"selected": {"type": "array", "items": {"type": "string"}}},
          "required": ["selected"], "additionalProperties": False}
ID = {"type": "string", "maxLength": 8}
FORMAL = {
    "prerequisite-budget": {
        "type": "object", "additionalProperties": False, "required": ["budget", "items"],
        "properties": {"budget": {"type": "integer"}, "items": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["id", "cost", "value", "requires"],
            "properties": {"id": ID, "cost": {"type": "integer"}, "value": {"type": "integer"},
                           "requires": {"type": "array", "items": ID}}}}}},
    "service-window": {
        "type": "object", "additionalProperties": False, "required": ["windows", "services"],
        "properties": {"windows": {"type": "array", "items": {"type": "integer"}}, "services": {
            "type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["id", "cost", "windows"],
                "properties": {"id": ID, "cost": {"type": "integer"},
                               "windows": {"type": "array", "items": {"type": "integer"}}}}}}},
}


def _join(words):
    words = list(words)
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def prose(task):
    """The task as English sentences, in a shuffled-but-fixed order (rows are already sorted)."""
    rows = task["rows"]
    if task["family"] == "prerequisite-budget":
        lines = [f"You have a budget of {task['budget']}."]
        for row in rows:
            need = f" It can only be chosen if {_join(row['requires'])} {'is' if len(row['requires']) == 1 else 'are'} also chosen." if row["requires"] else ""
            lines.append(f"Item {row['id']} costs {row['cost']} and is worth {row['value']}.{need}")
        goal = ("Choose items to maximize total worth without exceeding the budget. Each chosen item "
                "is paid once. Break ties by lower total cost, then by the alphabetically first "
                "sorted list of IDs.")
    else:
        lines = [f"Every one of the time windows {_join(map(str, task['windows']))} must be covered."]
        for row in rows:
            lines.append(f"Service {row['id']} costs {row['cost']} and covers window"
                         f"{'s' if len(row['windows']) > 1 else ''} {_join(map(str, row['windows']))}.")
        goal = ("Choose services so every window is covered, at minimum total cost. Each chosen service "
                "is paid once. Break ties by fewer services, then by the alphabetically first sorted "
                "list of IDs.")
    return goal + "\n" + "\n".join(lines)


def freeze(seed, per_family, choices):
    tasks = freeze_json(seed, per_family=per_family, choices=choices, arms=ARMS)
    for task in tasks:
        task["prose"] = prose(task)
    return tasks


def solve_formal(task, formal):
    """Rebuild the task from the model's formalization and solve it exactly."""
    family = task["family"]
    if family == "prerequisite-budget":
        rows = [{"id": i["id"], "cost": i["cost"], "value": i["value"], "requires": sorted(i["requires"])}
                for i in formal["items"]]
        rebuilt = {"family": family, "rows": rows, "budget": formal["budget"]}
    else:
        rows = [{"id": s["id"], "cost": s["cost"], "windows": sorted(s["windows"])} for s in formal["services"]]
        rebuilt = {"family": family, "rows": rows, "windows": sorted(formal["windows"])}
    if not 1 <= len(rows) <= 16 or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("formalization has an invalid item list")
    return optimum(rebuilt)


def collect(tasks, key, workers=8, worker_budget=".05"):
    def worker(group):
        provider = ClaudeCodingProvider(key, CHEAPEST_CLAUDE_MODEL, run_budget_usd=Decimal(worker_budget))
        out = []
        for task in group:
            answers = {}
            for arm in task["order"]:
                try:
                    if arm == "tool":
                        formal = json.loads(provider.complete_json_text(
                            task["prose"] + "\nDo not solve it. Transcribe every stated number, ID and "
                            "requirement exactly into the JSON structure.", FORMAL[task["family"]],
                            max_tokens=3000))
                        answers[arm] = {"selected": solve_formal(task, formal)}
                    else:
                        question = task["prose"] + "\nReturn only the selected IDs."
                        if arm == "advice":
                            question += "\nRelevant stored skill: " + SKILLS[task["family"]]
                        answers[arm] = json.loads(provider.complete_json_text(question, ANSWER, max_tokens=3000))
                except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
                    answers[arm] = {"error": "output_limit" if "output limit" in str(exc) else type(exc).__name__}
            out.append({"id": task["id"], "answers": answers})
        return out, provider.budget_report()["spent_usd"]

    with ThreadPoolExecutor(max_workers=workers) as pool:
        batches = list(pool.map(worker, [tasks[i::workers] for i in range(workers)]))
    return {"model": CHEAPEST_CLAUDE_MODEL, "pairs": [p for b, _ in batches for p in b],
            "spend_usd": sum(c for _, c in batches)}


def _mcnemar(gains, losses):
    n = gains + losses
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(gains, losses) + 1)) / 2 ** n) if n else 1.0


def score(tasks, responses):
    by_id = {p["id"]: p["answers"] for p in responses["pairs"]}
    if set(by_id) != {t["id"] for t in tasks}:
        raise ValueError("answers do not cover the frozen tasks")
    correct = {arm: {} for arm in ARMS}
    errors = {arm: Counter() for arm in ARMS}
    for task in tasks:
        want = optimum(task)
        for arm in ARMS:
            answer = by_id[task["id"]].get(arm, {"error": "missing"})
            if "error" in answer:
                errors[arm][answer["error"]] += 1
            selected = answer.get("selected")
            correct[arm][task["id"]] = isinstance(selected, list) and sorted(map(str, selected)) == want
    report = {"tasks": len(tasks), "model": responses["model"], "spend_usd": responses["spend_usd"],
              "correct": {arm: sum(v.values()) for arm, v in correct.items()},
              "by_family": {f: {arm: sum(correct[arm][t["id"]] for t in tasks if t["family"] == f) for arm in ARMS}
                            for f in SKILLS},
              "errors": {arm: dict(c) for arm, c in errors.items()}, "pairs": {}}
    for a, b in (("advice", "control"), ("tool", "control"), ("tool", "advice")):
        gains = sum(correct[a][i] and not correct[b][i] for i in correct[a])
        losses = sum(correct[b][i] and not correct[a][i] for i in correct[a])
        report["pairs"][f"{a}_vs_{b}"] = {"only_" + a: gains, "only_" + b: losses,
                                          "exact_mcnemar_p": _mcnemar(gains, losses)}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["freeze", "collect", "score"])
    parser.add_argument("path", type=Path)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--per-family", type=int, default=20)
    parser.add_argument("--choices", type=int, default=14)
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--env", type=Path)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.action == "freeze":
        args.path.write_text(json.dumps(freeze(args.seed, args.per_family, args.choices), indent=1) + "\n")
        return
    tasks = json.loads(args.path.read_text())
    if args.action == "collect":
        key = next(line.split("=", 1)[1].strip().strip("'\042")
                   for line in args.env.read_text().splitlines() if line.startswith("ANTHROPIC_API_KEY="))
        result = collect(tasks, key, args.workers)
    else:
        result = score(tasks, json.loads(args.answers.read_text()))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

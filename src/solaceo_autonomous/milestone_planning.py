"""Plan a small portfolio of dependent milestones and replan from receipts."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from itertools import combinations
import json
from pathlib import Path
from typing import Collection, Mapping


@dataclass(frozen=True)
class Step:
    cost: int
    requires: tuple[str, ...] = ()


def plan_milestones(
    steps: Mapping[str, Step],
    priorities: Mapping[str, int],
    budget: int,
    *,
    completed: Collection[str] = (),
    failed: Collection[str] = (),
) -> dict:
    """Maximize remaining priority, then minimize cost, then break ties by ID."""
    completed, failed = set(completed), set(failed)
    if (type(budget) is not int or budget < 0 or len(steps) > 128 or len(priorities) > 14
            or not (set(priorities) | completed | failed) <= steps.keys() or completed & failed):
        raise ValueError("Invalid bounds or receipt IDs")
    if any(type(value) is not int or value <= 0 for value in priorities.values()):
        raise ValueError("Milestone priorities must be positive integers")
    graph = {}
    for name, step in sorted(steps.items()):
        parents = set(step.requires)
        if type(step.cost) is not int or step.cost < 0 or not parents <= steps.keys():
            raise ValueError("Each step needs a nonnegative cost and known prerequisites")
        if name in completed and not parents <= completed:
            raise ValueError("A completed step is missing completed prerequisites")
        graph[name] = tuple(sorted(parents))
    try:
        ordered = tuple(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError("The milestone graph contains a cycle") from exc

    closures = {}
    for name in ordered:
        closures[name] = ({name} | set().union(*(closures[parent] for parent in graph[name]))) - completed

    active = sorted(priorities.keys() - completed)
    available = [name for name in active if not closures[name] & failed]
    best_key = (0, 0, ())
    best_steps = set()
    for count in range(1, len(available) + 1):
        for selected in combinations(available, count):
            required = set().union(*(closures[name] for name in selected))
            cost = sum(steps[name].cost for name in required)
            if cost > budget:
                continue
            # A prerequisite can itself satisfy another milestone.
            reached = tuple(name for name in active if name in required)
            key = (-sum(priorities[name] for name in reached), cost, reached)
            if key < best_key:
                best_key, best_steps = key, required

    priority, cost, selected = best_key
    return {"milestones": selected, "steps": tuple(name for name in ordered if name in best_steps),
            "ready": tuple(name for name in ordered if name in best_steps and set(graph[name]) <= completed),
            "blocked": tuple(name for name in active if name not in available),
            "deferred": tuple(name for name in available if name not in selected),
            "priority": -priority, "cost": cost}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    args = parser.parse_args()
    try:
        request = json.loads(args.plan.read_text())
        steps = {name: Step(**spec) for name, spec in request.pop("steps").items()}
        result = plan_milestones(steps, **request)
    except (OSError, ValueError, AttributeError, TypeError, KeyError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

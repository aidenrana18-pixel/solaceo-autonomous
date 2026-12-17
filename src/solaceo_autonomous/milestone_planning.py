"""Plan a small portfolio of dependent milestones and replan from receipts."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from itertools import combinations
import json
from pathlib import Path
from typing import Collection, Mapping


MAX_MILESTONES = 64
SEARCH_NODE_LIMIT = 2_000_000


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
    if (type(budget) is not int or budget < 0 or len(steps) > 128 or len(priorities) > MAX_MILESTONES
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
    best_key, best_steps = _search(available, active, closures, steps, priorities, budget)

    priority, cost, selected = best_key
    return {"milestones": selected, "steps": tuple(name for name in ordered if name in best_steps),
            "ready": tuple(name for name in ordered if name in best_steps and set(graph[name]) <= completed),
            "blocked": tuple(name for name in active if name not in available),
            "deferred": tuple(name for name in available if name not in selected),
            "priority": -priority, "cost": cost}


def _fractional_bound(items, capacity):
    """Upper bound on extra priority: each milestone must at least pay its own step cost.

    Shared prerequisites are ignored (optimistic), and items may be taken fractionally.
    """
    total = 0.0
    for value, weight in sorted(items, key=lambda vw: -(vw[0] / vw[1]) if vw[1] else float("-inf")):
        if weight <= capacity:
            total += value
            capacity -= weight
        else:
            total += value * capacity / weight
            break
    return total


def _search(available, active, closures, steps, priorities, budget):
    """Exact branch and bound over milestone subsets.

    Same objective and tie-break as comparing every subset: maximize the priority of milestones
    reached, then minimize cost, then the lexicographically smallest tuple of reached milestones.
    Milestones are tried in descending priority, so a strong plan is found early. A branch is cut
    when a fractional-knapsack bound (each milestone pays at least its own step cost) cannot beat
    the best priority, or cannot tie it at no greater cost. A step set already explored with at least the same remaining options is skipped.
    """
    order = sorted(available, key=lambda name: (-priorities[name], name))
    # suffix[i] = priority still obtainable from order[i:]
    suffix = [0] * (len(order) + 1)
    for i in range(len(order) - 1, -1, -1):
        suffix[i] = suffix[i + 1] + priorities[order[i]]
    best = [(0, 0, ()), set()]
    seen: dict[frozenset, int] = {}
    nodes = [0]

    def key_of(required):
        reached = tuple(name for name in active if name in required)
        return (-sum(priorities[name] for name in reached), sum(steps[n].cost for n in required), reached)

    def visit(i, required, cost):
        nodes[0] += 1
        if nodes[0] > SEARCH_NODE_LIMIT:
            raise ValueError("Milestone search exceeded its node limit; reduce the milestone set")
        frozen = frozenset(required)
        if seen.get(frozen, len(order) + 1) <= i:
            return  # already explored with at least these options
        seen[frozen] = i
        key = key_of(required)
        if key < best[0]:
            best[0], best[1] = key, set(required)
        reached_priority = -key[0]
        upper = reached_priority + _fractional_bound(
            [(priorities[n], steps[n].cost) for n in order[i:] if n not in required], budget - cost)
        best_priority, best_cost = -best[0][0], best[0][1]
        if upper < best_priority or (upper == best_priority and cost > best_cost):
            return
        for j in range(i, len(order)):
            name = order[j]
            if name in required:
                continue
            extra = closures[name] - required
            added = sum(steps[n].cost for n in extra)
            if cost + added <= budget:
                visit(j + 1, required | extra, cost + added)

    visit(0, set(), 0)
    return best[0], best[1]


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

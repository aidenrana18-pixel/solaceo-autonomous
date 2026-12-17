import pytest

from solaceo_autonomous.milestone_planning import Step, plan_milestones


def test_comparing_combinations_beats_highest_priority_first():
    steps = {"prepare": Step(2), "a": Step(2, ("prepare",)), "b": Step(2, ("prepare",)),
             "solo": Step(6)}
    result = plan_milestones(steps, {"a": 5, "b": 5, "solo": 9}, 6)
    assert result["priority"] == 10
    assert result["cost"] == 6
    assert result["steps"] == ("prepare", "a", "b")
    assert result["ready"] == ("prepare",)


def test_replans_from_failures_and_never_readds_completed_work():
    steps = {"prep": Step(2), "eval": Step(2, ("prep",)), "external": Step(8),
             "publish": Step(5, ("external",)), "verify": Step(1, ("eval",))}
    priorities = {"eval": 2, "verify": 4, "publish": 9}
    result = plan_milestones(steps, priorities, 3, completed={"prep"}, failed={"external"})
    assert result["milestones"] == ("eval", "verify")
    assert result["steps"] == ("eval", "verify")
    assert result["ready"] == ("eval",)
    assert result["blocked"] == ("publish",)
    assert result["cost"] == 3 and result["priority"] == 6
    assert plan_milestones(steps, priorities, 1, completed={"prep", "eval"})["steps"] == ("verify",)


def test_rejects_cycles_and_inconsistent_receipts():
    with pytest.raises(ValueError, match="cycle"):
        plan_milestones({"a": Step(1, ("b",)), "b": Step(1, ("a",))}, {"a": 1}, 2)
    with pytest.raises(ValueError, match="missing completed"):
        plan_milestones({"a": Step(1, ("b",)), "b": Step(1)}, {"a": 1}, 2, completed={"a"})


def test_cli_consumes_a_budget_and_completed_receipts(tmp_path, monkeypatch, capsys):
    import json
    import sys

    from solaceo_autonomous.milestone_planning import main

    request = tmp_path / "request.json"
    request.write_text(json.dumps({"steps": {"a": {"cost": 3}, "b": {"cost": 2, "requires": ["a"]}},
                                   "priorities": {"b": 1}, "budget": 2, "completed": ["a"]}))
    monkeypatch.setattr(sys, "argv", ["milestone_planning", str(request)])
    main()
    out = json.loads(capsys.readouterr().out)
    assert out["steps"] == out["ready"] == ["b"]


def _brute(steps, priorities, budget, completed=(), failed=()):
    """The original exhaustive search, kept as the reference for the branch-and-bound planner."""
    from graphlib import TopologicalSorter
    from itertools import combinations
    completed, failed = set(completed), set(failed)
    graph = {n: tuple(sorted(s.requires)) for n, s in sorted(steps.items())}
    ordered = tuple(TopologicalSorter(graph).static_order())
    closures = {}
    for name in ordered:
        closures[name] = ({name} | set().union(*(closures[p] for p in graph[name]))) - completed
    active = sorted(priorities.keys() - completed)
    available = [n for n in active if not closures[n] & failed]
    best_key = (0, 0, ())
    for count in range(1, len(available) + 1):
        for selected in combinations(available, count):
            required = set().union(*(closures[n] for n in selected))
            cost = sum(steps[n].cost for n in required)
            if cost > budget:
                continue
            reached = tuple(n for n in active if n in required)
            key = (-sum(priorities[n] for n in reached), cost, reached)
            best_key = min(best_key, key)
    return best_key


def test_branch_and_bound_matches_exhaustive_search_on_random_plans():
    import random
    rng = random.Random(7)
    for _ in range(500):
        n = rng.randint(1, 14)
        names = [f"s{i}" for i in range(n)]
        steps = {name: Step(rng.randint(0, 6), tuple(rng.sample(names[:i], rng.randint(0, min(2, i)))))
                 for i, name in enumerate(names)}
        milestones = rng.sample(names, rng.randint(1, min(12, n)))
        priorities = {m: rng.randint(1, 9) for m in milestones}
        budget = rng.randint(0, 40)
        completed = set()
        for name in names:  # completed sets must be prerequisite-closed
            if rng.random() < 0.15 and set(steps[name].requires) <= completed:
                completed.add(name)
        failed = {x for x in names if x not in completed and rng.random() < 0.1}
        result = plan_milestones(steps, priorities, budget, completed=completed, failed=failed)
        expected = _brute(steps, priorities, budget, completed, failed)
        assert (-result["priority"], result["cost"], result["milestones"]) == expected


def test_plans_forty_milestones_quickly():
    import time
    steps = {f"base{i}": Step(3) for i in range(8)}
    steps |= {f"m{i}": Step(1 + i % 4, (f"base{i % 8}",)) for i in range(40)}
    priorities = {f"m{i}": 1 + (i * 7) % 10 for i in range(40)}
    start = time.time()
    result = plan_milestones(steps, priorities, 40)
    assert time.time() - start < 10
    assert result["cost"] <= 40 and result["priority"] > 0

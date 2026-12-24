"""A small delivery world: one truck, parcels, and places joined by roads. No model and no network."""
from __future__ import annotations

import pytest

from solaceo_autonomous.campaign import planbench_search as search
from solaceo_autonomous.plan_execution import carry_out

PLACES = ("a", "b", "c", "d")


def actions(places=PLACES, parcels=("p",), roads=None):
    roads = roads or [(x, y) for x in places for y in places if x != y]
    out = [(("drive", "t", x, y), {("at", "t", x)}, {("at", "t", y)}, {("at", "t", x)}) for x, y in roads]
    for p in parcels:
        for x in places:
            here = ("at", "t", x)
            out.append((("load", p, "t", x), {here, ("at", p, x)}, {("in", p, "t")}, {("at", p, x)}))
            out.append((("unload", p, "t", x), {here, ("in", p, "t")}, {("at", p, x)}, {("in", p, "t")}))
    return out


class World:
    """``fault(call_number, step)`` returns None, or (outcome, whether the step still happens)."""

    def __init__(self, rules, state, fault=lambda n, step: None):
        self.rules = {r[0]: r for r in rules}
        self.state, self.fault, self.calls = set(state), fault, []

    def act(self, step):
        self.calls.append(step)
        outcome, happens = self.fault(len(self.calls), step) or ({"status": "done"}, True)
        _, pre, adds, dels = self.rules[step]
        if happens and set(pre) <= self.state:
            self.state = (self.state - set(dels)) | set(adds)
        return outcome

    def run(self, goal, **kw):
        return carry_out(goal, lambda: set(self.state), self.act, list(self.rules.values()), **kw)


START = {("at", "t", "a"), ("at", "p", "a")}
GOAL = {("at", "p", "c")}


def test_reaches_the_goal_and_logs_each_checked_step():
    world = World(actions(), START)
    result = world.run(GOAL)
    assert result["status"] == "done" and result["missing"] == [] and result["plans"] == 1
    assert [row["worked"] for row in result["log"]] == [True, True, True]


def test_goes_around_a_refused_step_without_repeating_it():
    refused = ("drive", "t", "a", "c")
    world = World(actions(), START, lambda n, s: ({"status": "failed", "reason": "closed"}, False) if s == refused else None)
    result = world.run(GOAL)
    assert result["status"] == "done" and world.calls.count(refused) == 1 and result["failed_steps"] == [refused]
    assert result["log"][1]["reason"] == "closed"


def test_success_that_had_no_effect_is_noticed_and_repeated_once():
    world = World(actions(), START, lambda n, s: ({"status": "done"}, False) if n == 1 else None)
    result = world.run(GOAL)
    assert result["status"] == "done" and world.calls[0] == world.calls[1]


def test_a_call_marked_not_repeatable_is_not_sent_again():
    world = World(actions(roads=[("a", "c")]), START,
                  lambda n, s: ({"status": "done", "repeatable": False}, False) if n == 1 else None)
    assert world.run(GOAL)["status"] == "blocked" and len(world.calls) == 1


def test_lost_reply_is_settled_by_reading_the_state():
    world = World(actions(), START, lambda n, s: ({"status": "unknown"}, True))
    result = world.run(GOAL)
    assert result["status"] == "done" and len(world.calls) == len(set(world.calls)) == 3


def test_outage_on_the_only_route_is_tried_again_but_a_refusal_is_not():
    only = actions(roads=[("a", "c")])
    busy = World(only, START, lambda n, s: ({"status": "failed", "retryable": True}, False) if n in (1, 2, 3) else None)
    assert busy.run(GOAL)["status"] == "done"
    down = World(only, START, lambda n, s: ({"status": "failed", "retryable": True}, False))
    result = down.run(GOAL)
    assert (result["status"], result["retryable"], len(down.calls)) == ("blocked", True, 4)
    refused = World(only, START, lambda n, s: ({"status": "failed"}, False))
    result = refused.run(GOAL)
    assert (result["status"], result["retryable"], len(refused.calls)) == ("blocked", False, 1)


@pytest.mark.parametrize("retryable", [False, True])
def test_closed_destination_does_not_loop(retryable):
    """Found by the joined-agent work: driving about changed the situation, which re-allowed the refused step."""
    places = tuple("abcdefghij")
    world = World(actions(places), START,
                  lambda n, s: ({"status": "failed", "retryable": retryable}, False) if s[0] == "drive" and s[3] == "c" else None)
    result = world.run(GOAL)
    assert result["status"] == "blocked" and len(world.calls) < 40


def test_outside_change_and_changed_goal_are_replanned():
    moved = []

    def goal():
        return {("at", "p", "d")} if moved else GOAL

    world = World(actions(), START)
    inner = world.act

    def act(step):
        outcome = inner(step)
        if len(world.calls) == 2:
            world.state = (world.state - {("at", "t", "c")}) | {("at", "t", "b")}  # someone moved the truck
            moved.append(True)
        return outcome

    result = carry_out(goal, lambda: set(world.state), act, list(world.rules.values()))
    assert result["status"] == "done" and ("at", "p", "d") in world.state and result["plans"] == 2


def test_says_why_it_stopped():
    assert World(actions(roads=[("b", "c")]), START).run(GOAL)["status"] == "impossible"
    assert World(actions(), START).run(GOAL, max_steps=1)["status"] == "out_of_steps"
    assert World(actions(), START).run(GOAL, max_plans=0)["status"] == "out_of_steps"
    many = tuple(f"p{i}" for i in range(4))
    crowded = World(actions(parcels=many), {("at", "t", "a")} | {("at", p, "a") for p in many})
    assert crowded.run({("at", p, "c") for p in many}, node_limit=1)["status"] == "out_of_search"
    reads = iter([START, None, None])
    unread = carry_out(GOAL, lambda: next(reads), lambda s: {"status": "unknown"}, actions())
    assert unread["status"] == "unverified" and unread["log"][0]["worked"] is None
    with pytest.raises(ValueError, match="no usable status"):
        carry_out(GOAL, lambda: START, lambda s: {}, actions())


def _blocks(names):
    out = []
    for x in names:
        out.append((("pick-up", x), {("clear", x), ("ontable", x), ("handempty",)}, {("holding", x)},
                    {("clear", x), ("ontable", x), ("handempty",)}))
        out.append((("put-down", x), {("holding", x)}, {("clear", x), ("ontable", x), ("handempty",)}, {("holding", x)}))
        for y in names:
            if x != y:
                held = {("holding", x), ("clear", y)}
                placed = {("on", x, y), ("clear", x), ("handempty",)}
                out.append((("stack", x, y), held, placed, held))
                out.append((("unstack", x, y), placed, held, placed))
    return [(s, frozenset(p), frozenset(a), frozenset(d)) for s, p, a, d in out]


def test_towers_are_ordered_from_the_bottom():
    init = {("handempty",)} | {(f, x) for x in "abcd" for f in ("clear", "ontable")}
    goal = {("on", "a", "b"), ("on", "b", "c"), ("on", "c", "d")}
    before = search.goal_order(_blocks("abcd"), init, goal)
    assert before[("on", "a", "b")] >= {("on", "b", "c")} and before[("on", "c", "d")] == set()
    found = search.solve_grounded(_blocks("abcd"), init, goal)
    assert found["plan"] == search.solve_grounded(reversed(_blocks("abcd")), init, goal)["plan"] and len(found["plan"]) == 6


def test_impossible_goals_are_told_apart_from_an_exhausted_search():
    init = {("handempty",)} | {(f, x) for x in "abcd" for f in ("clear", "ontable")}
    cycle = {("on", "a", "b"), ("on", "b", "a")}
    assert search.solve_grounded(_blocks("ab"), {a for a in init if a[-1] in ("a", "b", "handempty")}, cycle)["error"] == "no_plan_in_model"
    tower = {("on", "a", "b"), ("on", "b", "c"), ("on", "c", "d")}
    assert search.solve_grounded(_blocks("abcd"), init, tower, node_limit=2)["error"] == "search_exhausted"


def test_simplify_drops_steps_the_goal_does_not_need():
    rules = _blocks("ab")
    init = {("handempty",), ("clear", "a"), ("clear", "b"), ("ontable", "a"), ("ontable", "b")}
    plan = [("pick-up", "b"), ("put-down", "b"), ("pick-up", "a"), ("stack", "a", "b")]
    assert search.simplify(rules, init, {("on", "a", "b")}, plan) == plan[2:]


def test_kinds_missing_from_training_are_widened_only_when_needed():
    """The campaign-2 depots failure: no training row dropped a crate at a distributor."""
    model = {"actions": [
        {"name": "drive", "parameters": ["t", "x", "y"], "preconditions": ["at(t,x)"], "add": ["at(t,y)"], "delete": ["at(t,x)"]},
        {"name": "drop", "parameters": ["c", "t", "x"], "preconditions": ["at(t,x)", "in(c,t)"], "add": ["at(c,x)"],
         "delete": ["in(c,t)"]}]}
    place = ["depot", "distributor"]
    kinds = {"drive": [["truck"], place, place], "drop": [["crate"], ["truck"], ["depot"]]}
    assert search.widen_kinds(kinds) == {"drive": kinds["drive"], "drop": [["crate"], ["truck"], place]}
    objects = ["truck0", "crate0", "depot0", "distributor0"]
    init = {("at", "truck0", "depot0"), ("in", "crate0", "truck0")}
    goal = {("at", "crate0", "distributor0")}
    assert search.search(model, kinds, objects, "depots", init, goal, "hadd", 100)["error"] == "no_plan_in_model"
    found = search.solve(model, kinds, objects, "depots", init, goal)
    assert found["plan"] == [("drive", "truck0", "depot0", "distributor0"), ("drop", "crate0", "truck0", "distributor0")]


def test_long_track_uses_the_staged_search_when_asked():
    from solaceo_autonomous.campaign import planbench_long, planbench_world
    info = {"predicates": {"at": "{} is at {}", "in": "{} is in {}"},
            "actions": {"drive": "drive {} from {} to {}", "drop": "drop {} from {} at {}"},
            "encoded_objects": {"truck": "truck{}", "crate": "crate{}", "depot": "depot{}", "distributor": "distributor{}"}}
    place = ["depot", "distributor"]
    learned = {"kinds": {"drive": [["truck"], place, place], "drop": [["crate"], ["truck"], ["depot"]]}, "model": {"actions": [
        {"name": "drive", "parameters": ["t", "x", "y"], "preconditions": ["at(t,x)"], "add": ["at(t,y)"], "delete": ["at(t,x)"]},
        {"name": "drop", "parameters": ["c", "t", "x"], "preconditions": ["at(t,x)", "in(c,t)"], "add": ["at(c,x)"],
         "delete": ["in(c,t)"]}]}}
    task = {"domain": "depots", "objects": ["truck0", "crate0", "depot0", "distributor0"], "receipts": [],
            "state": ["truck0 is at depot0", "crate0 is in truck0"], "goal": ["crate0 is at distributor0"]}
    render = planbench_world.Renderer("depots", info)
    whole = planbench_long.plan_with_model(learned, render, task, planbench_long.INCUMBENT)
    staged = planbench_long.plan_with_model(learned, render, task, {**planbench_long.INCUMBENT, "search": "staged"})
    assert "error" in whole
    assert staged["plan"] == ["drive truck0 from depot0 to distributor0", "drop crate0 from truck0 at distributor0"]

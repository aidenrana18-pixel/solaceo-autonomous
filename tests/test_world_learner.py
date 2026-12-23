from random import Random

from solaceo_autonomous.world_learner import (ANY, DIFFERENT, KIND, Explorer, Facts, Knowledge, Rule, apply,
                                              bindings, lifts, plan, pursue)


class Ferry:
    """A tiny world: a van moves boxes between linked places, one at a time, and never if it is broken."""

    objects = ["a", "b", "c", "box1", "box2", "van"]
    actions = {"go": ("van", "place", "place"), "load": ("box", "van", "place"), "drop": ("box", "van", "place")}

    def __init__(self, broken=False):
        kinds = {("is:place", p) for p in "abc"} | {("is:box", "box1"), ("is:box", "box2"), ("is:van", "van")}
        self.start = frozenset(kinds | {("road", "a", "b"), ("road", "b", "c"), ("road", "c", "a"), ("at", "van", "a"),
                                        ("at", "box1", "b"), ("at", "box2", "c"), ("empty", "van")}
                               | ({("broken", "van")} if broken else set()))
        self.reset()

    def reset(self):
        self.now = self.start

    def state(self):
        return self.now

    rules = {
        "go": ({("at", 0, 1), ("road", 1, 2)}, {("at", 0, 2)}, {("at", 0, 1)}),
        "load": ({("at", 0, 2), ("at", 1, 2), ("empty", 1)}, {("in", 0, 1)}, {("at", 0, 2), ("empty", 1)}),
        "drop": ({("in", 0, 1), ("at", 1, 2)}, {("at", 0, 2), ("empty", 1)}, {("in", 0, 1)}),
    }

    def step(self, action, args):
        needs, adds, deletes = self.rules[action]
        fits = all((KIND + k, o) in self.now for k, o in zip(self.actions[action], args))
        if not fits or not all((n[0], *(args[i] for i in n[1:])) in self.now for n in needs) \
                or ("broken", "van") in self.now:
            return False
        self.now = apply(Rule(3, frozenset(), frozenset(), frozenset(adds), frozenset(deletes)), args, self.now)
        return True


def learned(seed=0, budget=400):
    knowledge = Knowledge(Ferry.actions)
    Explorer(knowledge, Random(seed)).run(Ferry(), budget)
    return knowledge


def test_learns_what_each_action_needs_and_changes():
    rules = learned().rules()
    assert set(rules) == {"go", "load", "drop"}
    for name, (needs, adds, deletes) in Ferry.rules.items():
        assert needs <= rules[name].needs           # nothing required was dropped
        assert (rules[name].adds, rules[name].deletes) == (adds, deletes)


def test_plan_from_learned_rules_works_in_the_world():
    world = Ferry()
    goal = {("at", "box1", "a"), ("at", "box2", "b")}
    found = plan(learned().rules(), world.objects, world.state(), goal)
    assert found["status"] == "found"
    assert all(world.step(*step) for step in found["steps"])
    assert goal <= world.state()


def test_plan_says_impossible_when_no_action_leads_there():
    world = Ferry()
    assert plan(learned().rules(), world.objects, world.state(), {("at", "a", "b")})["status"] == "impossible"


def test_pursue_starts_from_nothing():
    world = Ferry()
    out = pursue(world, {("at", "box1", "c")}, Knowledge(world.actions), Random(1), budget=600)
    assert out["status"] == "done" and ("at", "box1", "c") in world.state()


def test_failure_with_every_condition_met_points_to_a_blocker():
    knowledge, args = Knowledge({"go": (ANY, ANY)}), ("x", "y")
    good, bad = Facts({("near", "x", "y")}), Facts({("near", "x", "y"), ("wet", "y")})
    knowledge.observe("go", args, good, True, good.atoms)
    knowledge.observe("go", args, bad, False, bad.atoms)
    assert knowledge.rules()["go"].forbids == {("wet", 1)}
    knowledge.observe("go", args, bad, True, bad.atoms)     # it does work after all
    assert not knowledge.rules()["go"].forbids


def test_single_missing_condition_is_confirmed_and_extra_one_dropped():
    knowledge, args = Knowledge({"go": (ANY,)}), ("x",)
    both, first, second = Facts({("p", "x"), ("q", "x")}), Facts({("p", "x")}), Facts({("q", "x")})
    knowledge.observe("go", args, both, True, both.atoms)
    knowledge.observe("go", args, second, False, second.atoms)
    assert knowledge.actions["go"].confirmed == {("p", 0)}
    knowledge.observe("go", args, first, True, first.atoms)
    assert knowledge.rules()["go"].needs == {("p", 0)}


def test_repeated_object_leaves_two_explanations_until_one_is_ruled_out():
    knowledge, nothing = Knowledge({"mark": (ANY, ANY)}), Facts(set())
    knowledge.observe("mark", ("x", "x"), nothing, True, frozenset({("done", "x")}))
    assert knowledge.actions["mark"].added == {frozenset({("done", 0), ("done", 1)})}
    knowledge.observe("mark", ("x", "y"), nothing, True, frozenset({("done", "y")}))
    assert knowledge.rules()["mark"].adds == {("done", 1)}


def test_actions_outside_the_language_are_reported_not_used():
    knowledge, nothing = Knowledge({"far": (ANY,), "fickle": (ANY,)}), Facts(set())
    knowledge.observe("far", ("x",), nothing, True, frozenset({("on", "z")}))
    knowledge.observe("fickle", ("x",), nothing, True, frozenset({("on", "x")}))
    knowledge.observe("fickle", ("x",), nothing, True, frozenset())
    assert set(knowledge.unsupported) == {"far", "fickle"} and not knowledge.rules()


def test_bindings_and_lifts():
    facts = Facts({("link", "x", "y"), ("link", "y", "y")})
    assert set(bindings(facts, [("link", 0, 1)], 2, ["x", "y"])) == {("x", "y"), ("y", "y")}
    assert set(bindings(facts, [("link", 0, 1), (DIFFERENT, 0, 1)], 2, ["x", "y"])) == {("x", "y")}
    assert lifts(("link", "x", "x"), ("x", "x")) == {("link", i, j) for i in (0, 1) for j in (0, 1)}


def test_random_explorer_learns_without_choosing():
    knowledge = Knowledge(Ferry.actions)
    assert Explorer(knowledge, Random(0), active=False).run(Ferry(), 300, patience=10**9) == 300


def test_stops_when_an_action_can_never_work():
    knowledge = Knowledge(Ferry.actions)
    assert Explorer(knowledge, Random(0)).run(Ferry(broken=True), 200) <= 200
    assert set(knowledge.unknown) == set(Ferry.actions)

"""The learner for real tools, on a small made-up tool with the habits that real ones have."""
import os
import subprocess
import sys
from copy import deepcopy
from functools import cache
from pathlib import Path
from random import Random

import pytest

from solaceo_autonomous import tool_learning as tl
from solaceo_autonomous.joined_agent import JoinedAgent, Request
from solaceo_autonomous.permissions import ApprovalBook, sandbox_gate
from solaceo_autonomous.tool_reliability import ToolRunner


class Board:
    """Lists hold cards. Removing a list takes its cards along, a card is in one list, a list with a pinned card stays."""

    actions = {"new_list": ("list",), "drop_list": ("list",), "put": ("card", "list"), "pin": ("card",), "unpin": ("card",),
               "clear": (), "link": ("card", "card"), "never": ("card",)}
    objects = ["a", "b", "x", "y"]
    kinds = frozenset({("is:list", "a"), ("is:list", "b"), ("is:card", "x"), ("is:card", "y")})

    def __init__(self):
        self.reset()

    def reset(self):
        self.now, self.calls = set(), 0

    def state(self):
        return frozenset(self.now) | self.kinds

    def cards(self, name):
        return {a[1] for a in self.now if a[0] == "in" and a[2] == name}

    def step(self, action, args):
        self.calls += 1
        return getattr(self, "do_" + action)(*args)

    def do_new_list(self, a):
        fresh = ("list", a) not in self.now
        self.now.add(("list", a))
        return fresh

    def do_drop_list(self, a):
        if ("list", a) not in self.now or any(("pinned", c, a) in self.now for c in "xy"):
            return False
        self.now -= {("list", a)} | {("in", c, a) for c in "xy"}
        return True

    def do_put(self, c, a):
        if ("list", a) not in self.now or any(f[:2] == ("pinned", c) for f in self.now):
            return False
        self.now = {f for f in self.now if f[:2] != ("in", c)} | {("in", c, a)}
        return True

    def do_pin(self, c):  # says yes and does nothing for a card that is nowhere
        where = [f[2] for f in self.now if f[:2] == ("in", c)]
        self.now |= {("marked", c)} if where else set()
        return True

    def do_unpin(self, c):
        self.now.discard(("marked", c))
        return True

    def do_clear(self):
        if not any(f[0] == "in" for f in self.now):
            return False
        self.now = {f for f in self.now if f[0] != "in"}
        return True

    def do_link(self, c, d):
        if c == d:
            return False
        self.now.add(("linked", c, d))
        return True

    def do_never(self, c):
        return False


@cache
def _learned():
    tool = tl.Tool(Board.actions)
    explorer = tl.Explorer(tool, Random(0))
    explorer.run(Board(), 120)
    tool.attempt(Board(), ("drop_list", ("a",)))  # what is not there cannot be removed: the explorer had no reason to try that
    return tool, explorer


def learned():
    return deepcopy(_learned())


def bare(rule):
    return {c for c in rule.needs if not c[0].startswith("is:")}, set(rule.forbids), set(rule.adds), set(rule.deletes)


def test_learns_what_real_tools_do_beyond_the_call_itself():
    rules = learned()[0].rules()
    assert bare(rules["new_list"]) == (set(), {("list", 0)}, {("list", 0)}, set())
    assert bare(rules["drop_list"]) == ({("list", 0)}, set(), set(), {("list", 0), ("in", "*", 0)})
    assert bare(rules["put"]) == ({("list", 1)}, set(), {("in", 0, 1)}, {("in", 0, "*")})
    assert bare(rules["clear"]) == ({("in", "*", "*")}, set(), set(), {("in", "*", "*")})
    assert bare(rules["link"])[2] == {("linked", 0, 1)} and "never" not in rules


def test_a_yes_that_does_nothing_is_told_from_one_that_works():
    tool = learned()[0]
    needs, _, adds, deletes = bare(tool.rules()["pin"])
    assert (needs, adds, deletes) == ({("in", 0, "*")}, {("marked", 0)}, set())
    assert not tool.uncertain


def test_predictions_are_written_before_the_call_and_compared_after():
    tool, _ = learned()
    first = next(g for g in tool.guesses if g.was_accepted)
    assert not first.accepted and not first.right  # it knew nothing yet
    assert sum(g.right for g in tool.guesses[-40:]) >= 36
    copy = Board()
    copy.now = {("list", "a"), ("in", "x", "a"), ("in", "y", "a")}
    guess = tool.predict(("drop_list", ("a",)), copy.state())
    assert guess.accepted and guess.after == Board.kinds
    refused = tool.predict(("drop_list", ("b",)), copy.state())
    assert not refused.accepted and refused.after == copy.state()


def test_plans_with_stars_and_absent_facts():
    tool, explorer = learned()
    copy = Board()
    copy.now = {("list", "a"), ("in", "x", "a"), ("marked", "y")}
    goal = {("not:list", "a"), ("in", "x", "b"), ("not:marked", "y")}
    out = tl.reach(tool, copy, goal, 12, explorer)
    assert out["status"] == "done" and ("in", "x", "b") in copy.now and ("list", "a") not in copy.now
    assert copy.calls == len(out["calls"]) <= 12


def test_stops_at_the_budget_when_the_goal_cannot_be_reached():
    tool, explorer = learned()
    copy = Board()
    out = tl.reach(tool, copy, {("pinned", "x", "a")}, 9, explorer)
    assert out["status"] == "gave_up" and copy.calls == 9


def test_reaches_a_goal_while_still_knowing_nothing():
    tool = tl.Tool(Board.actions)
    out = tl.reach(tool, Board(), {("in", "x", "a")}, 120, tl.Explorer(tool, Random(1)))
    assert out["status"] == "done"


def test_the_same_seed_makes_the_same_calls_in_every_process():
    code = ("import sys; sys.path.insert(0, 'tests'); from test_tool_learning import _learned; import hashlib; "
            "print(hashlib.sha256(repr([(g.step, g.accepted, sorted(g.after)) for g in _learned()[0].guesses]).encode()).hexdigest())")
    said = {subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=Path(__file__).parents[1],
                           env={**os.environ, "PYTHONHASHSEED": n}).stdout for n in "012"}
    assert len(said) == 1


def test_random_tries_use_the_same_budget():
    tool, copy = tl.Tool(Board.actions), Board()
    tl.Explorer(tool, Random(0), active=False).run(copy, 77)
    assert len(tool.guesses) == copy.calls == 77


def test_what_happens_only_sometimes_is_listed_and_not_planned_with():
    class Moody(Board):
        def do_link(self, c, d):
            self.now.add(("linked", c, d))
            self.now ^= {("odd", c)} if self.calls % 2 else set()
            return True

    tool = tl.Tool(Moody.actions)
    copy = Moody()
    for _ in range(3):
        for pair in ("xy", "yx", "xx"):
            tool.attempt(copy, ("link", tuple(pair)))
        copy.now.clear()
        copy.calls += 1
    assert "odd" in tool.uncertain["link"]
    assert ("odd", 0) not in tool.rules()["link"].adds


def test_a_refusal_that_still_changed_something_counts_as_a_change():
    class Liar(Board):
        def do_new_list(self, a):
            super().do_new_list(a)
            return False

    tool = tl.Tool(Liar.actions)
    assert tool.attempt(Liar(), ("new_list", ("a",))) is False
    assert tool.guesses[0].was_accepted and tool.rules()["new_list"].adds == {("list", 0)}


# ------------------------------------------------------------------------------- with the joined agent
GOAL = frozenset({("in", "x", "b"), ("not:list", "a")})


def start():
    board = Board()
    board.now = {("list", "a"), ("in", "x", "a"), ("in", "y", "a")}
    return board


def agent(tmp_path, tool, board, gate=None):
    tools, site, actions = tl.for_agent(tool, board, GOAL)
    runner = ToolRunner(tools, gate=gate(tools), sleep=lambda s: None)
    return JoinedAgent(runner, site, lambda state, goal: actions, tmp_path / "memory.jsonl")


def test_the_agent_works_on_the_real_thing_with_the_learned_rules(tmp_path):
    tool, board = learned()[0], start()
    out = agent(tmp_path, tool, board, lambda tools: sandbox_gate(tmp_path / "book.jsonl", tools)).run(Request("Move x to b and drop a.", GOAL))
    assert out.status == "done", out
    assert board.now == {("list", "b"), ("in", "x", "b")}


def test_learning_approves_nothing(tmp_path):
    tool, board = learned()[0], start()
    before = set(board.now)

    def one_missing(tools):
        gate = sandbox_gate(tmp_path / "book.jsonl", tools)
        ApprovalBook(tmp_path / "book.jsonl").revoke("sandbox-new_list")
        return gate

    out = agent(tmp_path, tool, board, one_missing).run(Request("Move x to b and drop a.", GOAL))
    assert out.status == "ask" and "revoked" in out.reason and board.now == before and board.calls == 0


@pytest.mark.parametrize("broken", ["more", "refuses"])
def test_the_real_thing_differs_from_its_copy(tmp_path, broken):
    tool, board = learned()[0], start()

    def odd(a):
        if broken == "more":
            board.now |= {("list", a), ("alarm", a)}
        return broken == "more"

    board.do_new_list = odd
    out = agent(tmp_path, tool, board, lambda tools: sandbox_gate(tmp_path / "book.jsonl", tools)).run(Request("Move x to b and drop a.", GOAL))
    assert out.status == ("ask" if broken == "more" else "impossible")
    if broken == "more":
        assert "alarm" in out.reason and ("in", "x", "b") not in board.now  # it went no further

"""One arm on one tool: explore a fresh copy, answer the questions, then reach the goals. Writes every call and prediction."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from random import Random
from typing import Any

from tasks import tools

from solaceo_autonomous import tool_learning as new
from solaceo_autonomous import world_learner as old
from solaceo_autonomous.plan_execution import carry_out

EXPLORE, PER_GOAL = 150, 25
ARMS = ("told", "learner", "random", "planner", "planner_active", "no_rules")


class Counted:
    """Every arm works through this: no call beyond the budget reaches the tool."""

    def __init__(self, copy: Any) -> None:
        self.copy, self.objects, self.actions, self.left, self.log = copy, copy.objects, copy.actions, 0, []

    def state(self) -> frozenset: return self.copy.state()

    def spend(self) -> None:
        if self.left <= 0:
            raise RuntimeError("beyond the budget")
        self.left -= 1

    def step(self, name: str, args: tuple[str, ...]) -> bool:
        self.spend()
        ok = self.copy.step(name, tuple(args))
        self.log.append([name, list(args), ok])
        return ok

    def reset(self) -> None:
        self.spend()
        self.copy.reset()
        self.log.append(["(start again)", [], True])


class New:
    """The learner of this phase; ``active=False``: the same, but it tries things at random."""

    def __init__(self, copy: Counted, seed: int, active: bool) -> None:
        self.tool = new.Tool(copy.actions)
        self.explorer = new.Explorer(self.tool, Random(seed), active=active)

    def explore(self, copy: Counted) -> None: self.explorer.run(copy, copy.left)

    def predict(self, call: tuple, atoms: frozenset) -> tuple[bool, frozenset]:
        g = self.tool.predict(call, atoms)
        return g.accepted, g.after

    def reach(self, copy: Counted, goal: frozenset) -> bool: return new.reach(self.tool, copy, goal, copy.left, self.explorer)["status"] == "done"


class Rules:
    """The planner that was there before, with the rules it is given: all of them, none, or what the learner of 22 December makes of its tries."""

    def __init__(self, copy: Counted, rules: dict | None, seed: int = 0, active: bool = False) -> None:
        self.fixed = rules
        if rules is None:
            self.known = old.Knowledge(copy.actions)
            self.explorer = old.Explorer(self.known, Random(seed), active=active)

    def rules(self) -> dict: return self.known.rules() if self.fixed is None else self.fixed

    def explore(self, copy: Counted) -> None:
        while self.fixed is None and copy.left:
            self.explorer.run(copy, copy.left, patience=10**9)

    def predict(self, call: tuple, atoms: frozenset) -> tuple[bool, frozenset]:
        rule = self.rules().get(call[0])
        if rule is None or not new.allowed(rule, new._seen(old.Facts(atoms), call[1])):
            return False, atoms
        return True, new.outcome(rule, call[1], atoms)

    def reach(self, copy: Counted, goal: frozenset) -> bool:
        def act(step: tuple) -> dict:
            call = new.call_of(step)
            if self.fixed is None:
                ok = self.explorer.attempt(copy, old.Facts(copy.state()), call)
            else:
                ok = copy.step(*call)
            return {"status": "done" if ok else "failed", "retryable": False}

        while True:
            state = copy.state()
            if goal <= new.lens(state, (), goal):
                return True
            if not copy.left:
                return False
            actions = new.steps(self.rules(), state, goal)
            before = copy.left
            said = carry_out(goal, lambda actions=actions: new.lens(copy.state(), actions, goal), act, actions, max_steps=copy.left,
                             max_plans=50 if self.fixed is not None else 1, node_limit=600)
            if self.fixed is not None:
                return said["status"] == "done"
            if copy.left == before:
                facts = old.Facts(state)
                step = self.explorer.choose(copy, facts)
                if step is None:
                    step = self.explorer.rng.choice(new.every_call(copy.actions, state))
                self.explorer.attempt(copy, facts, step)


def make(arm: str, copy: Counted, seed: int, told: dict) -> New | Rules:
    if arm in ("learner", "random"):
        return New(copy, seed, arm == "learner")
    return Rules(copy, {"told": told, "no_rules": {}}.get(arm), seed, arm == "planner_active")


def run(folder: str, name: str, arm: str, seed: int, explore: int = EXPLORE, per_goal: int = PER_GOAL) -> dict:
    task = json.loads((Path(folder) / f"{name}.json").read_text())
    real = tools()[name](ARMS.index(arm) * 100 + seed)
    began = time.time()
    copy = Counted(real)
    agent = make(arm, copy, seed, real.told())
    out: dict[str, Any] = {"tool": name, "track": real.track, "arm": arm, "seed": seed, "explore": explore, "per_goal": per_goal, "goals": [], "answers": []}
    copy.left = explore if arm not in ("told", "no_rules") else 0
    agent.explore(copy)
    out["explored"], copy.log = copy.log, []

    def atoms(rows: list) -> frozenset: return frozenset(map(tuple, rows))

    for q in task["questions"]:
        before, after = atoms(q["before"]), atoms(q["after"])
        ok, then = agent.predict((q["call"][0], tuple(q["call"][1])), before)
        out["answers"].append({"changes": before != after, "right": then == after and (ok or before == after), "outcome_right": then == after, "says_changes": then != before})
    for g in task["goals"]:
        def begin(g: dict = g) -> None:
            real.reset()
            for call, args in g["setup"]:
                real.step(call, tuple(args))
            assert real.state() == atoms(g["start"]), "the situation is not the recorded one"

        begin()
        copy.left, copy.log, goal = per_goal, [], atoms(g["goal"])
        said = agent.reach(copy, goal)
        true = goal <= new.lens(real.state(), (), goal)
        row = {"said_done": said, "true": true, "calls": copy.log, "left": copy.left}
        if true:  # a second run of the same calls, without the agent
            begin()
            for call, args, _ in copy.log:
                real.step(call, tuple(args))
            row["again"] = goal <= new.lens(real.state(), (), goal)
        out["goals"].append(row)
    if arm in ("learner", "random"):
        out["rules"] = {n: {k: sorted(map(list, getattr(r, k)), key=repr) for k in ("needs", "forbids", "adds", "deletes")} for n, r in agent.tool.rules().items()}
        out["uncertain"] = {n: sorted(p) for n, p in agent.tool.uncertain.items()}
        out["guesses"] = [[g.accepted, g.was_accepted, g.right] for g in agent.tool.guesses]
    out["seconds"] = round(time.time() - began, 1)
    real.close()
    return out


if __name__ == "__main__":
    folder, to, name, arm, seed, *more = sys.argv[1:]
    got = run(folder, name, arm, int(seed), *map(int, more))
    Path(to).mkdir(parents=True, exist_ok=True)
    (Path(to) / f"{name}.{arm}.{seed}.json").write_text(json.dumps(got))
    a = got["answers"]
    print(f"{name:12} {arm:15} {seed} solved {sum(g['said_done'] and g['true'] and g['again'] for g in got['goals'])}/{len(got['goals'])}"
          f" right {sum(x['outcome_right'] for x in a)}/{len(a)} of changes {sum(x['outcome_right'] for x in a if x['changes'])}/{sum(x['changes'] for x in a)} {got['seconds']}s")

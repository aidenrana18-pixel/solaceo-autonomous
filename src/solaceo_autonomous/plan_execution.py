"""Carry out a long plan one checked step at a time, and find another way when a step fails.

The caller supplies three things, so nothing here depends on a particular domain, tool or model:

* ``goal``: a set of facts, or a function returning the current set (it is asked before every step, so a
  destination may change halfway);
* ``read_state``: returns the facts that hold now, or ``None`` when they cannot be read;
* ``act``: carries out one step and returns ``{"status": "done" | "failed" | "unknown", ...}``, the outcome shape
  of ``tool_reliability``. Safe retries of a single call belong there, not here. Add ``"repeatable": False`` when the
  call must not be sent again even though the state shows no effect (a delayed view, a write that is not idempotent).

``actions`` are the known rules, ``(step, preconditions, adds, deletes)``. Facts and steps are tuples:
``("at", "truck1", "depot2")``.

What a step reports is not taken as proof. The state is read after every step, and only the state decides whether
the step worked and whether the goal is reached. Steps that failed are remembered, so a new plan goes around them. A
step is tried again only when there is no other way, the state shows that it did nothing, and it was not refused.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from .campaign.planbench_search import solve_grounded

Fact = tuple[str, ...]
Action = tuple[Fact, frozenset, frozenset, frozenset]

STATUSES = (
    "done",           # the goal was read back from the state
    "impossible",     # proof: with every known action allowed, none of them lead from here to the goal
    "blocked",        # every way left needs a step that was refused, or kept failing, in this same situation
    "out_of_search",  # no plan found within the search limit; there may be one
    "out_of_steps",   # the step or replanning limit was reached; there may be a way
    "unverified",     # the state could not be read, so nothing further was attempted
)


MAX_ATTEMPTS = 4  # tries of one step in one situation, when it may pass later and there is no other way

MAX_REFUSALS = 2  # refusals of one step, in different situations, before it is given up for good
MAX_PART_REFUSALS = 4  # refusals of one object in one role (a closed depot), with no success since
MAX_PART_FAILURES = 8  # the same for failures of any sort, so an outage cannot be circled for ever


class _Failures:
    """Which steps failed, and in what situation."""

    def __init__(self) -> None:
        self.may_pass: set[Fact] = set()  # failed steps that did nothing and were not refused outright
        self.context: dict[Fact, frozenset] = {}  # failed step -> the facts about its objects at the time
        self.no_effect: dict[Fact, int] = {}
        self.refused: dict[Fact, int] = {}
        self.refused_parts: dict[tuple[str, int, str], int] = {}
        self.failed_parts: dict[tuple[str, int, str], int] = {}
        self.worked: set[tuple[str, int, str]] = set()
        self.retryable = False

    @staticmethod
    def about(step: Fact, state: frozenset) -> frozenset:
        return frozenset(f for f in state if set(f[1:]) & set(step[1:]))

    @staticmethod
    def parts(step: Fact) -> set[tuple[str, int, str]]:
        return {(step[0], i, obj) for i, obj in enumerate(step[1:])}

    def success(self, step: Fact) -> None:
        self.context.pop(step, None)
        self.no_effect.pop(step, None)
        self.refused.pop(step, None)
        self.worked |= self.parts(step)
        for part in self.parts(step):
            self.refused_parts.pop(part, None)
            self.failed_parts.pop(part, None)

    def failure(self, step: Fact, state: frozenset, outcome: dict[str, Any]) -> None:
        self.no_effect[step] = self.no_effect.get(step, 0) + 1
        for part in self.parts(step):
            self.failed_parts[part] = self.failed_parts.get(part, 0) + 1
        # A reported failure has used up its safe retries. Otherwise the state has shown that nothing (or not
        # everything) happened, so one repeat is safe before the step is given up.
        repeatable = outcome.get("repeatable", True)
        if outcome["status"] == "failed" or not repeatable or self.no_effect[step] > 1:
            self.context[step] = self.about(step, state)
            self.worked -= self.parts(step)
            passing = (outcome["status"] != "failed" or bool(outcome.get("retryable"))) and repeatable
            (self.may_pass.add if passing else self.may_pass.discard)(step)
            self.retryable = passing
            if not passing:
                self.refused[step] = self.refused.get(step, 0) + 1
                for part in self.parts(step):
                    self.refused_parts[part] = self.refused_parts.get(part, 0) + 1

    def given_up(self, step: Fact) -> bool:
        """Failed so often, in different situations, that a change of situation is no reason to try again."""
        return (self.refused.get(step, 0) >= MAX_REFUSALS or self.no_effect.get(step, 0) >= MAX_ATTEMPTS
                or any(self.refused_parts.get(p, 0) >= MAX_PART_REFUSALS
                       or self.failed_parts.get(p, 0) >= MAX_PART_FAILURES for p in self.parts(step)))

    def suspects(self) -> set[tuple[str, int, str]]:
        """An object that failed in two different steps in the same role and has not worked since, such as a truck
        that will not drive anywhere."""
        counts: dict[tuple[str, int, str], int] = {}
        for step in self.context:
            for part in self.parts(step):
                counts[part] = counts.get(part, 0) + 1
        return {p for p, n in counts.items() if n > 1 and p not in self.worked}

    def filters(self, state: frozenset) -> list[Callable[[Fact], bool]]:
        """What to avoid when planning, strictest first."""
        if not self.context:
            return [lambda step: False]
        suspects = self.suspects()
        same = {s for s, facts in self.context.items() if self.about(s, state) == facts or self.given_up(s)}
        out = [lambda step: step in self.context]
        if suspects:
            out.insert(0, lambda step: step in self.context or bool(self.parts(step) & suspects))
        if same != set(self.context):
            out.append(lambda step: step in same or self.given_up(step))
        spent = {s for s in same if s not in self.may_pass or self.no_effect[s] >= MAX_ATTEMPTS}
        if spent != same:  # last resort: the state shows the step did nothing, so trying again is safe
            out.append(lambda step: step in spent or self.given_up(step))
        return out


def _still_works(plan: list[Fact], rules: dict[Fact, Action], state: frozenset, goal: frozenset) -> bool:
    for step in plan:
        _, pre, adds, dels = rules[step]
        if not pre <= state:
            return False
        state = (state - dels) | adds
    return goal <= state


def _plan(actions: list[Action], state: frozenset, goal: frozenset, failures: _Failures,
          node_limit: int) -> dict[str, Any]:
    """A plan around past failures, or the reason there is none."""
    limited = False
    for avoid in failures.filters(state):
        found = solve_grounded([a for a in actions if not avoid(a[0])], state, goal, node_limit)
        if "plan" in found:
            return found
        limited |= found["error"] == "search_exhausted"
    if limited:
        return {"status": "out_of_search"}
    if not failures.context:
        return {"status": "impossible"}
    error = solve_grounded(actions, state, goal, node_limit).get("error")
    return {"status": {None: "blocked", "no_plan_in_model": "impossible"}.get(error, "out_of_search")}


def carry_out(goal: Iterable[Fact] | Callable[[], Iterable[Fact]], read_state: Callable[[], Iterable[Fact] | None],
              act: Callable[[Fact], dict[str, Any]], actions: Iterable[Action], *, max_steps: int = 200,
              max_plans: int = 50, node_limit: int = 5_000) -> dict[str, Any]:
    """Plan, act, check and replan until the goal holds or there is a reason to stop (see ``STATUSES``).

    Returns ``status``, ``missing`` (goal facts not reached), ``log`` (one row per step taken), ``plans`` (how many
    were made), ``failed_steps``, and ``retryable`` (the last failure may pass if tried again later)."""
    actions = [(tuple(s), frozenset(p), frozenset(a), frozenset(d)) for s, p, a, d in actions]
    rules = {a[0]: a for a in actions}
    failures = _Failures()
    log: list[dict[str, Any]] = []
    plan: list[Fact] = []
    plans = 0

    def read() -> frozenset | None:
        for _ in range(2):  # reading changes nothing, so one more try is safe
            facts = read_state()
            if facts is not None:
                return frozenset(tuple(f) for f in facts)
        return None

    def result(status: str, wanted: frozenset, state: frozenset | None) -> dict[str, Any]:
        missing = sorted(wanted - state) if state is not None else sorted(wanted)
        return {"status": status, "missing": missing, "log": log, "plans": plans,
                "failed_steps": sorted(failures.context), "retryable": status == "blocked" and failures.retryable}

    state = read()
    while True:
        wanted = frozenset(tuple(f) for f in (goal() if callable(goal) else goal))
        if state is None:
            return result("unverified", wanted, None)
        if wanted <= state:
            return result("done", wanted, state)
        if len(log) >= max_steps:
            return result("out_of_steps", wanted, state)
        if not plan or not _still_works(plan, rules, state, wanted):
            if plans >= max_plans:
                return result("out_of_steps", wanted, state)
            plans += 1
            found = _plan(actions, state, wanted, failures, node_limit)
            if "plan" not in found:
                return result(found["status"], wanted, state)
            plan = found["plan"]
        step, plan = plan[0], plan[1:]
        outcome = act(step)
        if outcome.get("status") not in ("done", "failed", "unknown"):
            raise ValueError(f"act returned no usable status for {step}: {outcome!r}")
        before, state = state, read()
        _, _, adds, dels = rules[step]
        worked = state is not None and adds <= state and not (dels - adds) & state
        log.append({"step": list(step), "reported": outcome["status"], "worked": worked if state is not None else None,
                    **({"reason": outcome["reason"]} if outcome.get("reason") else {})})
        if worked:
            failures.success(step)
        elif state is not None:
            failures.failure(step, before, outcome)
            plan = []

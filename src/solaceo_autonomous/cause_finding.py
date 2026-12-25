"""Find out which of many changes broke something, with procedures that were learned elsewhere.

Something worked, many things were changed at once, and now it does not work: lines of a program, rows of a sheet, parameters of a
simulation. The agent may put any of the changes back in a disposable copy and look again, but only so many times.

    evidence -> planner -> a procedure chooses the next trial -> evidence -> ...

* **What a procedure is.** A small program from ``skill_language`` that is given the suspects and says which of them to put back next, kept in
  ``skill_library`` like every other skill, with what has to hold before it is used, what is checked, and when to stop (``Procedure``).
  It knows nothing about lines, rows or parameters, so it can be tried on another kind of work.
* **What is the same with and without one.** What a trial says about the suspects (``isolate``), the checks and the budget. Without a procedure
  the agent puts back one change at a time.
* **How the planner uses it.** ``repair`` gives ``plan_execution.carry_out`` one action per procedure, and its own way. If a procedure fails, the
  planner goes around it with what is left of the budget. The state is worked out from the trials alone, so a procedure cannot claim success.
* **How it is learned.** ``rehearse`` goes through all short programs on problems that were already solved the slow way, on paper.
  ``learn`` tries the best ones on other solved work for real, and keeps one only if it needed fewer trials than the slow way.

After an interruption the finished trials are read back and nothing is tried twice. Every trial changes the copy, so it needs an approval
(``permissions``) like any other change. No model. Trial and limits: docs/reports/skill-transfer-20261224.
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from itertools import product
from pathlib import Path
from random import Random
from statistics import mean
from typing import Any

from . import grounded_memory as gm
from . import skill_library
from .plan_execution import Action, Fact, carry_out
from .skill_language import (
    MAX_LIST,
    PRIMITIVES,
    Expr,
    SkillRuntimeError,
    evaluate,
    size,
)
from .tool_reliability import Tool, ToolRunner

Undone = frozenset[int]  # the positions of the changes that are put back
Choose = Callable[[tuple[int, ...]], Iterable[int]]
ONE_BY_ONE: Expr = ("take", ("int", 1), ("x",))

BEFORE = ("it works with every change put back", "it fails with all changes", f"there are 2 to {MAX_LIST} changes")
CHECKS = ("it works with only these put back", "it fails as soon as one of these is left as it was changed")
STOPS = ("the program names no suspect, all of them, or something else", "the budget is used up", "a trial is not allowed or gives no answer")


class Stuck(Exception):
    """A procedure cannot go on. The reason is one of its stop conditions."""


# --------------------------------------------------------------------------- what the trials say
def isolate(n: int, works: Callable[[Undone], bool], choose: Choose) -> Undone:
    """The fewest changes that have to be put back: none of them can be left out. ``works`` makes a trial, or remembers one.

    Expects that it works with all put back and fails with none. Suspects are narrowed down until one is left; that one is needed. Then the
    search goes on among the rest, until those found are enough. In the end each of them is checked, because changes can hide each other."""
    enough: Undone = frozenset(range(n))  # it works with these put back
    needed: Undone = frozenset()
    while True:
        while enough != needed:
            if works(needed):
                enough = needed
                break
            suspects, also = enough - needed, needed  # it works with ``also`` and all suspects put back, and fails with ``also`` alone
            while len(suspects) > 1:
                part = _part(choose, suspects)
                if works(also | part):
                    suspects = part
                else:
                    also, suspects = also | part, suspects - part
            needed, enough = needed | suspects, also | suspects
        spare = next((k for k in sorted(needed) if works(needed - {k})), None)
        if spare is None:
            return needed
        enough, needed = needed - {spare}, frozenset()


def _part(choose: Choose, suspects: Undone) -> Undone:
    try:
        part = frozenset(choose(tuple(sorted(suspects))))
    except (SkillRuntimeError, OverflowError, MemoryError) as exc:
        raise Stuck(f"the program failed: {exc}") from None
    if not part or not part < suspects:
        raise Stuck(STOPS[0])
    return part


def program(expr: Expr) -> Choose:
    return lambda suspects: evaluate(expr, suspects)


# ----------------------------------------------------------------------------------- procedures
@dataclass(frozen=True)
class Procedure:
    """A saved way to choose trials. The program itself is a skill in the library, under ``skill``."""

    skill: str
    learned_in: str  # the kind of work it comes from
    evidence: Mapping[str, Any] = field(default_factory=dict)  # how it did there, next to one change at a time
    before: tuple[str, ...] = BEFORE
    checks: tuple[str, ...] = CHECKS
    stops: tuple[str, ...] = STOPS


@dataclass
class Skills:
    """The procedures at hand and the library that holds their programs."""

    library: skill_library.Library = field(default_factory=skill_library.Library)
    procedures: list[Procedure] = field(default_factory=list)

    def program(self, procedure: Procedure) -> Expr:
        return skill_library._own_program(self.library.skills[procedure.skill])


def keep(skills: Skills, expr: Expr, learned_in: str, suspects: Iterable[tuple[int, ...]], evidence: Mapping[str, Any]) -> Procedure:
    """Put a program into the library, with what it answered for some ``suspects`` as the examples that are checked at every loading."""
    examples = [(s, tuple(evaluate(expr, s))) for s in suspects]
    skill_library.learn(skills.library, {f"cause-finding/{learned_in}": (expr, examples)})
    skill = next(s for s in skills.library.of_kind("solution") if skill_library._own_program(s) == expr)
    made = Procedure(skill.name, learned_in, dict(evidence))
    skills.procedures.append(made)
    return made


TOPIC = "skill/procedure/"


def save(skills: Skills, path: Path) -> None:
    skill_library.save(skills.library, path)
    for p in skills.procedures:
        text = json.dumps(asdict(p), sort_keys=True)
        gm.record_memory(kind="skill", topic_key=f"{TOPIC}{p.learned_in}", claim=text, confidence=1.0, provenance=f"cause-finding:sha256:{_digest(text)}",
                         memory_path=path)


def load(path: Path) -> tuple[Skills, list[str]]:
    """Every procedure whose program still gives its saved answers. Also returns what was refused."""
    library, refused = skill_library.load(path)
    skills = Skills(library)
    for e in gm.retrieve_memories("", kinds={"skill"}, active_only=True, limit=100_000, memory_path=path)["entries"]:
        topic = str(e.get("topic_key", ""))
        if not topic.startswith(TOPIC):
            continue
        try:
            said: dict[str, Any] = {k: tuple(v) if isinstance(v, list) else v for k, v in json.loads(e["claim"]).items()}
            made = Procedure(**said)
            if e.get("provenance") != f"cause-finding:sha256:{_digest(e['claim'])}" or made.skill not in library.skills:
                raise ValueError("it is not what was saved")
            if (made.before, made.checks, made.stops) != (BEFORE, CHECKS, STOPS):
                raise ValueError("its conditions are not the ones that are kept to here")
            skills.procedures.append(made)
        except (ValueError, TypeError, KeyError):
            refused.append(topic)
    return skills, refused


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# -------------------------------------------------------------------------------------- learning
def programs(longest: int = 6, numbers: Iterable[int] = range(5)) -> list[Expr]:
    """All short programs that name some suspects but not all, for 2 up to 64 of them. Of those that always say the same, the shortest."""
    probes = [tuple(range(n)) for n in (2, 3, 5, 8, 13, MAX_LIST)] + [(1, 4, 6, 7, 11, 18), (3, 9, 10, 33, 40, 41, 60)]
    values = (0, 1, 2, 3, 5, 8, 10, 21, 33, 63)

    def behaviour(ret: str, results: tuple[Any, ...]) -> Any:
        if ret in "FPH":
            return tuple(_or_none(f, v) for f in results for v in values)
        return tuple(_or_none(f, a, b) for f in results for a, b in ((7, 3), (2, 5), (0, 4), (6, 6))) if ret == "G" else results

    bank: dict[tuple[str, int], list[tuple[Expr, tuple[Any, ...]]]] = defaultdict(list)
    seen: set[Any] = set()

    def add(ret: str, cost: int, expr: Expr, results: tuple[Any, ...]) -> None:
        key = ret, behaviour(ret, results)
        if key not in seen:
            seen.add(key)
            bank[ret, cost].append((expr, results))

    add("L", 1, ("x",), tuple(probes))
    for k in numbers:
        add("I", 1, ("int", k), (k,) * len(probes))
    for cost in range(1, longest + 1):
        for op in PRIMITIVES.values():
            if not op.args:
                if cost == 1:
                    add(op.ret, 1, (op.name,), tuple(op.fn() for _ in probes))
                continue
            for split in skill_library._splits(cost - 1, len(op.args)) if cost > len(op.args) else ():
                for parts in product(*(bank[t, c] for t, c in zip(op.args, split, strict=True))):
                    try:
                        results = tuple(map(op.fn, *(p[1] for p in parts)))
                    except (SkillRuntimeError, OverflowError):
                        continue
                    add(op.ret, cost, (op.name, *(p[0] for p in parts)), results)
    named: dict[tuple[Undone, ...], Expr] = {}  # the order in which the suspects are named makes no difference
    for cost in range(1, longest + 1):
        for expr, results in bank["L", cost]:
            if all(r and set(r) < set(p) for r, p in zip(results, probes, strict=True)):
                named.setdefault(tuple(map(frozenset, results)), expr)
    return list(named.values())


def _or_none(f: Callable[..., Any], *args: int) -> Any:
    try:
        return f(*args)
    except (SkillRuntimeError, OverflowError):
        return None


Solved = tuple[int, Undone]  # how many changes there were, and which of them were to blame


def trials_needed(solved: Solved, choose: Choose, most: int = 200) -> int:
    """On paper: how many trials it takes if it works exactly when all that is to blame is put back. ``most`` if it gets stuck."""
    n, blame = solved
    made: set[Undone] = {frozenset(), frozenset(range(n))}

    def works(undone: Undone) -> bool:
        made.add(undone)
        if len(made) > most:
            raise Stuck(STOPS[1])
        return blame <= undone

    try:
        isolate(n, works, choose)
    except Stuck:
        return most
    return len(made)


def rehearse(solved: Sequence[Solved], best: int = 5, candidates: Sequence[Expr] | None = None, elsewhere: int = 10) -> list[tuple[float, Expr]]:
    """The programs that would have needed the fewest trials, on average, on what is already solved.

    A few solved problems say little about where the cause sits, so each is gone through ``elsewhere`` more times with as many to blame in other places."""
    rng = Random(0)
    solved = [*solved, *((n, frozenset(rng.sample(range(n), len(blame)))) for n, blame in solved for _ in range(elsewhere))]
    scored = [(mean(trials_needed(s, program(e)) for s in solved), size(e), repr(e), e) for e in (candidates or programs())]
    return [(cost, e) for cost, _, _, e in sorted(scored)[:best]]


def learn(skills: Skills, learned_in: str, solved: Sequence[Solved], measure: Callable[[Choose], float], best: int = 5) -> Procedure | None:
    """``measure`` does other work of the same kind for real with a program and gives the average number of trials."""
    slow = measure(program(ONE_BY_ONE))
    real = [(measure(program(e)), paper, e) for paper, e in rehearse(solved, best)]
    cost, paper, expr = min(real, key=lambda r: r[0])
    if cost >= slow:
        return None
    suspects = [tuple(range(n)) for n in dict.fromkeys(n for n, _ in solved)][:4]
    return keep(skills, expr, learned_in, suspects, {"solved_before": len(solved), "trials_on_paper": round(paper, 2), "trials": round(cost, 2),
                                                    "trials_one_by_one": round(slow, 2)})


# ---------------------------------------------------------------------------- the planner at work
WORKED, FAILS, FOUND, REPAIRED = ("worked", "before"), ("fails", "now"), ("found", "cause"), ("repaired", "copy")
NONE: frozenset[Fact] = frozenset()


@dataclass
class Repair:
    status: str  # done, or ask
    reason: str
    blame: tuple[str, ...] = ()  # the changes that have to be put back
    trials: int = 0
    used: list[str] = field(default_factory=list)  # which ways were taken, in order


def tool(make_trial: Callable[[list[str]], bool], read: Callable[[], dict[str, Any]]) -> list[Tool]:
    """The two tools that ``repair`` works with. ``read`` gives {"trials": [{"undone": [...], "works": bool}], "now": [...]}, oldest first."""
    def try_without(undone: list[str]) -> dict[str, Any]:
        return {"works": make_trial(undone)}

    def shows(before: Any, after: Any, args: Mapping[str, Any]) -> bool:
        return after["now"] == args["undone"] and len(after["trials"]) > len(before["trials"])

    return [Tool("read_trials", read, read_only=True, returns=("trials", "now")),
            Tool("try_without", try_without, parameters={"properties": {"undone": {"type": "array", "items": {"type": "string"}}}, "required": ["undone"]},
                 returns=("works",), idempotent=True, read_back=("read_trials", {}), applied=shows)]


def repair(changes: Sequence[str], tools: ToolRunner, skills: Skills | None = None, budget: int = 30) -> Repair:
    """Find the changes that are to blame, and leave the copy with only those put back. At most ``budget`` trials, earlier runs included."""
    skills = skills or Skills()
    out = Repair("ask", "")
    every: Undone = frozenset(range(len(changes)))
    place = {c: i for i, c in enumerate(changes)}
    if len(place) != len(changes) or not 2 <= len(changes) <= MAX_LIST:
        return Repair("ask", f"I need 2 to {MAX_LIST} changes with different names")
    trials: dict[Undone, bool] = {}
    why: list[str] = []

    def read() -> Undone:
        got = tools.run("read_trials", {})
        if got.status != "done":
            raise Stuck(f"the trials cannot be read: {got.reason}")
        for t in got.value["trials"]:
            undone = frozenset(place[c] for c in t["undone"])
            if trials.setdefault(undone, t["works"]) != t["works"]:
                raise Stuck("the same trial gave two different answers")
        out.trials = len(got.value["trials"])
        return frozenset(place[c] for c in got.value["now"])

    def make(undone: Undone) -> None:
        if out.trials >= budget:
            raise Stuck(STOPS[1])
        got = tools.run("try_without", {"undone": [changes[i] for i in sorted(undone)]})
        if got.status != "done":
            raise Stuck(got.reason)
        read()

    def works(undone: Undone) -> bool:
        if undone not in trials:
            make(undone)
        return trials[undone]

    def blame() -> Undone | None:
        """What the trials prove, whoever chose them."""
        proven = [u for u, ok in trials.items() if ok and u and all(trials.get(u - {k}) is False for k in u)]
        return min(proven, key=lambda u: (len(u), sorted(u)), default=None)

    def state() -> frozenset[Fact] | None:
        try:
            now = read()
        except Stuck as stop:
            why.append(str(stop))
            return None
        found = blame()
        return frozenset(f for f, so in ((WORKED, trials.get(every)), (FAILS, trials.get(frozenset()) is False), (FOUND, found is not None),
                                         (REPAIRED, found is not None and now == found)) if so)

    ways: dict[Fact, Choose] = {("use", p.skill): program(skills.program(p)) for p in skills.procedures}
    ways["go", "one_by_one"] = program(ONE_BY_ONE)

    def act(step: Fact) -> dict[str, Any]:
        try:
            if step == ("look", "before"):
                works(every)
            elif step == ("look", "now"):
                works(frozenset())
            elif step in ways:
                out.used.append(step[1])
                isolate(len(changes), works, ways[step])
            else:
                make(blame() or frozenset())
        except Stuck as stop:
            why.append(str(stop))
            return {"status": "failed", "reason": str(stop), "retryable": False}
        return {"status": "done"}

    looked = frozenset({WORKED, FAILS})
    actions: list[Action] = [(("look", "before"), NONE, frozenset({WORKED}), NONE), (("look", "now"), NONE, frozenset({FAILS}), NONE),
                             *((way, looked, frozenset({FOUND}), NONE) for way in ways),
                             (("put", "back"), frozenset({FOUND}), frozenset({REPAIRED}), NONE)]
    # The plans with a procedure come first: its own way is only offered once each procedure has failed
    ended: dict[str, Any] = {}
    for given in ([a for a in actions if a[0] != ("go", "one_by_one")], actions) if skills.procedures else (actions,):
        ended = carry_out({REPAIRED}, state, act, given)
        if ended["status"] in ("done", "unverified") or out.trials >= budget:
            break
    if ended["status"] == "done":
        out.status, out.reason = "done", "the trials show it"
        out.blame = tuple(changes[i] for i in sorted(blame() or ()))
    else:
        out.reason = why[-1] if why else "it did not work before the changes either, or it does not fail with them"
    return out

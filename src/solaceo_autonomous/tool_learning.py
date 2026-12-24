"""Learn on a disposable copy how an unfamiliar tool behaves, then plan with what was learned.

``world_learner`` learns the rules of made-up worlds, in which an action only changes what it names. Real tools do more: deleting a
project takes its tasks along, a new owner replaces the old one, a group cannot go while someone is in it. This module carries the learner
over to them. It gets a copy that may be broken (a ``world_learner.World``): the objects and their kinds, the facts that hold now, and the
calls with the kind of every argument. No descriptions, no model.

* **Predict, then compare.** Before every call ``Tool.attempt`` writes down whether the call will be accepted and what will change, and
  afterwards whether that was right. A wrong prediction is what there is to learn from.
* **The simplest rule that fits.** A rule says what has to hold, what must not, what is added and what goes. ``*`` in a rule means "any
  object": ("in", "*", 0) as a deletion empties argument 0, as a forbidden condition it wants it empty. Of all rules that explain every
  attempt so far the shortest is used. It can be wrong, and then the next surprise corrects it.
* **Try what the possible rules disagree about.** ``explore`` works out several rules that fit equally well and makes the calls that tell
  them apart, going to another situation first if there is none here.
* **Plan with the planner there is.** ``steps`` writes the rules as actions for ``plan_execution.carry_out``; ``for_agent`` hands them to the
  joined agent, which does the work on the real thing, with approvals, a journal and a stop at the first surprise.

What a tool does only sometimes, or to things that the call does not name and that are not linked to what it names, is not planned with.
It is listed in ``Tool.uncertain``. The learned rules are guesses about the copy. They approve nothing: on anything but a
copy every call still needs a person's approval (``permissions``).
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from itertools import product
from random import Random
from typing import Any

from .joined_agent import Site
from .plan_execution import Action, carry_out
from .tool_reliability import Tool as RunnerTool
from .world_learner import DIFFERENT, KIND, Atom, Facts, Lifted, Rule, Step, World

EVERY = "*"       # any object
NOT = "not:"      # ("not:in", "a", "b"): it is not so. Planners here only know facts that hold
WITNESS = "|"     # in a planned step: what follows are not arguments, but the objects that stand for a rule's "*"
RIVALS = 6        # how many different rules that fit are compared


# ------------------------------------------------------------------------------- facts as rules see them
def patterns(atom: Atom, args: tuple[str, ...]) -> set[Lifted]:
    """The ways to say a fact with argument positions and "any object". Without an argument in it, only the widest."""
    where = [[*(i for i, a in enumerate(args) if a == obj), EVERY] for obj in atom[1:]]
    named = {(atom[0], *combo) for combo in product(*where) if any(c != EVERY for c in combo)}
    return named or {(atom[0], *(EVERY for _ in atom[1:]))}


def matches(literal: Lifted, args: tuple[str, ...], atom: Atom) -> bool:
    return literal[0] == atom[0] and len(literal) == len(atom) and all(
        i == EVERY or args[i] == obj for i, obj in zip(literal[1:], atom[1:], strict=True))


def _seen(facts: Facts, args: tuple[str, ...]) -> frozenset[Lifted]:
    """All that can be said about the arguments of a call. If it has none: what there is at all."""
    near = {a for o in args for a in facts.by_object.get(o, ())} if args else set(facts.atoms)
    found = {p for a in near | set(facts.plain) if not a[0].startswith(KIND) for p in patterns(a, args)}
    return frozenset(found | {(DIFFERENT, i, j) for j in range(len(args)) for i in range(j) if args[i] != args[j]})


def _real(atoms: Iterable[Atom]) -> frozenset[Atom]:
    return frozenset(a for a in atoms if not a[0].startswith(KIND))


# --------------------------------------------------------------------------------------- one call
@dataclass(frozen=True)
class Try:
    args: tuple[str, ...]
    seen: frozenset[Lifted]
    after: frozenset[Atom] = frozenset()  # only facts about something the call touched or changed
    gained: frozenset[Atom] = frozenset()
    lost: frozenset[Atom] = frozenset()


def _cover[T](todo: set[T], options: Mapping[Lifted, set[T]], weigh: Callable[[Lifted], float]) -> tuple[list[Lifted], set[T]]:
    """A short list of options that together explain everything in ``todo``, and what none of them explains."""
    todo, chosen = set(todo), list[Lifted]()
    weights = {o: weigh(o) for o in sorted(options, key=repr)}  # sorted: the same choices in every process
    while todo:
        best = max(options, key=lambda o: (len(options[o] & todo) * weights[o], repr(o)), default=None)
        if best is None or not options[best] & todo:
            break
        chosen.append(best)
        todo -= options[best]
    return chosen, todo


class Call:
    """What is known about one kind of call."""

    def __init__(self, signature: tuple[str, ...]) -> None:
        self.signature = signature
        self.worked: list[Try] = []
        self.refused: list[Try] = []
        self.once: set[Lifted] = set()  # held in some accepted call, so it does not stop one
        self.version = 0

    def add(self, ok: bool, one: Try) -> None:
        self.version += 1
        if not ok:
            if all(t.seen != one.seen for t in self.refused):
                self.refused.append(one)
            return
        self.once |= one.seen
        self.worked.append(one)

    def rule(self, jitter: Random | None = None) -> tuple[Rule, frozenset[str]]:
        """The simplest rule that fits, and the predicates it cannot account for. ``jitter``: another one that fits about as well.

        Some tools say yes and do nothing where there is nothing to do. If one rule cannot hold both, those calls count as refused:
        for a plan it comes to the same."""
        rule, odd = self._rule(self.worked, self.refused, jitter)
        did = [t for t in self.worked if t.gained or t.lost]
        if odd and 0 < len(did) < len(self.worked):
            other, still_odd = self._rule(did, self.refused + [t for t in self.worked if not (t.gained or t.lost)], jitter)
            if len(still_odd) < len(odd):
                return other, still_odd
        return rule, odd

    def _rule(self, worked: list[Try], refused: list[Try], jitter: Random | None) -> tuple[Rule, frozenset[str]]:
        always = frozenset.intersection(*(t.seen for t in worked))
        once = frozenset().union(*(t.seen for t in worked))

        def weigh(bias: Callable[[Lifted], float]) -> Callable[[Lifted], float]:
            return (lambda o: bias(o) * jitter.uniform(0.4, 1.6)) if jitter else bias

        # What has to hold: for every refusal, something that has always held and was missing, or something never seen before that was there.
        options: dict[Lifted, set[int]] = {c: {i for i, t in enumerate(refused) if c not in t.seen} for c in always}
        for i, t in enumerate(refused):
            for c in t.seen - once:
                if c[0] != DIFFERENT:
                    options.setdefault(c, set()).add(i)
        chosen, _ = _cover(set(range(len(refused))), options, weigh(
            lambda o: (0.55 if o[0] == DIFFERENT else 1.0) * 0.7 ** sum(x == EVERY for x in o[1:]) * (1.0 if o in always else 0.9)))
        needs = frozenset(c for c in chosen if c in always)
        forbids = frozenset(chosen) - needs

        # What is added: something that was there after every accepted call.
        gained = {(i, a) for i, t in enumerate(worked) for a in t.gained}
        ways: dict[Lifted, set[Any]] = {}
        for i, a in gained:
            for p in patterns(a, worked[i].args):
                if EVERY not in p and p not in ways and all((p[0], *(t.args[k] for k in p[1:])) in t.after for t in worked):
                    ways[p] = {(j, b) for j, b in gained if matches(p, worked[j].args, b)}
        adds, odd_adds = _cover(gained, ways, weigh(lambda o: 1.0))

        # What goes: something of which nothing was left after any accepted call, apart from what that call added.
        lost = {(i, a) for i, t in enumerate(worked) for a in t.lost}
        ways = {}
        for i, a in lost:
            for p in patterns(a, worked[i].args):
                if p not in ways and not any(matches(p, t.args, b) and not any(matches(e, t.args, b) for e in adds) for t in worked for b in t.after):
                    ways[p] = {(j, b) for j, b in lost if matches(p, worked[j].args, b)}
        deletes, odd_deletes = _cover(lost, ways, weigh(lambda o: 0.9 ** sum(x == EVERY for x in o[1:])))
        odd = frozenset(atom[0] for _, atom in odd_adds | odd_deletes)
        kinds = frozenset((KIND + k, i) for i, k in enumerate(self.signature))
        return Rule(len(self.signature), needs | kinds, forbids, frozenset(adds), frozenset(deletes)), odd


# ------------------------------------------------------------------------------------- predictions
def allowed(rule: Rule, seen: frozenset[Lifted]) -> bool:
    return all(c in seen for c in rule.needs if not c[0].startswith(KIND)) and not rule.forbids & seen


def outcome(rule: Rule, args: tuple[str, ...], atoms: frozenset[Atom]) -> frozenset[Atom]:
    """The facts after an accepted call."""
    left = {a for a in atoms if not any(matches(d, args, a) for d in rule.deletes)} if rule.deletes else set(atoms)
    return frozenset(left | {(e[0], *(args[i] for i in e[1:])) for e in rule.adds})


@dataclass
class Guess:
    step: Step
    accepted: bool  # predicted
    after: frozenset[Atom]  # predicted
    was_accepted: bool | None = None
    right: bool | None = None  # exactly the predicted facts hold afterwards


@dataclass
class Tool:
    """All that was learned about one tool. It holds for other objects and other copies of it."""

    actions: Mapping[str, tuple[str, ...]]
    calls: dict[str, Call] = field(default_factory=dict)
    guesses: list[Guess] = field(default_factory=list)
    _memo: dict[str, tuple[int, dict[int, Rule]]] = field(default_factory=dict)  # call -> rules at a version

    def __post_init__(self) -> None:
        self.calls = {n: Call(tuple(k)) for n, k in sorted(self.actions.items())}

    def rules(self, rival: int = 0) -> dict[str, Rule]:
        """The rules of the calls that have worked at least once. ``rival`` > 0: another set that fits about as well."""
        out = {}
        for name, call in self.calls.items():
            if call.worked:
                version, rules = self._memo.get(name, (0, {}))
                if version != call.version:
                    rules = {}
                    self._memo[name] = call.version, rules
                if rival not in rules:
                    rules[rival] = call.rule(Random(f"{name}{rival}") if rival else None)[0]
                out[name] = rules[rival]
        return out

    @property
    def uncertain(self) -> dict[str, frozenset[str]]:
        """Call -> the predicates that it changes in a way no rule here can say."""
        return {n: odd for n, c in self.calls.items() if c.worked and (odd := c.rule()[1])}

    def predict(self, step: Step, atoms: frozenset[Atom]) -> Guess:
        """A call that has never worked is expected to be refused."""
        rule = self.rules().get(step[0])
        if rule is None or not allowed(rule, _seen(Facts(atoms), step[1])):
            return Guess(step, False, atoms)
        return Guess(step, True, outcome(rule, step[1], atoms))

    def attempt(self, copy: World, step: Step) -> bool:
        """Predict, make the call, compare and learn. Only what the state shows counts, not what the call reports."""
        before = copy.state()
        guess = self.predict(step, before)
        said = copy.step(*step)
        after = copy.state()
        guess.was_accepted = said or after != before  # "refused" and yet changed: then it did something
        guess.right = guess.after == after
        self.guesses.append(guess)
        self.observe(step, before, guess.was_accepted, after)
        return said

    def observe(self, step: Step, before: frozenset[Atom], ok: bool, after: frozenset[Atom]) -> None:
        name, args = step
        gained, lost = _real(after - before), _real(before - after)
        self.calls[name].add(ok, Try(args, _seen(Facts(before), args), _real(after) if ok else frozenset(), gained, lost))


# --------------------------------------------------------------------------------------- experiments
def _by_kind(atoms: Iterable[Atom]) -> dict[str, list[str]]:
    kinds: dict[str, list[str]] = {}
    for a in sorted(atoms):
        if a[0].startswith(KIND):
            kinds.setdefault(a[0][len(KIND):], []).append(a[1])
    return kinds


def every_call(actions: Mapping[str, tuple[str, ...]], atoms: Iterable[Atom]) -> list[Step]:
    kinds = _by_kind(atoms)
    return [(n, args) for n, sig in sorted(actions.items()) for args in product(*(kinds.get(k, ()) for k in sig))]


class Explorer:
    """Chooses the experiments. ``active=False`` makes random calls instead, as a comparison."""

    def __init__(self, tool: Tool, rng: Random, *, active: bool = True) -> None:
        self.tool, self.rng, self.active = tool, rng, active
        self.path: list[Step] = []
        self.made: Counter[Any] = Counter()  # (call, what was seen) -> how often tried

    def run(self, copy: World, budget: int) -> None:
        """Make ``budget`` calls; going back to the beginning counts as one."""
        self.path = []
        self.lately: Counter[frozenset[Atom]] = Counter()
        for _ in range(budget):
            state = copy.state()
            step = self.choose(state)
            if step is None:
                copy.reset()
                self.lately.clear()
                continue
            self.made[step[0], _seen(Facts(state), step[1])] += 1
            self.lately[state] += 1
            guess = self.tool.predict(step, state)
            self.tool.attempt(copy, step)
            if self.path and copy.state() != guess.after:
                self.path = []

    def choose(self, state: frozenset[Atom]) -> Step | None:
        calls = every_call(self.tool.actions, state)
        if not self.active:
            return self.rng.choice(calls)
        if self.path:
            return self.path.pop(0)
        value, step = self.best(state, calls)
        if value >= 1.0:
            return step
        far, path = self.look_ahead(state)
        if far > value and path:
            self.path = path[1:]
            return path[0]
        if value > 0:
            return step
        return None if self.rng.random() < 0.1 else self.wander(state, calls)

    def best(self, state: frozenset[Atom], calls: list[Step]) -> tuple[float, Step]:
        facts = Facts(state)
        rivals = [self.tool.rules(k) for k in range(RIVALS)]
        scored = [(self.value(step, facts, rivals) + 0.05 * self.rng.random(), step) for step in calls]
        value, step = max(scored, key=lambda s: s[0])
        return (value if value > 0.05 else 0.0), step

    def value(self, step: Step, facts: Facts, rivals: list[dict[str, Rule]]) -> float:
        """How much there is to learn from this call, here."""
        name, args = step
        call, seen = self.tool.calls[name], _seen(facts, args)
        again = 0.3 ** self.made[name, seen]
        if not call.worked:
            if any(seen <= t.seen for t in call.refused):
                return 0.1 * again
            tried = len(call.refused)
            return (1.5 + 0.1 * len(seen)) * again / (1 + 0.15 * tried)
        said = Counter(outcome(r[name], args, facts.atoms) if allowed(r[name], seen) else None for r in rivals)
        split = 1 - max(said.values()) / len(rivals)
        # Something about the arguments that no accepted call has had yet: it may matter, or go along
        new = len({c[0] for c in seen - call.once if c[0] != DIFFERENT}) if None not in said or len(said) > 1 else 0
        return (3 * split + 0.6 * min(new, 2)) * again

    def look_ahead(self, state: frozenset[Atom], walks: int = 12, depth: int = 5) -> tuple[float, list[Step]]:
        """Imagine short walks with the rules known so far, and find the one that ends at the best experiment."""
        rules = self.tool.rules()
        best: tuple[float, list[Step]] = (0.0, [])
        for _ in range(walks):
            here, path = state, []
            for d in range(1, depth + 1):
                facts = Facts(here)
                works = [s for s in self._sample(here, 25) if s[0] in rules and allowed(rules[s[0]], _seen(facts, s[1]))]
                moves = [(s, then) for s in works if (then := outcome(rules[s[0]], s[1], here)) != here]
                if not moves:
                    break
                step, here = self.rng.choice(moves)
                path.append(step)
                value, last = self.best(here, self._sample(here, 25))
                value *= 0.85 ** d
                if value > best[0]:
                    best = value, [*path, last]
        return best

    def _sample(self, state: frozenset[Atom], n: int) -> list[Step]:
        calls = every_call(self.tool.actions, state)
        return self.rng.sample(calls, min(n, len(calls)))

    def wander(self, state: frozenset[Atom], calls: list[Step]) -> Step:
        """A call that should work, towards a situation that was not there lately."""
        rules, facts = self.tool.rules(), Facts(state)
        moves = [s for s in calls if s[0] in rules and allowed(rules[s[0]], _seen(facts, s[1]))]
        self.rng.shuffle(moves)
        return min(moves, key=lambda s: self.lately[outcome(rules[s[0]], s[1], state)], default=self.rng.choice(calls))


# ------------------------------------------------------------------------------------------ planning
def steps(rules: Mapping[str, Rule], atoms: Iterable[Atom], goal: Iterable[Atom] = ()) -> list[Action]:
    """The rules as actions for ``plan_execution``, for the objects in ``atoms``. State and goal have to be seen through ``Lens``."""
    atoms = frozenset(atoms)
    calls = [(n, args, rules[n]) for n, args in every_call({n: _signature(r) for n, r in rules.items()}, atoms)]
    calls = [c for c in calls if all(c[1][n[1]] != c[1][n[2]] for n in c[2].needs if n[0] == DIFFERENT)]
    adds = {(n, args): frozenset((e[0], *(args[i] for i in e[1:])) for e in rule.adds) for n, args, rule in calls}
    # All facts that may ever hold
    world = {a for a in atoms if not a[0].startswith((KIND, NOT))}.union(*adds.values(), ((g[0].removeprefix(NOT), *g[1:]) for g in goal))
    by_pred: dict[str, list[Atom]] = {}
    for a in sorted(world):
        by_pred.setdefault(a[0], []).append(a)
    out: list[Action] = []
    for name, args, rule in calls:
        def fitting(literal: Lifted, args: tuple[str, ...] = args) -> list[Atom]:
            return [a for a in by_pred.get(literal[0], ()) if matches(literal, args, a)]

        gains = adds[name, args]
        gone = {a for d in rule.deletes for a in fitting(d)} - gains
        absent = {(NOT + a[0], *a[1:]) for f in rule.forbids for a in fitting(f)}
        fixed = {(n[0], *(args[i] for i in n[1:])) for n in rule.needs if not n[0].startswith(KIND) and n[0] != DIFFERENT and EVERY not in n}
        loose = [fitting(n) for n in rule.needs if EVERY in n]
        for held in product(*loose):
            needs = frozenset(fixed | absent | set(held))
            if any((NOT + a[0], *a[1:]) in needs for a in needs):
                continue
            more = (WITNESS, *(o for a in held for o in a[1:])) if held else ()
            out.append(((name, *args, *more), needs, gains | {(NOT + a[0], *a[1:]) for a in gone},
                        frozenset(gone | {(NOT + a[0], *a[1:]) for a in gains})))
    return out


def _signature(rule: Rule) -> tuple[str, ...]:
    said = {n[1]: n[0][len(KIND):] for n in rule.needs if n[0].startswith(KIND)}
    return tuple(said[i] for i in range(rule.arity))


def call_of(step: Atom) -> Step:
    """The call behind a planned step."""
    end = step.index(WITNESS) if WITNESS in step else len(step)
    return step[0], tuple(step[1:end])


def lens(state: Iterable[Atom], actions: Iterable[Action], goal: Iterable[Atom] = ()) -> frozenset[Atom]:
    """The state together with the facts that do not hold, as far as the actions and the goal ask for them."""
    state = frozenset(state)
    asked = {f for a in actions for part in a[1:] for f in part if f[0].startswith(NOT)} | {g for g in goal if g[0].startswith(NOT)}
    return state | {f for f in asked if (f[0][len(NOT):], *f[1:]) not in state}


def reach(tool: Tool, copy: World, goal: Iterable[Atom], budget: int, explorer: Explorer) -> dict[str, Any]:
    """Reach ``goal`` on a copy with at most ``budget`` calls, learning from every surprise on the way.

    Without a plan the other rules that fit are tried, and then the calls that are left are used for experiments."""
    goal = frozenset(goal)
    made: list[Step] = []
    dead: set[tuple[frozenset[Atom], Step]] = set()

    def act(step: Atom) -> dict[str, Any]:
        call, before = call_of(step), copy.state()
        made.append(call)
        ok = tool.attempt(copy, call)
        if copy.state() == before:
            dead.add((before, call))
        return {"status": "done" if ok else "failed", "retryable": False}

    while True:
        state = copy.state()
        if goal <= lens(state, (), goal):
            return {"status": "done", "calls": made}
        if len(made) >= budget:
            return {"status": "gave_up", "calls": made}
        for rival in range(RIVALS):
            actions = [a for a in steps(tool.rules(rival), state, goal) if (state, call_of(a[0])) not in dead]
            before = len(made)
            carry_out(goal, lambda actions=actions: lens(copy.state(), actions, goal), act, actions,  # type: ignore[misc]
                      max_steps=budget - len(made), max_plans=1, node_limit=600)
            if len(made) > before:
                break
        else:
            step = explorer.choose(state)
            if step is None:
                step = explorer.rng.choice(every_call(tool.actions, state))  # no going back: the goal starts from here
            explorer.made[step[0], _seen(Facts(state), step[1])] += 1
            act((step[0], *step[1]))


# --------------------------------------------------------------------------- the agent, on something real
def for_agent(tool: Tool, target: World, goal: Iterable[Atom]) -> tuple[list[RunnerTool], Site, list[Action]]:
    """What ``JoinedAgent`` needs to reach ``goal`` on ``target`` with the learned rules: tools for its runner, the site and the actions.

    ``goal`` is what its request has to ask for. Nothing here approves a call: the runner's gate does that, or refuses. If a call does more than
    the learned rule says, the agent stops there and asks, because no step of its own explains the change."""
    goal = frozenset(goal)
    actions = steps(tool.rules(), target.state(), goal)

    def look() -> dict[str, Any]:
        return {"facts": [list(a) for a in sorted(lens(target.state(), actions, goal))]}

    def caller(name: str) -> Callable[..., Any]:
        def run(**args: str) -> dict[str, Any]:
            before = target.state()
            if target.step(name, tuple(args[k] for k in sorted(args))) or target.state() != before:
                return {"ok": True}
            return {"error": "the tool refused it", "retryable": False}
        return run

    made = [RunnerTool("read_state", look, read_only=True, returns=("facts",)),
            RunnerTool("read_notes", lambda: {"notes": []}, read_only=True, returns=("notes",))]
    for name, call in tool.calls.items():
        if call.worked:
            props = {_named(i): {"type": "string"} for i in range(len(call.signature))}
            made.append(RunnerTool(name, caller(name), parameters={"properties": props, "required": list(props)}, read_back=("read_state", {})))
    return made, Site(call=lambda step: as_call(call_of(step))), actions


def _named(i: int) -> str:
    return f"{chr(97 + i)}{i}"  # a0, b1, ...: sorted by name they are in order


def as_call(step: Step) -> tuple[str, dict[str, str]]:
    """The call as the runner and the approvals name it."""
    return step[0], {_named(i): a for i, a in enumerate(step[1])}

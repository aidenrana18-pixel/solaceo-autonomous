"""Learn an unfamiliar world's rules by trying things, then plan with what was learned.

Every other planner here is told the rules of its world. This one is given only what it can see:
the objects and their kinds, the facts that are true now, and each action's name and the kind of
thing each argument takes (what a tool's schema gives, with no description). It tries actions, watches what changes, and works out for each action what must be true first
(preconditions) and what it changes (add and delete lists). No model calls, standard library only.

How it learns, per action:
  * A success rules out every candidate condition that was false at the time.
  * A failure means at least one missing condition matters. If exactly one was missing, that one
    is needed. So the explorer looks for controlled experiments: situations that differ from known
    successes in a single condition.
  * If an action fails although every known condition holds, something present must be blocking
    it, and facts never seen true in a success become forbidden conditions.
Until a condition is ruled out it stays in the model, so plans err towards "not sure this works".

Limits: the state must be fully visible, actions must have the same effect every time, and an
effect must only involve the action's own arguments.
An action that breaks these rules is listed in ``Knowledge.unsupported`` and is not used in plans.

The approach follows OLAM (Lamanna et al., IJCAI 2021) and safe action-model learning
(Juba, Le and Stern, KR 2021).
"""
from __future__ import annotations

import heapq
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from itertools import count, product
from random import Random
from typing import Any, Protocol

Atom = tuple[str, ...]                 # ("at", "truck1", "depot")
Lifted = tuple[Any, ...]               # ("at", 0, 2): argument positions of the action
Step = tuple[str, tuple[str, ...]]     # ("drive", ("truck1", "depot", "market"))

MAX_TESTS_PER_CONDITION = 3
KIND = "is:"                           # ("is:truck", "truck1") says what kind of thing truck1 is
ANY = "object"                         # an argument that takes anything
DIFFERENT = "!="                       # ("!=", 0, 2): arguments 0 and 2 are not the same object


class World(Protocol):
    """What the learner is allowed to see and do."""

    objects: list[str]
    actions: dict[str, tuple[str, ...]]        # action name -> kind of each argument

    def state(self) -> frozenset[Atom]: ...
    def step(self, action: str, args: tuple[str, ...]) -> bool: ...   # False: refused, nothing changed
    def reset(self) -> None: ...


class Facts:
    """A state indexed for matching."""

    def __init__(self, atoms: Iterable[Atom]) -> None:
        self.atoms = frozenset(atoms)
        self.by_pred: dict[str, list[Atom]] = defaultdict(list)
        self.by_arg: dict[tuple[str, int, str], list[Atom]] = defaultdict(list)
        self.by_object: dict[str, list[Atom]] = defaultdict(list)
        self.plain: list[Atom] = []
        for atom in sorted(self.atoms):
            self.by_pred[atom[0]].append(atom)
            if len(atom) == 1:
                self.plain.append(atom)
            for i, obj in enumerate(atom[1:]):
                self.by_arg[atom[0], i, obj].append(atom)
            for obj in set(atom[1:]):
                self.by_object[obj].append(atom)

    def lifted(self, args: tuple[str, ...]) -> frozenset[Lifted]:
        """Every fact that mentions only ``args``, written with argument positions. Kinds are left out,
        because the action's signature already states them."""
        found: set[Lifted] = {(a[0],) for a in self.plain}
        for obj in set(args):
            for atom in self.by_object.get(obj, ()):
                if not atom[0].startswith(KIND):
                    found |= lifts(atom, args)
        found |= {(DIFFERENT, i, j) for j in range(len(args)) for i in range(j) if args[i] != args[j]}
        return frozenset(found)


def lifts(atom: Atom, args: tuple[str, ...]) -> set[Lifted]:
    """The ways to write a fact with argument positions: several if an object fills several arguments."""
    where = [[i for i, a in enumerate(args) if a == obj] for obj in atom[1:]]
    return {(atom[0], *combo) for combo in product(*where)}


def ground_atom(literal: Lifted, args: tuple[str, ...]) -> Atom:
    return (literal[0], *(args[i] for i in literal[1:]))


def bindings(facts: Facts, conditions: Iterable[Lifted], arity: int, objects: list[str],
             rng: Random | None = None) -> Iterator[tuple[str, ...]]:
    """Argument tuples for which every condition holds, by backtracking over matching facts."""
    slots: list[str | None] = [None] * arity
    conditions = list(conditions)
    apart = [c[1:] for c in conditions if c[0] == DIFFERENT]

    def clash(idx: int) -> bool:
        return any(slots[i] == slots[j] for i, j in apart if idx in (i, j) and slots[i] is not None)

    def matches(literal: Lifted) -> list[Atom]:
        best = facts.by_pred.get(literal[0], [])
        for pos, idx in enumerate(literal[1:]):
            if slots[idx] is not None:
                narrowed = facts.by_arg.get((literal[0], pos, slots[idx]), [])
                if len(narrowed) < len(best):
                    best = narrowed
        return best

    def visit(rest: list[Lifted]) -> Iterator[tuple[str, ...]]:
        if rest:
            literal = min(rest, key=lambda c: len(matches(c)))
            others = [c for c in rest if c is not literal]
            options = matches(literal)
            if rng is not None and len(options) > 1:
                options = rng.sample(options, len(options))
            for atom in options:
                changed, ok = [], len(atom) == len(literal)
                for idx, obj in zip(literal[1:], atom[1:]):
                    if slots[idx] is None:
                        slots[idx] = obj
                        changed.append(idx)
                        if clash(idx):
                            ok = False
                            break
                    elif slots[idx] != obj:
                        ok = False
                        break
                if ok:
                    yield from visit(others)
                for idx in changed:
                    slots[idx] = None
            return
        if None not in slots:
            yield tuple(slots)  # type: ignore[arg-type]
            return
        idx = slots.index(None)
        for obj in (rng.sample(objects, len(objects)) if rng is not None else objects):
            slots[idx] = obj
            if not clash(idx):
                yield from visit(rest)
            slots[idx] = None

    yield from visit([c for c in conditions if c[0] != DIFFERENT])


@dataclass
class Rule:
    """One action's rule in a form a planner can use."""

    arity: int
    needs: frozenset[Lifted]
    forbids: frozenset[Lifted]
    adds: frozenset[Lifted]
    deletes: frozenset[Lifted]


@dataclass
class ActionKnowledge:
    signature: tuple[str, ...]
    successes: int = 0
    candidates: frozenset[Lifted] = frozenset()     # true in every success so far
    seen_true: set[Lifted] = field(default_factory=set)
    blockers: set[Lifted] = field(default_factory=set)
    always_after: frozenset[Lifted] = frozenset()   # true after every success: only these can be added
    kept: set[Lifted] = field(default_factory=set)  # seen true after a success: these are not deleted
    # Each observed change, as the set of ways to explain it that are still possible.
    added: set[frozenset[Lifted]] = field(default_factory=set)
    deleted: set[frozenset[Lifted]] = field(default_factory=set)
    failures: list[frozenset[Lifted]] = field(default_factory=list)
    confirmed: set[Lifted] = field(default_factory=set)
    tests: Counter = field(default_factory=Counter)
    unsupported: str | None = None

    @property
    def arity(self) -> int:
        return len(self.signature)

    @property
    def kinds(self) -> frozenset[Lifted]:
        return frozenset((KIND + k, i) for i, k in enumerate(self.signature) if k != ANY)

    def will_fail(self, seen: frozenset[Lifted]) -> bool:
        """Already refused with at least these facts true (sound unless something was blocking)."""
        return any(seen <= failed for failed in self.failures)

    def untested(self) -> list[Lifted]:
        return sorted((c for c in self.candidates - self.confirmed
                       if self.tests[c] < MAX_TESTS_PER_CONDITION
                       and not (c[0] == DIFFERENT and self.signature[c[1]] != self.signature[c[2]])), key=repr)

    def rule(self) -> Rule:
        """The cautious rule. A change with several possible explanations gets one of them as a guess."""
        return Rule(self.arity, self.candidates | self.kinds, frozenset(self.blockers),
                    frozenset(min(ways, key=repr) for ways in self.added),
                    frozenset(min(ways, key=repr) for ways in self.deleted))


def _narrow(changes: set[frozenset[Lifted]], possible: Callable[[Lifted], bool]) -> set[frozenset[Lifted]]:
    """Drop explanations that are ruled out, then changes already explained by a more certain one."""
    left = {frozenset(e for e in ways if possible(e)) for ways in changes}
    return {ways for ways in left if not any(other < ways for other in left)} | ({frozenset()} & left)


class Knowledge:
    """Everything learned about a world's actions. Carries over to new situations and new objects."""

    def __init__(self, actions: dict[str, tuple[str, ...]]) -> None:
        self.actions = {name: ActionKnowledge(tuple(kinds)) for name, kinds in sorted(actions.items())}

    @property
    def unsupported(self) -> dict[str, str]:
        return {n: a.unsupported for n, a in self.actions.items() if a.unsupported}

    @property
    def unknown(self) -> list[str]:
        """Actions that have never worked yet."""
        return [n for n, a in self.actions.items() if not a.successes and not a.unsupported]

    def rules(self) -> dict[str, Rule]:
        return {n: a.rule() for n, a in self.actions.items() if a.successes and not a.unsupported}

    def observe(self, name: str, args: tuple[str, ...], before: Facts, ok: bool,
                after: frozenset[Atom]) -> bool:
        """Learn from one attempt. Returns True if it changed what is known."""
        action = self.actions[name]
        seen = before.lifted(args)
        if not ok:
            return self._failure(action, seen)
        gained, lost = after - before.atoms, before.atoms - after
        if any(o not in args for atom in gained | lost for o in atom[1:]):
            action.unsupported = "it changes things other than its own arguments"
            return True
        old = (action.candidates, len(action.seen_true), action.added, action.deleted)
        now = Facts(after).lifted(args)
        action.candidates = action.candidates & seen if action.successes else seen
        action.always_after = action.always_after & now if action.successes else now
        if len(set(args)) == len(args):
            action.kept |= now          # with a repeated object, a delete can be hidden by an add
        action.successes += 1
        action.seen_true |= seen
        action.blockers -= seen
        action.confirmed &= action.candidates
        action.added = _narrow(action.added | {frozenset(lifts(a, args)) for a in gained},
                               lambda e: e in action.always_after)
        action.deleted = _narrow(action.deleted | {frozenset(lifts(a, args)) for a in lost},
                                 lambda e: e not in action.kept)
        if frozenset() in action.added | action.deleted:
            action.unsupported = "it does not have the same effect every time"
            return True
        return old != (action.candidates, len(action.seen_true), action.added, action.deleted)

    @staticmethod
    def _failure(action: ActionKnowledge, seen: frozenset[Lifted]) -> bool:
        if not action.will_fail(seen):
            action.failures = [f for f in action.failures if not f <= seen] + [seen]
        if not action.successes:
            return True
        missing = action.candidates - seen
        never_seen = seen - action.seen_true
        if not missing:
            action.blockers |= never_seen
            if not never_seen:
                action.unsupported = "it was refused in a situation where it has worked"
            return True
        for condition in missing:
            action.tests[condition] += 1
        if len(missing) == 1 and not never_seen:
            action.confirmed |= missing
        return True


def apply(rule: Rule, args: tuple[str, ...], atoms: frozenset[Atom]) -> frozenset[Atom]:
    return (atoms - {ground_atom(e, args) for e in rule.deletes}) | {ground_atom(e, args) for e in rule.adds}


class Explorer:
    """Chooses experiments. ``active=False`` tries random actions instead, as a comparison."""

    def __init__(self, knowledge: Knowledge, rng: Random, *, active: bool = True) -> None:
        self.knowledge, self.rng, self.active = knowledge, rng, active
        self.tries: Counter = Counter()
        self.visits: Counter = Counter()
        self.plan: list[Step] = []
        self.fails_here = 0
        self.quiet = 0                  # attempts in a row that taught nothing

    def run(self, world: World, budget: int, *, patience: int = 120) -> int:
        """Spend up to ``budget`` attempts (refused ones and resets included). Returns the number used."""
        used = self.quiet = 0
        self.plan = []
        while used < budget and self.quiet < patience:
            if self.active and self.quiet >= 40 and not self.knowledge.unknown:
                break                   # everything has worked and nothing new is turning up
            facts = Facts(world.state())
            step = self.choose(world, facts)
            used += 1
            if step is None:
                world.reset()
                self.quiet += 5
                self.fails_here = 0
                continue
            self.attempt(world, facts, step)
        return used

    def attempt(self, world: World, facts: Facts, step: Step) -> bool:
        ok = world.step(*step)
        after = world.state()
        learned = self.knowledge.observe(step[0], step[1], facts, ok, after)
        self.quiet = 0 if learned else self.quiet + 1
        self.fails_here = 0 if ok else self.fails_here + 1
        if not ok:
            self.plan = []
        return ok

    def choose(self, world: World, facts: Facts) -> Step | None:
        if not self.active:
            name = self.rng.choice(sorted(world.actions))
            args = self._sample(world.objects, facts, self.knowledge.actions[name], linked=0.0)
            return (name, args) if args else None
        self.visits[facts.atoms] += 1
        if self.plan:
            return self.plan.pop(0)
        step = self.experiment(world, facts)
        if step:
            return step
        if self.knowledge.unknown and self.fails_here < 4:
            step = self.first_try(world, facts)
            if step:
                return step
        self.plan = self.look_ahead(world, facts)
        if self.plan:
            return self.plan.pop(0)
        return self.experiment(world, facts, pairs=True) or self.wander(world, facts) \
            or self.first_try(world, facts)

    def experiment(self, world: World, facts: Facts, *, pairs: bool = False) -> Step | None:
        """A known action with exactly one (or, with ``pairs``, two) candidate conditions missing."""
        names = [n for n in self.knowledge.rules() if self.knowledge.actions[n].untested()]
        self.rng.shuffle(names)
        for name in names:
            action = self.knowledge.actions[name]
            untested = action.untested()
            drops = [(c,) for c in untested]
            if pairs:
                drops = [(a, b) for i, a in enumerate(untested) for b in untested[i + 1:]
                         if set(a[1:]) & set(b[1:])]
            self.rng.shuffle(drops)
            for drop in drops[:40]:
                tried = 0
                for args in bindings(facts, action.candidates.difference(drop) | action.kinds, action.arity,
                                     world.objects, self.rng):
                    tried += 1
                    seen = facts.lifted(args)
                    if not action.candidates <= seen and not seen & action.blockers \
                            and not action.will_fail(seen):
                        return name, args
                    if tried >= 30:
                        break
        return None

    def first_try(self, world: World, facts: Facts) -> Step | None:
        """An action that has never worked: prefer related objects in roles not tried much yet."""
        names = sorted(self.knowledge.unknown, key=lambda n: (self.tries[n], self.rng.random()))
        for name in names:
            best, best_score = None, float("-inf")
            action = self.knowledge.actions[name]
            for _ in range(100):
                args = self._sample(world.objects, facts, action, linked=0.85)
                if args is None:
                    break
                seen = facts.lifted(args)
                if action.will_fail(seen):
                    continue
                looks = (name, *(tuple(c[0] for c in sorted(seen, key=repr) if c[1:] == (i,))
                                 for i in range(action.arity)))
                score = len(seen) - 0.5 * self.tries[looks] + 2 * self.rng.random()
                if score > best_score:
                    best, best_score = (args, looks), score
            self.tries[name] += 1
            if best is not None:
                self.tries[best[1]] += 1
                return name, best[0]
        return None

    def _sample(self, objects: list[str], facts: Facts, action: ActionKnowledge,
                linked: float) -> tuple[str, ...] | None:
        """Objects of the right kinds; with chance ``linked`` each is one that shares a fact with the others."""
        chosen: dict[int, str] = {}
        for i in self.rng.sample(range(action.arity), action.arity):
            kind = action.signature[i]
            pool = objects if kind == ANY else [a[1] for a in facts.by_pred.get(KIND + kind, ())]
            if not pool:
                return None
            if self.rng.random() < 0.8:                         # usually, but not always, different objects
                pool = [o for o in pool if o not in chosen.values()] or pool
            if chosen and self.rng.random() < linked:
                near = {o for c in chosen.values() for a in facts.by_object.get(c, ()) for o in a[1:]}
                pool = [o for o in pool if o in near] or pool
            chosen[i] = self.rng.choice(pool)
        return tuple(chosen[i] for i in range(action.arity))

    def _known_moves(self, world: World, facts: Facts, limit: int = 6) -> list[Step]:
        moves = []
        for name, rule in self.knowledge.rules().items():
            found = 0
            for args in bindings(facts, rule.needs, rule.arity, world.objects, self.rng):
                if rule.forbids and facts.lifted(args) & rule.forbids:
                    continue
                moves.append((name, args))
                found += 1
                if found >= limit:
                    break
        return moves

    def look_ahead(self, world: World, facts: Facts, rollouts: int = 6, depth: int = 10) -> list[Step]:
        """Imagine short walks with the rules known so far; stop where an experiment is possible."""
        rules = self.knowledge.rules()
        if not any(self.knowledge.actions[n].untested() for n in rules):
            return []
        for _ in range(rollouts):
            here, path = facts, []
            for _ in range(depth):
                moves = self._known_moves(world, here, limit=2)
                if not moves:
                    break
                name, args = self.rng.choice(moves)
                here = Facts(apply(rules[name], args, here.atoms))
                path.append((name, args))
                step = self.experiment(world, here)
                if step:
                    return [*path, step]
        return []

    def wander(self, world: World, facts: Facts) -> Step | None:
        """A move that should work, towards the least visited situation."""
        self.fails_here = 0
        moves, rules = self._known_moves(world, facts), self.knowledge.rules()
        if not moves or self.rng.random() < 0.02:
            return None
        self.rng.shuffle(moves)
        return min(moves, key=lambda m: (self.visits[apply(rules[m[0]], m[1], facts.atoms)],
                                         self.knowledge.actions[m[0]].successes))


def plan(rules: dict[str, Rule], objects: list[str], state: Iterable[Atom], goal: Iterable[Atom], *,
         max_nodes: int = 20_000, max_actions: int = 60_000, max_seconds: float = 20.0) -> dict[str, Any]:
    """Greedy search with the FF relaxed-plan estimate.

    Returns {"status": "found", "steps": [...]}, or status "impossible" (the goal cannot be reached
    under these rules, even ignoring everything actions undo) or "gave_up" (a limit was hit, or the
    search ran out while following these rules). "impossible" is only as true as the rules are.
    """
    deadline = time.monotonic() + max_seconds
    start, goal = frozenset(state), frozenset(goal)
    known, reachable = set(start), Facts(start)
    grounded: dict[Step, tuple] = {}
    while True:
        new: set[Atom] = set()
        for name, rule in rules.items():
            for args in bindings(reachable, rule.needs, rule.arity, objects):
                if time.monotonic() > deadline or len(grounded) > max_actions:
                    return {"status": "gave_up", "reason": "too many possible actions"}
                if (name, args) in grounded:
                    continue
                adds = frozenset(ground_atom(e, args) for e in rule.adds)
                grounded[name, args] = (frozenset(ground_atom(c, args) for c in rule.needs if c[0] != DIFFERENT),
                                        frozenset(ground_atom(c, args) for c in rule.forbids), adds,
                                        frozenset(ground_atom(e, args) for e in rule.deletes) - adds)
                new |= adds - known
        if not new:
            break
        known |= new
        reachable = Facts(known)
    if not goal <= known:
        return {"status": "impossible", "reason": "no known action leads to the goal"}

    steps = list(grounded)
    parts = [grounded[s] for s in steps]
    fluent = {a for p in parts for a in p[2] | p[3]}
    needs = [p[0] & fluent for p in parts]
    users: dict[Atom, list[int]] = defaultdict(list)
    for i, need in enumerate(needs):
        for atom in need:
            users[atom].append(i)
    free = [i for i, need in enumerate(needs) if not need]

    def estimate(atoms: frozenset[Atom]) -> tuple[float, set[int]]:
        cost: dict[Atom, int] = {a: 0 for a in atoms}
        why: dict[Atom, int] = {}
        left = [len(n) for n in needs]
        total = [1] * len(needs)
        queue = [(0, a) for a in atoms if a in users]
        heapq.heapify(queue)

        def fire(i: int) -> None:
            for atom in parts[i][2]:
                if total[i] < cost.get(atom, 1 << 60):
                    cost[atom], why[atom] = total[i], i
                    heapq.heappush(queue, (total[i], atom))

        for i in free:
            fire(i)
        todo = len(goal - atoms)
        settled: set[Atom] = set()
        while queue and todo:
            value, atom = heapq.heappop(queue)
            if atom in settled or value > cost[atom]:
                continue
            settled.add(atom)
            if value and atom in goal:
                todo -= 1
            for i in users.get(atom, ()):
                left[i] -= 1
                total[i] += value
                if not left[i]:
                    fire(i)
        if any(g not in cost for g in goal):
            return float("inf"), set()
        relaxed: set[int] = set()
        stack = [g for g in goal if g not in atoms]
        while stack:
            i = why[stack.pop()]
            if i not in relaxed:
                relaxed.add(i)
                stack += [a for a in needs[i] if a not in atoms]
        return len(relaxed), {i for i in relaxed if needs[i] <= atoms}

    tick = count()
    first, helpful = estimate(start)
    if first == float("inf"):
        return {"status": "impossible", "reason": "no known action leads to the goal"}
    parents: dict[frozenset[Atom], tuple[frozenset[Atom], int] | None] = {start: None}
    preferred = [(first, next(tick), start, helpful)]
    ordinary = [(first, next(tick), start, helpful)]
    expanded: set[tuple[frozenset[Atom], bool]] = set()
    turn = 0
    while (preferred or ordinary) and len(expanded) < max_nodes and time.monotonic() < deadline:
        turn += 1
        queue = preferred if preferred and (turn % 4 or not ordinary) else ordinary
        _, _, atoms, helpful = heapq.heappop(queue)
        if goal <= atoms:
            path: list[Step] = []
            link = parents[atoms]
            while link:
                path.append(steps[link[1]])
                link = parents[link[0]]
            return {"status": "found", "steps": path[::-1], "nodes": len(expanded)}
        only_helpful = queue is preferred
        if (atoms, only_helpful) in expanded:
            continue
        expanded.add((atoms, only_helpful))
        if only_helpful:
            options: Iterable[int] = helpful
        else:
            ready: Counter = Counter()
            for atom in atoms:
                ready.update(users.get(atom, ()))
            options = [*free, *(i for i, n in ready.items() if n == len(needs[i]))]
        for i in options:
            need, forbid, adds, deletes = parts[i]
            if forbid & atoms:
                continue
            child = (atoms - deletes) | adds
            if child in parents:
                continue
            value, child_helpful = estimate(child)
            parents[child] = (atoms, i)
            if value != float("inf"):
                heapq.heappush(preferred, (value, next(tick), child, child_helpful))
                heapq.heappush(ordinary, (value, next(tick), child, child_helpful))
    return {"status": "gave_up", "reason": "the search limit was reached"
            if preferred or ordinary else "no plan was found with these rules"}


def pursue(world: World, goal: Iterable[Atom], knowledge: Knowledge, rng: Random, *, budget: int = 1000,
           chunk: int = 40, max_seconds: float = 10.0, total_seconds: float = 60.0) -> dict[str, Any]:
    """Reach a goal in a world whose rules may be unknown: plan, act, learn from surprises, explore, repeat."""
    explorer, goal, used, replans = Explorer(knowledge, rng), frozenset(goal), 0, 0
    deadline = time.monotonic() + total_seconds
    while True:
        if goal <= world.state():
            return {"status": "done", "attempts": used, "replans": replans}
        if used >= budget or time.monotonic() > deadline:
            return {"status": "gave_up", "attempts": used, "replans": replans}
        found = plan(knowledge.rules(), world.objects, world.state(), goal, max_seconds=max_seconds)
        if found["status"] != "found":
            used += explorer.run(world, min(chunk, budget - used), patience=chunk)
            continue
        replans += 1
        for name, args in found["steps"]:
            if used >= budget:
                break
            facts = Facts(world.state())
            expected = apply(knowledge.actions[name].rule(), args, facts.atoms)
            used += 1
            if not explorer.attempt(world, facts, (name, args)) or world.state() != expected:
                break

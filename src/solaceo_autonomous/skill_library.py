"""Keep checked solutions as reusable skills, and combine them to solve harder problems.

``solve`` looks for a program that fits a problem's examples. A program counts only if it also
fits check examples that the search did not use. ``learn`` keeps each checked solution in two forms:

* a **solution**, tried directly on new problems with different numbers filled in;
* **building blocks**, the parts that several solutions share, which later searches use as
  single steps. Building blocks can contain and be combined with each other.

Skills only grow: learning never edits or deletes one, so an old solution stays available. They
are stored through ``grounded_memory`` in their own file, because skills in the main memory file
are put into model prompts. Loading re-checks every skill's hash, types and saved examples.
No model is used anywhere here.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
import hashlib
from itertools import product
import json
from pathlib import Path
from typing import Any

from . import grounded_memory as gm
from .skill_language import (
    PRIMITIVES, TYPES, Expr, Op, SkillRuntimeError, evaluate, fill, from_json, return_type, size, to_json,
)

DEFAULT_SKILL_PATH = gm.REPO_ROOT / "runtime_state" / "program_skills.jsonl"
DEFAULT_BUDGET = 150_000
RECALL_SHARE = 0.15
PLAIN_SHARE = 0.6  # of what is left after recall
MAX_HOLES = 3
MIN_TASKS = 2
MAX_GOALS = 200
MAX_JOINS = 2
BLOCK_PRICE, HOLE_PRICE = 0.5, 0.0
COMMON = 0.05  # share of solved problems
MAX_SOLUTION = 70  # steps; leaves room under MAX_NODES when it is saved
MAX_CLAIM = 1_500  # longest entry that grounded_memory accepts
FUNCTION_TYPES = frozenset("FPGH")
PROBES = (0, 1, 2, 3, 5, 8, 10, 20)

Values = tuple[int, ...]
Example = tuple[Values, Values]
_ERRORS = (SkillRuntimeError, OverflowError, MemoryError)


@dataclass(frozen=True)
class Skill:
    """A program with typed holes. ``body`` uses primitives only, so it never depends on others."""
    name: str
    kind: str  # "solution" or "block"
    holes: str
    ret: str
    body: Expr
    learned_from: tuple[str, ...]
    replay: tuple[tuple[Any, Any], ...]

    @property
    def op(self) -> Op:
        body = self.body
        return Op(self.name, self.holes, self.ret, lambda *args: evaluate(body, (), args))


@dataclass
class Library:
    skills: dict[str, Skill] = field(default_factory=dict)
    solved: dict[str, tuple[Expr, tuple[Example, ...]]] = field(default_factory=dict)
    uses: dict[str, int] = field(default_factory=dict)
    habits: dict[tuple[str, int], set[str]] = field(default_factory=dict)

    def step_cost(self, name: str) -> int:
        """Steps that solved problems used often are tried before the others."""
        uses = self.uses.get(name, 0)
        return 1 if uses >= COMMON * len(self.of_kind("solution")) else 2

    def of_kind(self, kind: str) -> list[Skill]:
        return [skill for skill in self.skills.values() if skill.kind == kind]

    def expand(self, expr: Expr) -> Expr:
        """Rewrite a program that uses skills into primitives only."""
        if expr[0] in {"x", "int", "$"}:
            return expr
        args = tuple(self.expand(child) for child in expr[1:])
        skill = self.skills.get(expr[0])
        return fill(skill.body, args) if skill else (expr[0], *args)


@dataclass(frozen=True)
class Solution:
    program: Expr | None  # primitives only; None means "I could not solve this"
    found_with: Expr | None  # the same program as found, naming the skills it used
    source: str  # "recall", "search" or "none"
    tried: int

    def answer(self, x: Iterable[int]) -> list[int] | None:
        if self.program is None:
            return None
        try:
            return list(evaluate(self.program, tuple(x)))
        except _ERRORS:
            return None


def _fits(program: Expr, examples: Sequence[Example]) -> bool:
    if size(program) > MAX_SOLUTION:
        return False
    try:
        return all(evaluate(program, x) == y for x, y in examples)
    except _ERRORS:
        return False


def _constants(examples: Sequence[Example]) -> list[int]:
    """0 to 10, plus numbers that occur in every non-empty example output."""
    outputs = [set(y) for _, y in examples if y]
    common = set.intersection(*outputs) if outputs else set()
    return [*range(11), *sorted(common - set(range(11)))[:8]]


def _splits(total: int, parts: int) -> Iterator[tuple[int, ...]]:
    if parts == 1:
        yield (total,)
        return
    for first in range(1, total - parts + 2):
        for rest in _splits(total - first, parts - 1):
            yield (first, *rest)


def _recall(library: Library, search: Sequence[Example], check: Sequence[Example],
            constants: list[int], limit: int) -> tuple[Expr | None, int]:
    """Try whole saved solutions, with this problem's numbers in their holes."""
    tried = 0
    leaves = [("int", k) for k in constants]
    solutions = sorted(library.of_kind("solution"), key=lambda s: (len(s.holes), size(s.body), s.name))
    for skill in solutions:
        # The first hole is the problem's input list; the rest are numbers.
        for numbers in product(leaves, repeat=len(skill.holes) - 1):
            if tried >= limit:
                return None, tried
            tried += 1
            args = (("x",), *numbers)
            if _fits(fill(skill.body, args), search) and _fits(fill(skill.body, args), check):
                return (skill.name, *args), tried
    # Then one saved solution applied to the result of another, each with its own saved numbers.
    goal = tuple(y for _, y in search)
    for first, middle in _known_results(library, tuple(x for x, _ in search)):
        for skill in solutions:
            if tried >= limit:
                return None, tried
            tried += 1
            numbers = skill.replay[0][0][1:]
            try:
                if any(evaluate(skill.body, (), (m, *numbers)) != y for m, y in zip(middle, goal)):
                    continue
            except _ERRORS:
                continue
            chain = (skill.name, first, *[("int", k) for k in numbers])
            if _fits(library.expand(chain), check):
                return chain, tried
    return None, tried


def _known_results(library: Library, inputs: tuple[Values, ...]) -> list[tuple[Expr, tuple[Values, ...]]]:
    """What each saved solution, with its saved numbers, gives on these inputs. Repeats are dropped."""
    results: dict[tuple[Values, ...], Expr] = {}
    for skill in sorted(library.of_kind("solution"), key=lambda s: (size(s.body), s.name)):
        numbers = skill.replay[0][0][1:]
        try:
            values = tuple([evaluate(skill.body, (), (x, *numbers)) for x in inputs])
        except _ERRORS:
            continue
        if values != inputs:
            results.setdefault(values, (skill.name, ("x",), *[("int", k) for k in numbers]))
    return [(expr, values) for values, expr in results.items()]


class _Goals:
    """The wanted output, and what is left of it once its beginning is explained.

    If a value found so far is the start of the output on every example, the rest becomes a smaller
    goal. Joining two parts that were found separately is much cheaper than building them together.
    """

    def __init__(self, goal: tuple[Values, ...], lists: dict[Any, Expr], numbers: dict[Any, Expr]) -> None:
        self.lists, self.numbers = lists, numbers
        self.steps: dict[tuple[Values, ...], tuple[tuple[Values, ...], str, Expr] | None] = {goal: None}
        self.joins = {goal: 0}
        self.queue: list[tuple[Values, ...]] = [goal]
        self.found: list[Expr] = []

    def _program(self, rest: tuple[Values, ...], last: Expr) -> Expr:
        program, at = last, rest
        while (step := self.steps[at]) is not None:
            at, name, part = step
            program = (name, part, program)
        return program

    def _split(self, goal: tuple[Values, ...], ret: str, expr: Expr, values: tuple[Any, ...]) -> None:
        if ret == "L":
            for want, got in zip(goal, values):
                if want[:len(got)] != got:
                    return
            rest = tuple([want[len(got):] for want, got in zip(goal, values)])
        else:
            for want, got in zip(goal, values):
                if not want or want[0] != got:
                    return
            rest = tuple([want[1:] for want in goal])
        if rest in self.steps or len(self.steps) >= MAX_GOALS:
            return
        # Few joins only: many small pieces can copy the examples without explaining them.
        joins = self.joins[goal] + (ret == "L")
        if joins > MAX_JOINS:
            return
        self.joins[rest] = joins
        self.steps[rest] = (goal, "concat" if ret == "L" else "cons", expr)
        self.queue.append(rest)

    def offer(self, ret: str, expr: Expr, values: tuple[Any, ...]) -> None:
        """Use one new value against every open goal, then open the goals that follow from it."""
        if ret == "L" and values in self.steps:
            self.found.append(self._program(values, expr))
        opened = len(self.queue)
        for goal in self.queue[:opened]:
            self._split(goal, ret, expr, values)
        while opened < len(self.queue):
            goal = self.queue[opened]
            opened += 1
            if goal in self.lists:
                self.found.append(self._program(goal, self.lists[goal]))
            for known, part in list(self.lists.items()):
                self._split(goal, "L", part, known)
            for known, part in list(self.numbers.items()):
                self._split(goal, "I", part, known)


def _search(ops: list[tuple[int, Op]], library: Library, search: Sequence[Example], check: Sequence[Example],
            constants: list[int], budget: int, tried: int,
            habits: Mapping[tuple[str, int], set[str]] | None = None,
            known: Sequence[tuple[Expr, tuple[Values, ...]]] = ()) -> tuple[Expr | None, int]:
    """Build programs from small to large, keeping one program per distinct behaviour.

    With ``habits``, a step only receives arguments of the kinds it received in solved problems.
    That leaves far fewer combinations, so the same work reaches much deeper ones.
    """
    inputs = tuple(x for x, _ in search)
    width = len(search)
    probes = [tuple(dict.fromkeys((*x, *PROBES))) for x in inputs]
    bank: dict[str, dict[int, list[tuple[Expr, tuple[Any, ...]]]]] = {t: defaultdict(list) for t in TYPES}
    seen: dict[str, dict[Any, Expr]] = {t: {} for t in TYPES}
    goals = _Goals(tuple(y for _, y in search), seen["L"], seen["I"])

    def behaviour(ret: str, values: tuple[Any, ...]) -> Any:
        if ret == "G":
            return tuple(g(a, b) for g in values for a, b in ((7, 3), (2, 5), (0, 4)))
        if ret in FUNCTION_TYPES:
            return tuple(f(v) for f, ps in zip(values, probes) for v in ps)
        return values

    def keep(ret: str, cost: int, expr: Expr, values: tuple[Any, ...]) -> Expr | None:
        """Store a new behaviour. Returns a full program if this one completes the goal."""
        try:
            key = behaviour(ret, values)
        except _ERRORS:
            return None
        if key in seen[ret]:
            return None
        seen[ret][key] = expr
        bank[ret][cost].append((expr, values))
        if ret in {"L", "I"}:
            goals.offer(ret, expr, values)
            while goals.found:
                # Several distinct programs can fit the search examples. The check examples decide.
                found = goals.found.pop(0)
                if _fits(library.expand(found), check):
                    return found
        return None

    leaves: list[tuple[str, Expr, tuple[Any, ...]]] = [("L", ("x",), inputs)]
    leaves += [("I", ("int", k), (k,) * width) for k in constants]
    leaves += [(op.ret, (op.name,), tuple(op.fn() for _ in range(width))) for _, op in ops if not op.args]
    for ret, expr, values in leaves:
        if done := keep(ret, 1, expr, values):
            return done, tried
    for expr, results in known:
        if done := keep("L", 2, expr, results):
            return done, tried

    pools_seen: dict[tuple[str, int, int], list[tuple[Expr, tuple[Any, ...]]]] = {}

    def pool(name: str, position: int, kind: str, cost: int) -> list[tuple[Expr, tuple[Any, ...]]]:
        if habits is None:
            return bank[kind][cost]
        key = (name, position, cost)
        if key not in pools_seen:  # every argument is cheaper than its step, so its list is final
            usual = habits.get((name, position), set())
            pools_seen[key] = [item for item in bank[kind][cost] if item[0][0] in usual or item[0][0] in library.skills]
        return pools_seen[key]

    for cost in range(2, 40):
        for own, op in ops:
            if not op.args or cost - own < len(op.args):
                continue
            fn, ret = op.fn, op.ret
            for split in _splits(cost - own, len(op.args)):
                pools = [pool(op.name, i, t, c) for i, (t, c) in enumerate(zip(op.args, split))]
                if not all(pools):
                    continue
                for chosen in product(*pools):
                    if tried >= budget:
                        return None, tried
                    tried += 1
                    try:
                        values = tuple(map(fn, *[item[1] for item in chosen]))
                    except _ERRORS:
                        continue
                    if ret not in FUNCTION_TYPES and values in seen[ret]:
                        continue
                    if done := keep(ret, cost, (op.name, *[item[0] for item in chosen]), values):
                        return done, tried
    return None, tried


def solve(search: Sequence[Example], check: Sequence[Example], library: Library | None = None, *,
          budget: int = DEFAULT_BUDGET, use_solutions: bool = True, use_blocks: bool = True) -> Solution:
    """Find a program that fits the search examples and, separately, the check examples."""
    if not search or not check:
        raise ValueError("Both search and check examples are required.")
    if {x for x, _ in search} & {x for x, _ in check}:
        raise ValueError("Check examples must differ from search examples.")
    library, constants, tried = library or Library(), _constants(search), 0
    if use_solutions:
        found, tried = _recall(library, search, check, constants, int(budget * RECALL_SHARE))
        if found:
            return Solution(library.expand(found), found, "recall", tried)
    # Skills can crowd out simple answers, so part of the work goes to a plain search first.
    limit = tried + int((budget - tried) * PLAIN_SHARE) if library.uses else budget
    found, tried = _search([(1, op) for op in PRIMITIVES.values()], library, search, check,
                           constants, limit, tried)
    if found is None and library.uses:
        blocks = [skill.op for skill in library.of_kind("block")] if use_blocks else []
        ops = [(library.step_cost(op.name), op) for op in [*blocks, *PRIMITIVES.values()]
               if op.name in library.uses]
        known = _known_results(library, tuple(x for x, _ in search)) if use_solutions else []
        found, tried = _search(ops, library, search, check, constants, budget, tried, library.habits, known)
    if found is None:
        return Solution(None, None, "none", tried)
    return Solution(library.expand(found), found, "search", tried)


# --- learning -----------------------------------------------------------------------------------

def _hole_types(template: Expr, ret: str) -> str:
    types: dict[int, str] = {}

    def visit(node: Expr, want: str) -> None:
        if node[0] == "$":
            if types.setdefault(node[1], want) != want:
                raise SkillRuntimeError("one hole used with two types")
        elif node[0] not in {"x", "int"}:
            for child, kind in zip(node[1:], PRIMITIVES[node[0]].args):
                visit(child, kind)
    visit(template, ret)
    return "".join(types[i] for i in range(len(types)))


def _subtrees(expr: Expr) -> Iterator[Expr]:
    yield expr
    if expr[0] not in {"x", "int", "$"}:
        for child in expr[1:]:
            yield from _subtrees(child)


def _generalise(a: Expr, b: Expr) -> tuple[Expr, int]:
    """Keep what two programs share. Differences, and the input list, become holes."""
    holes: dict[tuple[Expr, Expr], int] = {}

    def visit(p: Expr, q: Expr) -> Expr:
        if p == q and p[0] == "int":
            return p
        if p[0] == q[0] and p[0] not in {"x", "int"}:
            return (p[0], *[visit(c, d) for c, d in zip(p[1:], q[1:])])
        return ("$", holes.setdefault((p, q), len(holes)))
    return visit(a, b), len(holes)


def _match(template: Expr, expr: Expr) -> tuple[Expr, ...] | None:
    bound: dict[int, Expr] = {}

    def visit(t: Expr, e: Expr) -> bool:
        if t[0] == "$":
            return bound.setdefault(t[1], e) == e
        if t[0] in {"x", "int"}:
            return t == e
        return t[0] == e[0] and all(visit(c, d) for c, d in zip(t[1:], e[1:]))
    return tuple(bound[i] for i in range(len(bound))) if visit(template, expr) else None


def _shortest(expr: Expr, blocks: Mapping[str, Expr], memo: dict[Expr, tuple[int, Expr]]) -> tuple[int, Expr]:
    """The shortest way to write ``expr`` when each block counts as one step, and its length."""
    if expr[0] in {"x", "int", "$"}:
        return 1, expr
    if expr in memo:
        return memo[expr]
    options = [(expr[0], expr[1:])]
    options += [(name, args) for name, block in blocks.items()
                if block[0] == expr[0] and (args := _match(block, expr)) is not None]
    best: tuple[int, Expr] | None = None
    for name, args in options:
        below = [_shortest(arg, blocks, memo) for arg in args]
        cost = 1 + sum(c for c, _ in below)
        if best is None or cost < best[0]:
            best = cost, (name, *[part for _, part in below])
    if best is None:
        raise AssertionError("a program always has at least one form")
    memo[expr] = best
    return best


def _own_program(skill: Skill) -> Expr:
    """A saved solution with the numbers it was first solved with."""
    return fill(skill.body, (("x",), *[("int", k) for k in skill.replay[0][0][1:]]))


def _notice_habits(library: Library) -> None:
    """Record which steps saved solutions use, and what each step is given as an argument."""
    blocks = {skill.name: skill for skill in library.of_kind("block")}
    templates = {name: skill.body for name, skill in blocks.items()}
    memo: dict[Expr, tuple[int, Expr]] = {}
    uses: Counter[str] = Counter()
    habits: dict[tuple[str, int], set[str]] = defaultdict(set)
    for solution in library.of_kind("solution"):
        plain = _own_program(solution)
        parts = [part for form in (_shortest(plain, templates, memo)[1], plain) for part in _subtrees(form)
                 if part[0] not in {"x", "int"}]
        uses.update({part[0] for part in parts})
        for part in parts:
            for i, child in enumerate(part[1:]):
                habits[part[0], i].add(child[0])
    for usual in habits.values():
        # A block may stand wherever its own first step has stood.
        usual |= {name for name, skill in blocks.items() if skill.body[0] in usual}
    library.uses, library.habits = dict(uses), dict(habits)


def _claim(skill: Skill) -> str:
    return json.dumps({"kind": skill.kind, "holes": skill.holes, "ret": skill.ret, "body": to_json(skill.body),
                       "learned_from": list(skill.learned_from), "replay": _plain(skill.replay)},
                      separators=(",", ":"))


def _skill(kind: str, body: Expr, ret: str, sources: Iterable[str],
           replay: tuple[tuple[Any, Any], ...]) -> Skill:
    holes = _hole_types(body, ret)
    digest = hashlib.sha256(json.dumps([kind, holes, ret, to_json(body)]).encode()).hexdigest()[:16]
    skill = Skill(f"{kind}-{digest}", kind, holes, ret, body, tuple(sorted(sources))[:12], replay)
    while len(_claim(skill)) > MAX_CLAIM and len(skill.replay) > 1:
        skill = replace(skill, replay=skill.replay[:-1])
    return skill


def _solution_skill(task_id: str, program: Expr, examples: Sequence[Example]) -> Skill:
    """The whole program, with its input list and up to two of its numbers turned into holes."""
    numbers = list(dict.fromkeys(node for node in _subtrees(program) if node[0] == "int"))
    holes: dict[Expr, int] = {("x",): 0}
    if len(numbers) <= 2:
        holes.update({number: i for i, number in enumerate(numbers, 1)})

    def visit(node: Expr) -> Expr:
        if node in holes:
            return ("$", holes[node])
        return node if node[0] == "int" else (node[0], *[visit(child) for child in node[1:]])
    body = visit(program)
    if not any(node == ("$", 0) for node in _subtrees(body)):
        # A constant answer: keep the input hole so every solution is called the same way.
        body = ("concat", ("take", ("int", 0), ("$", 0)), body)
    args = [number[1] for number in holes if number != ("x",)]
    replay = tuple(((x, *args), y) for x, y in examples[:4])
    return _skill("solution", body, "L", [task_id], replay)


def _block_replay(body: Expr, ret: str, holes: str, uses: Sequence[tuple[tuple[Expr, ...], Sequence[Example]]],
                  ) -> tuple[tuple[Any, Any], ...]:
    if ret in FUNCTION_TYPES or set(holes) & FUNCTION_TYPES:
        return ()  # functions cannot be written to a file; the types and hash are still checked
    rows: list[tuple[Any, Any]] = []
    for args, examples in uses:
        for x, _ in examples[:2]:
            try:
                values = tuple(evaluate(arg, x) for arg in args)
                rows.append((values, evaluate(body, (), values)))
            except _ERRORS:
                continue
            if len(rows) == 4:
                return tuple(rows)
    return tuple(rows)


def learn(library: Library, solved: dict[str, tuple[Expr, Sequence[Example]]], *,
          max_new_blocks: int = 20) -> list[Skill]:
    """Add checked solutions, and the parts they share, to the library. Returns the new skills.

    ``solved`` maps a problem's id to its primitive-only program and its examples. Every program
    is run on those examples again here, so an unchecked one cannot enter the library.
    """
    added: list[Skill] = []
    for task_id, (program, examples) in solved.items():
        if return_type(program) != "L" or not examples or not _fits(program, examples):
            raise ValueError(f"The solution for {task_id!r} does not fit its examples.")
        library.solved[task_id] = (program, tuple(examples))
        if program == ("x",):
            continue
        skill = _solution_skill(task_id, program, examples)
        if skill.name not in library.skills:
            library.skills[skill.name] = skill
            added.append(skill)

    # Building blocks: greedy choice of the shared part that shortens the solved programs most.
    templates = {skill.name: skill.body for skill in library.of_kind("block")}
    where: dict[Expr, set[str]] = defaultdict(set)
    for task_id, (program, _) in library.solved.items():
        for part in _subtrees(program):
            if size(part) >= 3:
                where[part].add(task_id)
    parts = sorted(where, key=repr)
    holes_in: dict[Expr, int] = {}
    for i, a in enumerate(parts):
        for b in parts[i:]:
            if a[0] != b[0]:
                continue
            template, holes = _generalise(a, b)
            if holes <= MAX_HOLES and size(template) - holes >= 2:
                holes_in[template] = holes
    pool: list[tuple[Expr, str, set[str]]] = []
    for template in sorted(holes_in, key=repr):
        ret = PRIMITIVES[template[0]].ret
        try:
            _hole_types(template, ret)
        except SkillRuntimeError:
            continue
        users = {task for part in parts if part[0] == template[0] and _match(template, part) is not None
                 for task in where[part]}
        if len(users) >= MIN_TASKS:
            pool.append((template, ret, users))

    def shortest_all() -> dict[str, tuple[int, Expr]]:
        memo: dict[Expr, tuple[int, Expr]] = {}
        return {task: _shortest(program, templates, memo) for task, (program, _) in library.solved.items()}

    current = shortest_all()
    for _ in range(max_new_blocks):
        best: tuple[float, str, Expr, str, set[str]] | None = None
        for template, ret, users in pool:
            if template in templates.values():
                continue
            memo: dict[Expr, tuple[int, Expr]] = {}
            trial = {**templates, "new": template}
            saved = [current[t][0] - _shortest(library.solved[t][0], trial, memo)[0] for t in users]
            if sum(1 for s in saved if s > 0) < MIN_TASKS:
                continue
            gain = sum(saved) - BLOCK_PRICE * size(template) - HOLE_PRICE * holes_in[template]
            if gain > 0 and (best is None or (gain, repr(template)) > (best[0], best[1])):
                best = (gain, repr(template), template, ret, users)
        if best is None:
            break
        _, _, template, ret, users = best
        uses = [(args, library.solved[t][1]) for t in sorted(users)
                for part in _subtrees(library.solved[t][0]) if (args := _match(template, part)) is not None]
        skill = _skill("block", template, ret, users,
                       _block_replay(template, ret, _hole_types(template, ret), uses))
        templates[skill.name] = template
        library.skills[skill.name] = skill
        added.append(skill)
        current = shortest_all()
    _notice_habits(library)
    return added


# --- checking and storage -----------------------------------------------------------------------

def _plain(value: Any) -> Any:
    return [_plain(v) for v in value] if isinstance(value, tuple) else value


def _frozen(value: Any) -> Any:
    return tuple(_frozen(v) for v in value) if isinstance(value, list) else value


def verify(skill: Skill) -> None:
    """Raise unless the skill's name, types and saved examples all still hold."""
    if skill.kind not in {"solution", "block"} or skill != _skill(
            skill.kind, skill.body, skill.ret, skill.learned_from, skill.replay):
        raise SkillRuntimeError("skill does not match its name")
    if return_type(skill.body, holes=skill.holes) != skill.ret:
        raise SkillRuntimeError("skill has the wrong type")
    if skill.kind == "solution" and (not skill.replay or skill.holes[:1] != "L" or set(skill.holes[1:]) - {"I"}):
        raise SkillRuntimeError("a solution needs saved examples and an input list")
    for args, expected in skill.replay:
        if len(args) != len(skill.holes) or evaluate(skill.body, (), args) != expected:
            raise SkillRuntimeError("skill no longer gives its saved answer")


def save(library: Library, path: Path = DEFAULT_SKILL_PATH) -> int:
    """Store skills that are not stored yet, each with a hash of its evidence. Returns how many."""
    known = {entry["topic_key"] for entry in _entries(path)}
    written = 0
    for skill in library.skills.values():
        verify(skill)
        topic = f"skill/program/{skill.name}"
        if topic in known:
            continue
        text = _claim(skill)
        gm.record_memory(kind="skill", topic_key=topic, claim=text, confidence=1.0,
                         provenance=f"skill-library:sha256:{hashlib.sha256(text.encode()).hexdigest()}",
                         memory_path=path)
        written += 1
    return written


def _entries(path: Path) -> list[dict[str, Any]]:
    found = gm.retrieve_memories("", kinds={"skill"}, active_only=True, limit=100_000, memory_path=path)
    return [e for e in found["entries"] if str(e.get("topic_key", "")).startswith("skill/program/")]


def load(path: Path = DEFAULT_SKILL_PATH) -> tuple[Library, list[str]]:
    """Load every skill that still passes its checks. Also returns the topics that were refused."""
    library, refused = Library(), []
    for entry in _entries(path):
        topic = str(entry["topic_key"])
        try:
            text = str(entry["claim"])
            if entry.get("provenance") != f"skill-library:sha256:{hashlib.sha256(text.encode()).hexdigest()}":
                raise SkillRuntimeError("evidence hash does not match")
            data = json.loads(text)
            skill = Skill(topic.removeprefix("skill/program/"), data["kind"], data["holes"], data["ret"],
                          from_json(data["body"]), tuple(data["learned_from"]), _frozen(data["replay"]))
            verify(skill)
        except (KeyError, TypeError, ValueError, IndexError, RecursionError):
            refused.append(topic)
            continue
        library.skills[skill.name] = skill
        if skill.kind == "solution":
            examples = tuple((args[0], answer) for args, answer in skill.replay)
            library.solved[skill.learned_from[0]] = (_own_program(skill), examples)
    _notice_habits(library)
    return library, refused

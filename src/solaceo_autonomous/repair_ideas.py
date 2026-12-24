"""Small changes that might fix a crash, written by rules from where and how the code failed. No model.

``ideas`` gets the error, the project's own lines on the way to it and the source files, and returns whole changed files,
the most specific kinds of change first. Nothing here says that a change is right: ``repair_bench`` tries each one in a copy.

Only the standard library, because this file is also copied into the project's own environment.
"""
from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass

MAX_FRAMES = 4
SWAPS = {ast.Lt: ("<=",), ast.LtE: ("<",), ast.Gt: (">=",), ast.GtE: (">",), ast.Eq: ("!=",), ast.NotEq: ("==",),
         ast.Is: ("is not",), ast.IsNot: ("is",), ast.In: ("not in",), ast.NotIn: ("in",)}


@dataclass(frozen=True)
class Error:
    kind: str  # "ValueError"
    message: str
    frames: tuple[tuple[str, int], ...]  # (file, line) in the project, where it was raised last


@dataclass(frozen=True)
class Idea:
    rank: int  # lower: says more about the cause, and hides less
    words: str
    file: str
    source: str


class _File:
    def __init__(self, name: str, source: str) -> None:
        self.name, self.lines, self.tree = name, source.splitlines(keepends=True), ast.parse(source)
        self.parent = {child: node for node in ast.walk(self.tree) for child in ast.iter_child_nodes(node)}

    def text(self, node: ast.AST) -> str:
        return ast.get_source_segment("".join(self.lines), node) or ""

    def swap(self, node: ast.expr, new: str) -> str:
        """The file with one expression written differently."""
        first, last = node.lineno - 1, (node.end_lineno or node.lineno) - 1
        head = self.lines[first].encode()[:node.col_offset].decode()
        tail = self.lines[last].encode()[node.end_col_offset:].decode()
        return "".join([*self.lines[:first], head + new + tail, *self.lines[last + 1:]])

    def wrap(self, first: ast.stmt, last: ast.stmt, before: str, after: str = "") -> str:
        """The file with some statements one level deeper, under ``before`` and followed by ``after``."""
        start, end = first.lineno - 1, last.end_lineno or last.lineno
        pad = " " * first.col_offset
        deeper = ["    " + line if line.strip() else line for line in self.lines[start:end]]
        if not deeper[-1].endswith("\n"):
            deeper[-1] += "\n"
        put = "".join(pad + line + "\n" for line in after.splitlines())
        return "".join([*self.lines[:start], pad + before + "\n", *deeper, put, *self.lines[end:]])

    def insert(self, at: int, pad: int, text: str) -> str:
        return "".join([*self.lines[:at], *(" " * pad + line + "\n" for line in text.splitlines()), *self.lines[at:]])

    def statement(self, line: int) -> ast.stmt | None:
        """The smallest statement around a line."""
        around = [n for n in ast.walk(self.tree) if isinstance(n, ast.stmt) and n.lineno <= line <= (n.end_lineno or n.lineno)]
        return min(around, key=lambda n: ((n.end_lineno or n.lineno) - n.lineno, -n.col_offset), default=None)

    def function(self, node: ast.AST) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
        while node in self.parent:
            node = self.parent[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node
        return None

    def in_loop(self, node: ast.AST) -> bool:
        while node in self.parent and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node = self.parent[node]
            if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
                return True
        return False

    def block(self, node: ast.stmt) -> list[ast.stmt]:
        """The statements that ``node`` stands among."""
        return next(v for _, v in ast.iter_fields(self.parent[node]) if isinstance(v, list) and node in v)


def _targets(node: ast.stmt) -> list[str]:
    found = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, (ast.AugAssign, ast.AnnAssign)) else []
    return [n.id for t in found for n in ast.walk(t) if isinstance(n, ast.Name)]


def _with_users(file: _File, node: ast.stmt) -> ast.stmt:
    """The last of the following statements that only make sense if ``node`` was carried out."""
    block, made, last = file.block(node), set(_targets(node)), node
    for later in block[block.index(node) + 1:]:
        if not isinstance(later, ast.Assign) or not made & {n.id for n in ast.walk(later.value) if isinstance(n, ast.Name)}:
            break
        made |= set(_targets(later))
        last = later
    return last


def _own(node: ast.stmt) -> Iterator[ast.expr]:
    """The expressions of a statement, without those of the statements inside it."""
    todo = [n for n in ast.iter_child_nodes(node) if not isinstance(n, ast.stmt)]
    while todo:
        n = todo.pop(0)
        if isinstance(n, ast.expr):
            yield n
        todo += [c for c in ast.iter_child_nodes(n) if not isinstance(c, ast.stmt)]


def _set_before(file: _File, node: ast.stmt, name: str) -> bool:
    function = file.function(node)
    if function is None:
        return False
    given = {a.arg for a in [*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs]}
    return name in given or any(isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id == name and n.lineno < node.lineno
                                for n in ast.walk(function))


def _missing_attribute(error: Error, files: dict[str, _File]) -> Iterator[Idea]:
    """A class that never sets what its base class sets."""
    if not (m := re.search(r"'(\w+)' object has no attribute '(\w+)'", error.message)):
        return
    classes = [(f, n) for f in files.values() for n in ast.walk(f.tree) if isinstance(n, ast.ClassDef)]

    def start(node: ast.ClassDef) -> ast.FunctionDef | None:
        return next((n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"), None)

    for file, node in classes:
        if node.name != m[1] or not (init := start(node)):
            continue
        names, bases = {b.id for b in node.bases if isinstance(b, ast.Name)}, []
        while found := [(f, n) for f, n in classes if n.name in names and (f, n) not in bases]:
            bases += found
            names = {b.id for _, n in found for b in n.bases if isinstance(b, ast.Name)}
        for base_file, base in bases:
            for n in ast.walk(start(base) or ast.Module([], [])):
                if isinstance(n, ast.Assign) and any(isinstance(t, ast.Attribute) and t.attr == m[2] for t in n.targets) and \
                        isinstance(n.value, (ast.Constant, ast.List, ast.Dict, ast.Tuple)):
                    yield Idea(0, f"{m[1]} sets {m[2]} itself, as {base.name} does", file.name,
                               file.insert(init.end_lineno or init.lineno, init.body[0].col_offset,
                                           f"self.{m[2]} = {base_file.text(n.value)}"))


def _guards(error: Error, file: _File, node: ast.stmt) -> Iterator[Idea]:
    """Leave out a step that cannot be done with an empty or missing value."""
    seen = set()
    for n in _own(node):
        empty = error.kind == "IndexError" and isinstance(n, ast.Subscript)
        missing = "NoneType" in error.message and isinstance(n, (ast.Subscript, ast.Attribute))
        if not (empty or missing) or not isinstance(n, (ast.Subscript, ast.Attribute)) or not isinstance(n.value, (ast.Name, ast.Attribute)):
            continue
        thing = file.text(n.value)
        if thing in seen:
            continue
        seen.add(thing)
        test = thing if empty else f"{thing} is not None"
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.Expr)):
            yield Idea(1, f"only when {test}", file.name, file.wrap(node, _with_users(file, node), f"if {test}:"))
        if file.function(node):
            unless = f"not {thing}" if empty else f"{thing} is None"
            leave = "continue" if file.in_loop(node) else "return None"
            yield Idea(3, f"{leave} when {unless}", file.name, file.insert(node.lineno - 1, node.col_offset, f"if {unless}:\n    {leave}"))
        if isinstance(node, (ast.If, ast.While)):
            yield Idea(1, f"the condition also needs {test}", file.name, file.swap(node.test, f"{test} and ({file.text(node.test)})"))


def _lookups(error: Error, file: _File, node: ast.stmt) -> Iterator[Idea]:
    for n in _own(node):
        if error.kind == "KeyError" and isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Load):
            yield Idea(2, "a missing key gives None", file.name, file.swap(n, f"{file.text(n.value)}.get({file.text(n.slice)})"))
        if error.kind == "AttributeError" and isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) and f"'{n.attr}'" in error.message:
            yield Idea(2, f"a missing {n.attr} gives None", file.name, file.swap(n, f'getattr({file.text(n.value)}, "{n.attr}", None)'))
        if isinstance(n, ast.Call) and (m := re.search(r"unexpected keyword argument '(\w+)'", error.message)):
            for k in n.keywords:
                if k.arg == m[1]:
                    rest = [file.text(a) for a in n.args] + [f"{o.arg}={file.text(o.value)}" if o.arg else f"**{file.text(o.value)}"
                                                             for o in n.keywords if o is not k]
                    yield Idea(2, f"does not pass {m[1]}", file.name, file.swap(n, f"{file.text(n.func)}({', '.join(rest)})"))
        if error.kind == "TypeError" and re.search(r"\bstr\b", error.message) and isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            for side in (n.left, n.right):
                yield Idea(3, "makes it text first", file.name, file.swap(side, f"str({file.text(side)})"))


def _catches(error: Error, file: _File, node: ast.stmt) -> Iterator[Idea]:
    """Go on without the value when the step reports that there is none."""
    if not re.fullmatch(r"[A-Z]\w+", error.kind) or error.kind == "AssertionError":
        return
    head = f"except {error.kind}:"
    if isinstance(node, ast.Assign) and (names := _targets(node)):
        if all(_set_before(file, node, name) for name in names):
            yield Idea(4, f"keeps the earlier value on {error.kind}", file.name, file.wrap(node, node, "try:", f"{head}\n    pass"))
        elif len(names) == 1:
            yield Idea(6, f"no value on {error.kind}", file.name, file.wrap(node, node, "try:", f"{head}\n    {names[0]} = None"))
    elif isinstance(node, ast.Return):
        yield Idea(6, f"returns None on {error.kind}", file.name, file.wrap(node, node, "try:", f"{head}\n    return None"))
    elif isinstance(node, ast.Expr):
        yield Idea(6, f"goes on after {error.kind}", file.name, file.wrap(node, node, "try:", f"{head}\n    pass"))


def _conditions(file: _File, node: ast.stmt) -> Iterator[Idea]:
    """The nearest conditions, asked a little differently."""
    tests: list[ast.expr] = []
    at: ast.AST | None = node
    while at is not None and not isinstance(at, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        if isinstance(at, (ast.If, ast.While)):
            tests.append(at.test)
        at = file.parent.get(at)
    if isinstance(node, ast.stmt) and node in file.parent:
        block = file.block(node)
        tests += [n.test for n in block[:block.index(node)] if isinstance(n, ast.If)]
    for test in tests:
        yield from _condition(file, test)


def _condition(file: _File, test: ast.expr) -> Iterator[Idea]:
    text = file.text(test)
    if isinstance(test, (ast.Name, ast.Attribute)):
        yield Idea(5, f"{text} counts unless it is None", file.name, file.swap(test, f"{text} is not None"))
    for n in ast.walk(test):
        if isinstance(n, ast.Compare) and len(n.ops) == 1:
            left, right = file.text(n.left), file.text(n.comparators[0])
            if right == "None":
                yield Idea(5, f"an empty {left} counts as none", file.name,
                           file.swap(n, f"not {left}" if isinstance(n.ops[0], ast.Is) else left))
            for op in SWAPS.get(type(n.ops[0]), ()):
                yield Idea(7, f"{left} {op} {right}", file.name, file.swap(n, f"{left} {op} {right}"))


def ideas(error: Error, sources: dict[str, str]) -> list[Idea]:
    """Changes to try, best first. Only files that parse are read, and only changes that parse are returned."""
    files = {}
    for name, source in sources.items():
        try:
            files[name] = _File(name, source)
        except (SyntaxError, ValueError):
            continue
    found = list(_missing_attribute(error, files))
    for depth, (name, line) in enumerate(list(reversed(error.frames))[:MAX_FRAMES]):
        file = files.get(name)
        node = file.statement(line) if file else None
        if file is None or node is None or node not in file.parent:
            continue
        for part in (_guards(error, file, node), _lookups(error, file, node), _catches(error, file, node), _conditions(file, node)):
            found += [Idea(i.rank * 10 + depth, i.words, i.file, i.source) for i in part]
    out, seen = [], set()
    for idea in sorted(found, key=lambda i: i.rank):
        try:
            ast.parse(idea.source)
        except SyntaxError:
            continue
        if idea.source not in seen and idea.source != sources[idea.file]:
            seen.add(idea.source)
            out.append(idea)
    return out


def other_conditions(name: str, line: int, source: str) -> list[Idea]:
    """The conditions of the function around a line, asked a little differently, the nearest first."""
    file = _File(name, source)
    node = file.statement(line)
    function = file.function(node) if node else None
    if function is None:
        return []
    found = [i for n in sorted((n for n in ast.walk(function) if isinstance(n, (ast.If, ast.While))), key=lambda n: abs(n.lineno - line))
             for i in _condition(file, n.test)]
    return sorted({i.source: i for i in found}.values(), key=lambda i: i.rank)

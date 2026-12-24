"""Check proposed code fixes without a model.

From the bug report alone this module builds probe programs (the report's own example plus many
small variations of it), runs them on the original code and on every proposed fix, and compares what
each one does. No reference fix and no hidden test is used.
"""

from __future__ import annotations

import ast
import json
import math
import random
import re
import subprocess
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TypeGuard

WORKER = Path(__file__).with_name("repair_probe_worker.py")
TEST_WORKER = Path(__file__).with_name("repair_test_worker.py")

_PROMPT = re.compile(r"^\s*(?:>>>?|In\s*\[\d+\]:)\s?(.*)$")
_CONTINUE = re.compile(r"^\s*(?:\.\.\.+:?)\s?(.*)$")
_FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
_INLINE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
_WORD = re.compile(r"[A-Za-z_][A-Za-z_0-9]{2,}")
_INTEGERS = (0, 1, 2, 3, 5, -1)
_OPERATORS: tuple[type[ast.operator], ...] = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)


def parses(code: str) -> bool:
    try:
        return bool(ast.parse(code).body)
    except (SyntaxError, ValueError):
        return False


def _session(text: str) -> str:
    """Collect the statements typed at ``>>>`` or ``In [1]:`` prompts, dropping ones that do not parse."""
    statements: list[str] = []
    for line in text.splitlines():
        prompt, more = _PROMPT.match(line), _CONTINUE.match(line)
        if prompt:
            statements.append(prompt.group(1))
        elif more and statements:
            statements[-1] += "\n" + more.group(1)
    kept = [s.strip("\n") for s in statements if s.strip() and not s.lstrip().startswith(("%", "!"))]
    return "\n".join(s for s in kept if parses(s))


def _shows_something(code: str) -> bool:
    return any(isinstance(n, ast.Call | ast.BinOp) for n in ast.walk(ast.parse(code)))


def _parsing_lines(block: str) -> str:
    """Keep the lines of a mixed code-and-output block that are complete statements on their own."""
    lines = [line for line in block.splitlines() if line[:1].strip() and parses(line)]
    return "\n".join(line for line in lines if "=" in line or "import " in line or _shows_something(line))


def extract_programs(report: str) -> list[str]:
    """Return the runnable example programs in a bug report."""
    report = report.replace("\r\n", "\n").replace("\xa0", " ")
    programs = [_session(report)]
    for block in _FENCE.findall(report):
        if not re.search(r"^\s*(>>|In\s*\[)", block, re.MULTILINE):
            programs.append(block.strip("\n") if parses(block) else _parsing_lines(block))
    programs += _INLINE.findall(re.sub(_FENCE, "", report))
    # A lone word such as a file name parses as Python but shows nothing about the bug.
    unique = dict.fromkeys(p.strip("\n") for p in programs)
    return [p for p in unique if p.strip() and parses(p) and _shows_something(p)][:8]


def programs_from_tests(source: str, report: str, limit: int) -> list[str]:
    """Turn the existing assertions closest to the report into programs that show a value.

    Each program is the test's own set-up plus one assertion, with ``assert a == b`` reduced to ``a``
    so the program shows what the code does and does not take the old expectation as correct.
    """
    module = ast.parse(source)
    imports = [n for n in module.body if isinstance(n, ast.Import | ast.ImportFrom)]
    shared = [n for n in module.body if isinstance(n, ast.Assign)]
    wanted = set(_WORD.findall(report))
    tests = [n for n in module.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    common = Counter(word for test in tests for word in set(_WORD.findall(ast.unparse(test))))
    found: list[tuple[float, int, str]] = []
    for test in tests:
        setup: list[ast.stmt] = []
        for node in test.body:
            if not isinstance(node, ast.Assert):
                if isinstance(node, ast.Assign | ast.Import | ast.ImportFrom | ast.FunctionDef):
                    setup.append(node)
                continue
            shown = node.test.left if isinstance(node.test, ast.Compare) else node.test
            words = set(_WORD.findall(ast.unparse(node))) & wanted
            score = sum(1 / common[word] for word in words)
            if score:
                body: list[ast.stmt] = [*imports, *shared, *setup, ast.Expr(shown)]
                found.append((-score, len(found), ast.unparse(ast.Module(body, []))))
    return list(dict.fromkeys(program for _score, _order, program in sorted(found)))[:limit]


def called_names(programs: Sequence[str]) -> list[str]:
    """Return plain names that the programs call or mention, for finding their siblings."""
    return sorted({n.id for p in programs for n in ast.walk(ast.parse(p)) if isinstance(n, ast.Name)})


def _drop_first(node: ast.Dict) -> None:
    del node.keys[0], node.values[0]


def _edits(tree: ast.AST, siblings: dict[str, list[str]], extra: tuple[Sequence[str], Sequence[int]] = ((), ()),
           wide: bool = False) -> list[Callable[[], None]]:
    """List every single small change that can be made to this syntax tree, as in-place edits.

    ``extra`` holds strings and numbers from the report to try too. ``wide`` also drops keyword
    arguments, dictionary entries and list items, and tries None, which suits library calls better than formulas.
    """
    edits: list[Callable[[], None]] = []
    texts = sorted({n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)})

    texts = [*texts, *extra[0]]

    def put(node: ast.AST, name: str, value: object) -> None:
        edits.append(lambda: setattr(node, name, value))

    def swap(node: ast.BinOp) -> None:
        node.left, node.right = node.right, node.left

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and type(node.value) is int:
            for number in sorted({*_INTEGERS, *extra[1], node.value + 1} - {node.value}):
                put(node, "value", number)
        elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
            put(node, "value", not node.value)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            for text in sorted({*texts, ""} - {node.value}):
                put(node, "value", text)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            for other in siblings.get(node.id, []):
                put(node, "id", other)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, _OPERATORS):
            for kind in _OPERATORS:
                if not isinstance(node.op, kind):
                    put(node, "op", kind())
            edits.append(partial(swap, node))
        elif isinstance(node, ast.Call) and len(node.args) > 1:
            put(node, "args", [node.args[1], node.args[0], *node.args[2:]])
            put(node, "args", node.args[:-1])
        if wide and isinstance(node, ast.Call):
            for i in range(len(node.keywords)):
                put(node, "keywords", node.keywords[:i] + node.keywords[i + 1:])
                put(node.keywords[i], "value", ast.Constant(None))
        elif wide and isinstance(node, ast.List | ast.Tuple) and isinstance(node.ctx, ast.Load) and node.elts:
            put(node, "elts", [])
            put(node, "elts", node.elts[:-1])
            put(node, "elts", node.elts[::-1])
        elif wide and isinstance(node, ast.Dict) and node.keys:
            edits.append(partial(_drop_first, node))
    return edits


def vary(program: str, siblings: dict[str, list[str]], limit: int, seed: int = 0) -> list[str]:
    """Return up to ``limit`` programs, each one small change away from ``program``."""
    rng = random.Random(seed)
    count = len(_edits(ast.parse(program), siblings))
    order = rng.sample(range(count), count)
    made: dict[str, None] = {}
    for index in order:
        if len(made) >= limit:
            break
        tree = ast.parse(program)
        _edits(tree, siblings)[index]()
        try:
            changed = ast.unparse(tree)
        except (ValueError, RecursionError):
            continue
        if changed != ast.unparse(ast.parse(program)) and parses(changed):
            made[changed] = None
    return list(made)


# ---- Probes made from the project's own tests -------------------------------------------------------

PROBE_MARK = "__probe"
NOTE = "__probe_note__"
_KEEP_CALL = re.compile(r"raises|warns|logs", re.IGNORECASE)


def literals(text: str) -> tuple[list[str], list[int]]:
    """Return the short strings and small whole numbers written in a bug report."""
    strings = [a or b for a, b in re.findall(r"'([^'\n]{1,30})'|\"([^\"\n]{1,30})\"", text)]
    numbers = [int(n) for n in re.findall(r"(?<![\w.])-?\d{1,4}(?![\w.])", text)]
    return list(dict.fromkeys(strings))[:12], list(dict.fromkeys(numbers))[:8]


def _old_lines(source: Sequence[str], hunk: str, start: int) -> set[int]:
    """Return the line numbers in the original that a hunk changes; it may sit some lines from ``start``."""
    body = [line for line in hunk.splitlines() if line[:1] in (" ", "-", "+", "")]
    old = [line[1:] for line in body if line[:1] != "+"]
    places = [i for i in range(len(source) - len(old) + 1) if list(source[i:i + len(old)]) == old]
    line = min(places, key=lambda i: abs(i + 1 - start), default=start - 1) + 1
    changed = set()
    for text in body:
        if text[:1] in ("-", "+"):
            changed.add(line)
        if text[:1] != "+":
            line += 1
    return changed


def changed_functions(fix: str, files: dict[str, str]) -> dict[str, set[str]]:
    """Return, per original file (path to source), the innermost functions a diff changes."""
    found: dict[str, set[str]] = {}
    for part in re.split(r"(?m)^(?:diff --git .*\n(?:(?!---).*\n)*)?--- ", fix):
        new = re.search(r"(?m)^\+\+\+ (?:b/)?(\S+)", part)
        if not new or new[1] not in files:
            continue
        source = files[new[1]]
        defs = [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]
        pieces = re.split(r"(?m)^@@ -(\d+).*@@.*\n", part)
        for start, hunk in zip(pieces[1::2], pieces[2::2], strict=True):
            for line in _old_lines(source.splitlines(), hunk, int(start)):
                around = [n for n in defs if n.lineno <= line <= (n.end_lineno or 0)]
                if around:
                    found.setdefault(new[1], set()).add(max(around, key=lambda n: n.lineno).name)
    return found


def _path_words(path: str) -> set[str]:
    """Return the words of a path or a name, without plural endings and words that say nothing."""
    words = re.split(r"[/_.\W]+|(?<=[a-z])(?=[A-Z])", path)
    return {w.lower().rstrip("s") for w in words if len(w) > 2} - {"test", "init", "core", "src", "the", "and", "for"}


def related_tests(files: dict[str, str], touched: Sequence[str], names: set[str], report: str, limit: int) -> list[str]:
    """Rank test files (path to source) by how much they have to do with the changed code.

    ``touched`` are the changed source files, ``names`` the changed functions and classes. Works on any
    layout: tests beside the code, in one folder, or in one folder per feature.
    """
    total = len(files)
    counts = {file: Counter(_WORD.findall(source)) for file, source in files.items()}
    spread = Counter(word for count in counts.values() for word in count)
    mean = sum(sum(count.values()) for count in counts.values()) / max(1, total)
    paths = {file: _path_words(file) for file in files}
    path_spread = Counter(word for words in paths.values() for word in words)
    same_name = Counter(Path(file).stem for file in files)
    wanted = {word: 1.0 for word in _WORD.findall(report)} | {name: 3.0 for name in names if not name.startswith("__")}
    stems = {Path(f).stem.strip("_") if Path(f).stem != "__init__" else Path(f).parent.name for f in touched}
    # How strongly each word speaks for a path: words of the changed files most, then of the names, then of the report.
    hints = dict.fromkeys(_path_words(report), 0.4)
    hints |= dict.fromkeys(set().union(*map(_path_words, names)), 1.0)
    hints |= dict.fromkeys({w for f in touched for w in _path_words(f.partition("/")[2])}, 1.0)
    scores = {}
    for file, count in counts.items():
        size = 1.2 * (0.25 + 0.75 * sum(count.values()) / mean)
        score = sum(weight * math.log(1 + total / spread[word]) * count[word] * 2.2 / (count[word] + size)
                    for word, weight in wanted.items() if word in count)
        for stem in stems:
            if Path(file).stem in (f"test_{stem}", f"{stem}_test"):
                score += 4 * math.log(1 + total / same_name[Path(file).stem])
        score += sum(2 * hints[word] * math.log(total / path_spread[word]) for word in paths[file] if word in hints)
        scores[file] = score
    return sorted((f for f in scores if scores[f] > 0), key=lambda f: (-scores[f], f))[:limit]


class _Record(ast.NodeTransformer):
    """Turn each check in a test into a note of the values it looks at, so that nothing stops the test."""

    @staticmethod
    def _note(values: Sequence[ast.expr]) -> list[ast.stmt]:
        empty = ast.arguments([], [], None, [], [], None, [])
        return [ast.Expr(ast.Call(ast.Name(NOTE, ast.Load()), [ast.Lambda(empty, value)], []))
                for value in values if not isinstance(value, ast.Constant | ast.Starred)]

    def visit_Assert(self, node: ast.Assert) -> list[ast.stmt] | ast.stmt:
        test = node.test
        if isinstance(test, ast.Compare) and not any(isinstance(op, ast.In | ast.NotIn) for op in test.ops):
            return self._note([test.left, *test.comparators]) or ast.Pass()
        return self._note([test]) or ast.Pass()

    def visit_Expr(self, node: ast.Expr) -> list[ast.stmt] | ast.stmt:
        call = node.value
        if isinstance(call, ast.Call):
            name = getattr(call.func, "attr", getattr(call.func, "id", ""))
            if name.startswith("assert") and not _KEEP_CALL.search(name):
                return self._note(call.args) or ast.Pass()
        return node


def _is_test(node: ast.AST) -> TypeGuard[ast.FunctionDef | ast.AsyncFunctionDef]:
    return isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test")


def _only_test(source: str) -> ast.FunctionDef | ast.AsyncFunctionDef:
    node = ast.parse(source).body[0]
    assert isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    return node


def recording_tests(source: str, report: str, names: set[str], limit: int, each: int, seed: int = 0,
                    reach: dict[str, float] | None = None) -> str:
    """Return the test file rewritten to record values, with the closest tests also in varied forms.

    The ``limit`` tests with most in common with the report and the changed ``names`` are kept, each as
    written and in ``each`` versions with one small change. ``reach`` says how strongly each test was seen to
    run the changed code, and comes first when given. They stay inside their class and module, so
    fixtures, parameters, databases and set-up work as they do for the real test.
    """
    module = ast.parse(source)
    homes: list[ast.Module | ast.ClassDef] = [module, *(n for n in module.body if isinstance(n, ast.ClassDef))]
    tests = [(home, node) for home in homes for node in home.body if _is_test(node)]
    texts = [set(_WORD.findall(f"{getattr(home, 'name', '')} {ast.unparse(node)}")) for home, node in tests]
    common = Counter(word for words in texts for word in words)
    wanted = {word: 1.0 for word in _WORD.findall(report)} | {name: 3.0 for name in names}
    scores = [sum(weight / common[w] ** 0.5 for w, weight in wanted.items() if w in words) for words in texts]
    if reach:
        top = max(scores, default=0) or 1
        scores = [reach.get(node.name, 0) + scores[i] / top for i, (_, node) in enumerate(tests)]
    order = sorted((i for i in range(len(tests)) if scores[i] > 0), key=lambda i: (-scores[i], i))[:limit]
    extra = literals(report)
    keep: dict[int, list[ast.stmt]] = {id(home): [] for home in homes}
    for rank, i in enumerate(order):
        home, node = tests[i]
        original = ast.unparse(node)
        rng = random.Random(f"{seed}:{rank}")
        # Only the body is varied: a bad change in a decorator would stop the whole file from loading.
        count = len(_edits(ast.Module(node.body, []), {}, extra, wide=True))
        versions = [original]
        for index in rng.sample(range(count), count):
            if len(versions) > each:
                break
            copy = _only_test(original)
            _edits(ast.Module(copy.body, []), {}, extra, wide=True)[index]()
            try:
                changed = ast.unparse(copy)
            except (ValueError, RecursionError):
                continue
            if changed not in versions and parses(changed):
                versions.append(changed)
        for number, version in enumerate(versions):
            copy = _Record().visit(_only_test(version))
            copy.name = f"{node.name}{PROBE_MARK}{number}"
            keep[id(home)].append(copy)
    for home in homes:
        home.body = [n for n in home.body if not _is_test(n)] + keep[id(home)] or [ast.Pass()]
    return ast.unparse(ast.fix_missing_locations(module)) if order else ""


def known_imports(sources: Sequence[str]) -> dict[str, str]:
    """Map each name that test files import to the import line most of them use for it."""
    lines: dict[str, Counter[str]] = {}
    for source in sources:
        for node in ast.parse(source).body:
            if isinstance(node, ast.Import | ast.ImportFrom) and not getattr(node, "level", 0):
                for item in node.names:
                    if item.name != "*":
                        name = item.asname or item.name.split(".")[0]
                        one = ast.Import([item]) if isinstance(node, ast.Import) else ast.ImportFrom(node.module, [item], 0)
                        lines.setdefault(name, Counter())[ast.unparse(one)] += 1
    return {name: count.most_common(1)[0][0] for name, count in lines.items()}


def add_imports(program: str, known: dict[str, str]) -> str:
    """Add the imports an example left out, taken from how the project's own tests import those names."""
    nodes = list(ast.walk(ast.parse(program)))
    made = {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    made |= {(a.asname or a.name).split(".")[0] for n in nodes if isinstance(n, ast.Import | ast.ImportFrom) for a in n.names}
    made |= {n.name for n in nodes if isinstance(n, ast.FunctionDef | ast.ClassDef)}
    used = {n.id for n in nodes if isinstance(n, ast.Name)} - made
    return "\n".join([*sorted(known[name] for name in used if name in known), program])


def add_test_notes(result: dict, notes: dict, names: Sequence[str]) -> dict:
    """Join what the recording tests saw to the probe results, one row per test in ``names``."""
    return {**result, "probes": [*result.get("probes", []), *(notes.get(name) for name in names)]}


def steady(first: dict, second: dict) -> list[int]:
    """Return the probes that show the same thing twice on the same code; the others are noise."""
    return [i for i, (a, b) in enumerate(zip(first["probes"], second["probes"], strict=True)) if a is not None and a == b]


def run_worker(command: Sequence[str], job: dict, timeout: float = 240, worker: Path = WORKER) -> dict:
    """Run one job; ``command`` is the sandbox prefix ending in the target's Python."""
    try:
        done = subprocess.run([*command, str(worker)], input=json.dumps(job), capture_output=True,
                              text=True, timeout=timeout, check=False)
        return json.loads(done.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        return {"broken": "worker"}


@dataclass
class Verdict:
    """What the checks found for one fix. ``reasons`` is empty when nothing speaks against it."""

    reasons: list[str] = field(default_factory=list)
    agreement: float = 0.0
    backing: int = 0
    visible: bool = False

    @property
    def rejected(self) -> bool:
        return bool(self.reasons)


def broken_tests(before: dict, after: dict) -> set[str]:
    """Return existing tests that passed on the original code and fail with the fix."""
    return {name for name, status in before["tests"].items()
            if status == "pass" and after["tests"].get(name, "pass").startswith("fail")}


def changes_something(before: dict, after: dict) -> bool:
    """True when at least one probe behaves differently from the original code."""
    pairs = zip(before["probes"], after["probes"], strict=True)
    return any(a is not None and b is not None and a != b for a, b in pairs)


def agreement(results: Sequence[dict]) -> list[float]:
    """Score each fix by how often the others behave the same, on probes where the fixes differ."""
    totals = [0.0] * len(results)
    used = 0
    for row in zip(*(result["probes"] for result in results), strict=True):
        seen = [None if shown is None else json.dumps(shown) for shown in row]
        votes = Counter(shown for shown in seen if shown is not None)
        if len(votes) < 2:
            continue
        used += 1
        for position, shown in enumerate(seen):
            if shown is not None:
                totals[position] += (votes[shown] - 1) / (len(results) - 1)
    return [total / used if used else 1.0 for total in totals]


def _edit_words(fix: str) -> frozenset[str]:
    """Return the words and signs that a diff adds or removes, each with its + or -."""
    lines = [line for line in fix.splitlines() if line[:1] in ("+", "-") and line[:3] not in ("+++", "---")]
    return frozenset(line[0] + word for line in lines
                     for word in re.findall(r"\w+|[^\w\s]+", re.sub(r"#.*", "", line[1:])))


def likeness(fixes: Sequence[str]) -> list[float]:
    """Score each fix by how much of its edit the others share, from 0 to 1 on average."""
    words = [_edit_words(fix) for fix in fixes]
    return [sum(len(a & b) / max(1, len(a | b)) for j, b in enumerate(words) if j != i) / max(1, len(words) - 1)
            for i, a in enumerate(words)]


def choose(before: dict, results: Sequence[dict], fixes: Sequence[str]) -> tuple[int | None, list[Verdict]]:
    """Pick the best of several fixes to the same bug, or None when every one is rejected.

    A right fix often breaks an old test that had the bug written into it, so a broken test counts
    against a fix only when most of the other fixes do not break it too. Changing nothing counts only
    when two other sound fixes change something: a single one may just be wrong in a visible way. Fixes
    that behave alike are told apart by how many are the same edit, then by how much of it the others
    share. ``visible`` is False on the winner when the probes cannot see the bug: its agreement score then
    means nothing.
    """
    verdicts = [Verdict(backing=fixes.count(fix)) for fix in fixes]
    loaded = [i for i, result in enumerate(results) if not result.get("broken")]
    broken = {i: broken_tests(before, results[i]) for i in loaded}
    shared = Counter(name for names in broken.values() for name in names)
    scores = agreement([results[i] for i in loaded])
    for i, verdict in enumerate(verdicts):
        if i not in loaded:
            verdict.reasons.append("the code does not load")
            continue
        verdict.agreement = scores[loaded.index(i)]
        alone = [name for name in broken[i] if shared[name] <= len(results) / 2]
        if alone:
            verdict.reasons.append(f"breaks {len(alone)} existing tests that other fixes keep")
        verdict.visible = changes_something(before, results[i])
    if sum(verdict.visible and not verdict.rejected for verdict in verdicts) >= 2:
        for i in loaded:
            if not verdicts[i].visible:
                verdicts[i].reasons.append("changes nothing, though other fixes do")
    shared_text = likeness(fixes)
    alive = [i for i, verdict in enumerate(verdicts) if not verdict.rejected]
    best = max(alive, default=None, key=lambda i: (
        round(verdicts[i].agreement, 9), -len(broken[i]), verdicts[i].backing, shared_text[i], -i))
    return best, verdicts

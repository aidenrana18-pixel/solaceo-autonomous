"""Check proposed code fixes without a model.

From the bug report alone this module builds probe programs (the report's own example plus many
small variations of it), runs them on the original code and on every proposed fix, and compares what
each one does. No reference fix and no hidden test is used.
"""

from __future__ import annotations

import ast
import json
import random
import re
import subprocess
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

WORKER = Path(__file__).with_name("repair_probe_worker.py")

_PROMPT = re.compile(r"^\s*(?:>>>?|In\s*\[\d+\]:)\s?(.*)$")
_CONTINUE = re.compile(r"^\s*(?:\.\.\.+:?)\s?(.*)$")
_FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
_INLINE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
_WORD = re.compile(r"[A-Za-z_][A-Za-z_0-9]{2,}")
_INTEGERS = (0, 1, 2, 3, 5, -1)
_OPERATORS: tuple[type[ast.operator], ...] = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)


def _parses(code: str) -> bool:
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
    return "\n".join(s for s in kept if _parses(s))


def _shows_something(code: str) -> bool:
    return any(isinstance(n, ast.Call | ast.BinOp) for n in ast.walk(ast.parse(code)))


def _parsing_lines(block: str) -> str:
    """Keep the lines of a mixed code-and-output block that are complete statements on their own."""
    lines = [line for line in block.splitlines() if line[:1].strip() and _parses(line)]
    return "\n".join(line for line in lines if "=" in line or "import " in line or _shows_something(line))


def extract_programs(report: str) -> list[str]:
    """Return the runnable example programs in a bug report."""
    report = report.replace("\r\n", "\n").replace("\xa0", " ")
    programs = [_session(report)]
    for block in _FENCE.findall(report):
        if not re.search(r"^\s*(>>|In\s*\[)", block, re.MULTILINE):
            programs.append(block.strip("\n") if _parses(block) else _parsing_lines(block))
    programs += _INLINE.findall(re.sub(_FENCE, "", report))
    # A lone word such as a file name parses as Python but shows nothing about the bug.
    unique = dict.fromkeys(p.strip("\n") for p in programs)
    return [p for p in unique if p.strip() and _parses(p) and _shows_something(p)][:8]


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


def _edits(tree: ast.AST, siblings: dict[str, list[str]]) -> list[Callable[[], None]]:
    """List every single small change that can be made to this syntax tree, as in-place edits."""
    edits: list[Callable[[], None]] = []
    texts = sorted({n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)})

    def put(node: ast.AST, name: str, value: object) -> None:
        edits.append(lambda: setattr(node, name, value))

    def swap(node: ast.BinOp) -> None:
        node.left, node.right = node.right, node.left

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and type(node.value) is int:
            for number in {*_INTEGERS, node.value + 1} - {node.value}:
                put(node, "value", number)
        elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
            put(node, "value", not node.value)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            for text in {*texts, ""} - {node.value}:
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
        if changed != ast.unparse(ast.parse(program)) and _parses(changed):
            made[changed] = None
    return list(made)


def run_worker(command: Sequence[str], job: dict, timeout: float = 240) -> dict:
    """Run one probe job; ``command`` is the sandbox prefix ending in the target's Python."""
    try:
        done = subprocess.run([*command, str(WORKER)], input=json.dumps(job), capture_output=True,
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


def choose(before: dict, results: Sequence[dict], fixes: Sequence[str]) -> tuple[int | None, list[Verdict]]:
    """Pick the best of several fixes to the same bug, or None when every one is rejected.

    A right fix often breaks an old test that had the bug written into it, so a broken test counts
    against a fix only when most of the other fixes do not break it too. Changing nothing counts only
    when another sound fix shows that the probes can see the bug. ``visible`` is False on the winner
    when they cannot: its agreement score then means nothing.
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
    if any(verdict.visible and not verdict.rejected for verdict in verdicts):
        for i in loaded:
            if not verdicts[i].visible:
                verdicts[i].reasons.append("changes nothing, though another fix does")
    alive = [i for i, verdict in enumerate(verdicts) if not verdict.rejected]
    best = max(alive, default=None, key=lambda i: (
        round(verdicts[i].agreement, 9), -len(broken[i]), verdicts[i].backing, -i))
    return best, verdicts

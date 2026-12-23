"""Rank the places in a code base where a reported bug is likely to be, without a model.

Two kinds of evidence are combined: how well the words of the report match each function (BM25), and
which functions the report's own example runs, weighted down when ordinary programs run them too.
"""

from __future__ import annotations

import ast
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

_TOKEN = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")


@dataclass(frozen=True)
class Place:
    """A function, a method or a class body."""

    file: str
    name: str
    owner: str
    line: int
    words: tuple[str, ...]


def tokens(text: str) -> list[str]:
    """Split text into lower-case identifiers and their parts."""
    found = []
    for word in _TOKEN.findall(text):
        if len(word) < 2:
            continue
        found.append(word.lower())
        parts = [p.lower() for p in _PART.findall(word)]
        if len(parts) > 1:
            found += [p for p in parts if len(p) > 2]
    return found


def places(root: Path, package: str) -> list[Place]:
    """List every function and class in the package, leaving out its tests."""
    result = []
    for path in sorted((root / package).rglob("*.py")):
        file = path.relative_to(root).as_posix()
        if "/tests/" in file or "/benchmarks/" in file:
            continue
        source = path.read_text(encoding="utf-8", errors="replace")
        try:
            module = ast.parse(source)
        except (SyntaxError, ValueError):
            continue
        lines = source.splitlines()
        stack: list[tuple[ast.AST, str]] = [(module, "")]
        while stack:
            node, owner = stack.pop()
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                    text = "\n".join(lines[child.lineno - 1:child.end_lineno])
                    result.append(Place(file, child.name, owner, child.lineno, tuple(tokens(f"{file} {owner} {text}"))))
                elif isinstance(child, ast.ClassDef):
                    first = next((n.lineno for n in child.body if isinstance(n, ast.FunctionDef)), child.end_lineno or 0)
                    text = "\n".join(lines[child.lineno - 1:first])
                    result.append(Place(file, child.name, owner, child.lineno, tuple(tokens(f"{file} {text}"))))
                    stack.append((child, child.name))
                elif isinstance(child, ast.If | ast.Try):
                    stack.append((child, owner))
    return result


def text_scores(found: Sequence[Place], report: str) -> list[float]:
    """Return the BM25 score of each place for the report, scaled so the best is 1."""
    wanted = Counter(tokens(report))
    spread = Counter(word for place in found for word in set(place.words) if word in wanted)
    mean = sum(len(p.words) for p in found) / max(1, len(found))
    scores = []
    for place in found:
        count = Counter(word for word in place.words if word in wanted)
        size = 1.2 * (0.25 + 0.75 * len(place.words) / mean)
        scores.append(sum(
            math.log(1 + (len(found) - spread[w] + 0.5) / (spread[w] + 0.5)) * n * 2.2 / (n + size) * min(2, wanted[w])
            for w, n in count.items()))
    top = max(scores, default=0) or 1
    return [score / top for score in scores]


def run_scores(found: Sequence[Place], example: Iterable[str], background: Sequence[Iterable[str]]) -> list[float]:
    """Score places the example runs (``file:function``), high when few background programs run them."""
    ran = set(example)
    usual = Counter(call for calls in background for call in set(calls))
    rare = math.log(1 + len(background)) or 1
    return [math.log((1 + len(background)) / (1 + usual[key])) / rare if (key := f"{p.file}:{p.name}") in ran else 0.0
            for p in found]


def rank(found: Sequence[Place], report: str, example: Iterable[str] = (),
         background: Sequence[Iterable[str]] = (), run_weight: float = 0.5,
         named_weight: float = 0.3) -> list[tuple[float, Place]]:
    """Return places from most to least likely."""
    named = set(_TOKEN.findall(report))
    text = text_scores(found, report)
    ran = run_scores(found, example, background)
    scored = [(t + run_weight * r + named_weight * (p.name in named and len(p.name) > 3), p)
              for t, r, p in zip(text, ran, found, strict=True)]
    return sorted(scored, key=lambda item: (-item[0], item[1].file, item[1].line))


def rank_files(ranked: Sequence[tuple[float, Place]]) -> list[str]:
    """Order files by their best places, letting further good places in a file count a little."""
    best: dict[str, list[float]] = defaultdict(list)
    for score, place in ranked:
        if len(best[place.file]) < 3:
            best[place.file].append(score)
    total = {file: sum(s / 4**i for i, s in enumerate(scores)) for file, scores in best.items()}
    return sorted(total, key=lambda file: (-total[file], file))

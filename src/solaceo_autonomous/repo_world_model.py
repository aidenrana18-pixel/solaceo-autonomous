"""Phase 3, first slice: a world model of this repository that predicts which tests an action breaks.

Entities are source modules, functions and test files. The action is a synthetic mutation: make
one function raise on entry. The model predicts, for every test file, the probability that the
file has a failing test after the mutation. Ground truth comes from running the real suite on the
mutated tree (scripts/modal/world_model_runner.py), so the system did not write the answer.

Two predictors share one set of static features:
  * `StaticPredictor`: fixed, hand-set probabilities per feature (declared before any run);
  * `LearnedPredictor`: failure rates per feature pattern, learned only from training mutants'
    prediction errors, backed off to the static prior where a pattern has little data.

Pure standard library. No model calls, no network.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import random
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

PACKAGE = "solaceo_autonomous"
MUTANT_MARKER = "solaceo-world-model-mutant"
CALL_DEPTH = 3
# Feature order matters: it is the key of the learned table.
FEATURES = ("names_function", "reaches_by_calls", "imports_module", "imports_transitively")
# Hand-set before any ground truth was seen (docs/PHASE3_PLAN.md). Most specific feature wins.
STATIC_PRIOR = {"names_function": 0.8, "reaches_by_calls": 0.5, "imports_module": 0.25,
                "imports_transitively": 0.08, "none": 0.01}


@dataclass(frozen=True)
class Function:
    module: str          # e.g. "solaceo_autonomous.spelling"
    qualname: str        # "correct" or "Speller.correct"
    path: str            # repo-relative source path
    lineno: int
    body_lineno: int     # first statement after any docstring
    end_lineno: int

    @property
    def id(self) -> str:
        return f"{self.module}:{self.qualname}"

    @property
    def name(self) -> str:
        return self.qualname.split(".")[-1]

    @property
    def owner(self) -> str:
        """The name a test would import: the class for methods, else the function itself."""
        return self.qualname.split(".")[0]


# --------------------------------------------------------------------------- structure

def _module_name(path: Path, src_dir: Path) -> str:
    rel = path.relative_to(src_dir).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _imports(tree: ast.AST, current: str | None = None) -> tuple[set[str], set[str]]:
    """Package modules imported by a file, and names imported from them."""
    modules: set[str] = set()
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith(PACKAGE):
                    modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level and current:
                parent = current.split(".")[: -node.level] if node.level <= current.count(".") else []
                base = ".".join([*parent, base] if base else parent)
            if not base.startswith(PACKAGE):
                continue
            for alias in node.names:
                if base == PACKAGE:          # from solaceo_autonomous import spelling
                    modules.add(f"{PACKAGE}.{alias.name}")
                else:
                    modules.add(base)
                    names.add(alias.name)
    return modules, names


def _identifiers(tree: ast.AST) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            out.add(node.id)
        elif isinstance(node, ast.Attribute):
            out.add(node.attr)
        elif isinstance(node, ast.alias):
            out.add((node.asname or node.name).split(".")[-1])
    return out


def _functions(tree: ast.Module, module: str, path: str) -> list[Function]:
    found: list[Function] = []

    def visit(body: list[ast.stmt], prefix: str) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef) and not prefix:
                visit(node.body, node.name + ".")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                stmts = node.body
                if (stmts and isinstance(stmts[0], ast.Expr) and isinstance(stmts[0].value, ast.Constant)
                        and isinstance(stmts[0].value.value, str)):
                    stmts = stmts[1:]
                if not stmts or stmts[0].lineno <= node.lineno:
                    continue  # docstring-only or one-line def: no safe place to insert
                if node.decorator_list and any(
                        isinstance(d, ast.Name) and d.id in {"property", "staticmethod", "classmethod",
                                                             "abstractmethod", "overload"}
                        or isinstance(d, ast.Attribute) and d.attr in {"setter", "abstractmethod"}
                        for d in node.decorator_list):
                    continue  # keep the slice simple: plain functions and methods only
                found.append(Function(module, prefix + node.name, path, node.lineno, stmts[0].lineno,
                                      node.end_lineno or node.lineno))

    visit(tree.body, "")
    return found


@dataclass
class RepoGraph:
    functions: dict[str, Function]
    module_imports: dict[str, set[str]]            # src module -> src modules it imports
    calls: dict[str, set[str]]                     # function id -> function ids it may call (by name)
    test_modules: dict[str, set[str]]              # test file -> src modules imported
    test_names: dict[str, set[str]]                # test file -> identifiers used
    test_imported_names: dict[str, set[str]]       # test file -> names imported from src

    @property
    def test_files(self) -> list[str]:
        return sorted(self.test_modules)


def build_graph(repo: Path) -> RepoGraph:
    src_dir = repo / "src"
    functions: dict[str, Function] = {}
    module_imports: dict[str, set[str]] = {}
    bodies: dict[str, set[str]] = {}
    by_name: dict[str, list[str]] = {}
    for path in sorted((src_dir / PACKAGE).rglob("*.py")):
        module = _module_name(path, src_dir)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        module_imports[module] = _imports(tree, module)[0] - {module}
        for fn in _functions(tree, module, str(path.relative_to(repo))):
            functions[fn.id] = fn
            by_name.setdefault(fn.name, []).append(fn.id)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = _qualname(tree, node)
                bodies[f"{module}:{qual}"] = _identifiers(node)
    calls = {fid: {callee for ident in bodies.get(fid, set()) for callee in by_name.get(ident, [])
                   if callee != fid} for fid in functions}
    test_modules: dict[str, set[str]] = {}
    test_names: dict[str, set[str]] = {}
    test_imported: dict[str, set[str]] = {}
    for path in sorted((repo / "tests").glob("test_*.py")):
        rel = str(path.relative_to(repo))
        tree = ast.parse(path.read_text(encoding="utf-8"))
        mods, names = _imports(tree)
        test_modules[rel] = mods
        test_imported[rel] = names
        test_names[rel] = _identifiers(tree)
    return RepoGraph(functions, module_imports, calls, test_modules, test_names, test_imported)


def _qualname(tree: ast.Module, target: ast.AST) -> str:
    for node in tree.body:
        if node is target:
            return node.name  # type: ignore[attr-defined]
        if isinstance(node, ast.ClassDef):
            for child in node.body:
                if child is target:
                    return f"{node.name}.{child.name}"  # type: ignore[attr-defined]
    return getattr(target, "name", "?") + "@nested"


def _transitive(graph: RepoGraph, modules: Iterable[str]) -> set[str]:
    seen: set[str] = set()
    stack = list(modules)
    while stack:
        m = stack.pop()
        if m in seen:
            continue
        seen.add(m)
        stack.extend(graph.module_imports.get(m, ()))
    return seen


def _callers_within(graph: RepoGraph, target: str, depth: int) -> set[str]:
    """Function ids that may reach `target` within `depth` calls (name-based, over-approximate)."""
    reverse: dict[str, set[str]] = {}
    for caller, callees in graph.calls.items():
        for callee in callees:
            reverse.setdefault(callee, set()).add(caller)
    frontier, seen = {target}, {target}
    for _ in range(depth):
        frontier = {c for f in frontier for c in reverse.get(f, ())} - seen
        seen |= frontier
    return seen - {target}


def features(graph: RepoGraph, fn: Function) -> dict[str, tuple[bool, ...]]:
    """Feature tuple (in FEATURES order) for every test file, for a mutation of `fn`."""
    callers = _callers_within(graph, fn.id, CALL_DEPTH)
    caller_names = {graph.functions[c].owner for c in callers if c in graph.functions}
    out: dict[str, tuple[bool, ...]] = {}
    for test in graph.test_files:
        mods = graph.test_modules[test]
        idents = graph.test_names[test]
        imports_module = fn.module in mods
        names_function = (fn.owner in idents or fn.name in graph.test_imported_names[test]) and (
            imports_module or fn.owner in graph.test_imported_names[test])
        reaches = bool(caller_names & (graph.test_imported_names[test] | idents)) and bool(
            _transitive(graph, mods) & {graph.functions[c].module for c in callers if c in graph.functions})
        transitive = fn.module in _transitive(graph, mods)
        out[test] = (names_function, reaches, imports_module, transitive)
    return out


# --------------------------------------------------------------------------- predictors

def _strongest(f: tuple[bool, ...]) -> str:
    for name, on in zip(FEATURES, f):
        if on:
            return name
    return "none"


class StaticPredictor:
    name = "static"

    def predict(self, f: tuple[bool, ...]) -> float:
        return STATIC_PRIOR[_strongest(f)]


class LearnedPredictor:
    """Failure rate per exact feature pattern, smoothed toward the static prior (strength `k`)."""

    name = "learned"

    def __init__(self, k: float = 4.0) -> None:
        self.k = k
        self.table: dict[tuple[bool, ...], list[int]] = {}

    def fit(self, rows: Iterable[tuple[tuple[bool, ...], bool]]) -> "LearnedPredictor":
        for f, failed in rows:
            cell = self.table.setdefault(tuple(f), [0, 0])
            cell[0] += int(failed)
            cell[1] += 1
        return self

    def predict(self, f: tuple[bool, ...]) -> float:
        prior = STATIC_PRIOR[_strongest(f)]
        fails, n = self.table.get(tuple(f), (0, 0))
        return (fails + self.k * prior) / (n + self.k)


class ConstantPredictor:
    def __init__(self, p: float, name: str) -> None:
        self.p, self.name = p, name

    def predict(self, f: tuple[bool, ...]) -> float:
        return self.p


def score(pairs: list[tuple[float, bool]], threshold: float = 0.5) -> dict[str, float]:
    n = len(pairs)
    if not n:
        return {"n": 0}
    brier = sum((p - y) ** 2 for p, y in pairs) / n
    eps = 1e-6
    log_loss = -sum(math.log(max(eps, p if y else 1 - p)) for p, y in pairs) / n
    tp = sum(1 for p, y in pairs if p >= threshold and y)
    fp = sum(1 for p, y in pairs if p >= threshold and not y)
    fn = sum(1 for p, y in pairs if p < threshold and y)
    return {"n": n, "positives": tp + fn, "brier": round(brier, 5), "log_loss": round(log_loss, 4),
            "precision": round(tp / (tp + fp), 4) if tp + fp else 0.0,
            "recall": round(tp / (tp + fn), 4) if tp + fn else 0.0,
            "auc": round(_auc(pairs), 4)}


def _auc(pairs: list[tuple[float, bool]]) -> float:
    pos = [p for p, y in pairs if y]
    neg = [p for p, y in pairs if not y]
    if not pos or not neg:
        return float("nan")
    ranked = sorted(pairs, key=lambda t: t[0])
    # Average ranks for ties (Mann-Whitney U).
    ranks: dict[int, float] = {}
    i = 0
    while i < len(ranked):
        j = i
        while j + 1 < len(ranked) and ranked[j + 1][0] == ranked[i][0]:
            j += 1
        for k in range(i, j + 1):
            ranks[k] = (i + j) / 2 + 1
        i = j + 1
    rank_sum = sum(ranks[k] for k, (_, y) in enumerate(ranked) if y)
    return (rank_sum - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))


# --------------------------------------------------------------------------- actions

def sample_functions(graph: RepoGraph, n: int, seed: int) -> list[Function]:
    pool = sorted(graph.functions.values(), key=lambda f: f.id)
    return random.Random(seed).sample(pool, min(n, len(pool)))


def split(functions: list[Function], seed: int) -> tuple[list[Function], list[Function]]:
    """Half train, half held out, decided by a hash of the id so it never depends on results."""
    def key(f: Function) -> str:
        return hashlib.sha256(f"{seed}:{f.id}".encode()).hexdigest()
    ordered = sorted(functions, key=key)
    half = len(ordered) // 2
    return ordered[:half], ordered[half:]


def mutate_source(source: str, fn: Function) -> str:
    """Make `fn` raise on entry by inserting one line before its first statement."""
    lines = source.splitlines(keepends=True)
    first = lines[fn.body_lineno - 1]
    indent = first[: len(first) - len(first.lstrip())]
    lines.insert(fn.body_lineno - 1, f'{indent}raise RuntimeError("{MUTANT_MARKER}")\n')
    mutated = "".join(lines)
    ast.parse(mutated)  # must still be valid Python
    return mutated


def failing_test_files(pytest_output: str) -> set[str]:
    """Test files with a FAILED or ERROR line in `pytest -rfE` output."""
    out: set[str] = set()
    for line in pytest_output.splitlines():
        for tag in ("FAILED ", "ERROR "):
            if line.startswith(tag):
                target = line[len(tag):].split(" ", 1)[0]
                out.add(target.split("::", 1)[0])
    return out


def predictions(graph: RepoGraph, fns: list[Function], predictor) -> dict[str, dict[str, float]]:
    return {fn.id: {t: round(predictor.predict(f), 5) for t, f in features(graph, fn).items()} for fn in fns}


def evaluate(graph: RepoGraph, train: list[Function], held_out: list[Function],
             truth: dict[str, set[str]], baseline_failures: set[str]) -> dict:
    """Fit on train truth only, then score every predictor on held-out mutants."""
    tests = [t for t in graph.test_files if t not in baseline_failures]
    feats = {fn.id: features(graph, fn) for fn in train + held_out}
    usable_train = [fn for fn in train if fn.id in truth]
    usable_test = [fn for fn in held_out if fn.id in truth]
    learned = LearnedPredictor().fit(
        (feats[fn.id][t], t in truth[fn.id]) for fn in usable_train for t in tests)
    train_rate = (sum(len(truth[fn.id] & set(tests)) for fn in usable_train)
                  / max(1, len(usable_train) * len(tests)))
    predictors = [StaticPredictor(), learned, ConstantPredictor(train_rate, "base_rate"),
                  ConstantPredictor(1.0, "predict_all")]
    report = {"test_files": len(tests), "train_mutants": len(usable_train),
              "held_out_mutants": len(usable_test), "excluded_baseline_failures": sorted(baseline_failures),
              "scores": {}}
    for p in predictors:
        pairs = [(p.predict(feats[fn.id][t]), t in truth[fn.id]) for fn in usable_test for t in tests]
        report["scores"][p.name] = score(pairs)
    report["learned_table"] = {"".join("1" if b else "0" for b in k): v for k, v in sorted(learned.table.items())}
    return report


def manifest(graph: RepoGraph, fns: list[Function]) -> list[dict]:
    return [asdict(fn) | {"id": fn.id} for fn in fns]


def dumps(obj) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, default=sorted)

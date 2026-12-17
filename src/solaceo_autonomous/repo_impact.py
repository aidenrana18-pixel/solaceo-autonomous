"""Static test-impact estimates and optional comparison with pytest-cov contexts."""
from __future__ import annotations

import argparse
import ast
from collections import defaultdict, deque
import hashlib
from importlib.util import resolve_name
import json
from pathlib import Path
from typing import Iterable


def _imports(tree: ast.AST, package: str) -> set[str]:
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            name = node.module or ""
            if node.level:
                try:
                    name = resolve_name("." * node.level + name, package)
                except ImportError:
                    continue
            names.add(name)
            names.update(f"{name}.{alias.name}" for alias in node.names)
    return names


def _inventory(root: Path):
    for folder in ("src/solaceo_autonomous", "tests"):
        for path in sorted((root / folder).rglob("*.py")):
            if path.resolve() != path or not path.is_file():
                raise ValueError(f"Unsafe module path: {path}")
            rel = path.relative_to(root)
            parts = list(rel.with_suffix("").parts)
            if parts[0] == "src":
                parts.pop(0)
            init = parts[-1] == "__init__"
            if init:
                parts.pop()
            name = ".".join(parts)
            yield rel.as_posix(), name, name if init else name.rpartition(".")[0]


def forecast(root: Path, changes: Iterable[str]) -> dict:
    """Parse but never import project code. Paths are repository-relative."""
    root = root.resolve()
    modules = {}
    imports = {}
    tests = set()
    fingerprint = hashlib.sha256()
    for path, name, package in _inventory(root):
        raw = (root / path).read_bytes()
        fingerprint.update(path.encode() + b"\0" + hashlib.sha256(raw).digest())
        modules[name] = path
        imports[path] = _imports(ast.parse(raw, filename=path), package)
        if path.startswith("tests/") and (name.split(".")[-1].startswith("test_") or name.endswith("_test")):
            tests.add(path)

    reverse = defaultdict(set)
    for dependent, names in imports.items():
        for name in names:
            # Loading a submodule also runs its package initializers.
            while name:
                if name in modules:
                    reverse[modules[name]].add(dependent)
                name = name.rpartition(".")[0]

    targets = {}
    unknown = []
    for change in sorted(set(changes)):
        if change not in imports:
            unknown.append(change)
            continue
        paths = {change: [change]}
        queue = deque([change])
        while queue:
            node = queue.popleft()
            for dependent in sorted(reverse[node]):
                if dependent not in paths:
                    paths[dependent] = [dependent, *paths[node]]
                    queue.append(dependent)
        targets[change] = {t: paths[t] for t in sorted(tests.intersection(paths), key=lambda test: (len(paths[test]), test))}
    return {"tree_sha256": fingerprint.hexdigest(), "targets": targets, "unknown": unknown,
            "tests": sorted(tests), "full_suite_required": True,
            "priority_tests": {target: [test for test, chain in paths.items() if len(chain) <= 3]
                               for target, paths in targets.items()}}


def _metrics(predicted: set[str], observed: set[str]) -> dict:
    hits = len(predicted & observed)
    return {"hits": hits, "extra": sorted(predicted - observed), "missed": sorted(observed - predicted),
            "precision": hits / len(predicted) if predicted else None,
            "recall": hits / len(observed) if observed else None}


def compare(plan: dict, observed: dict[str, set[str]]) -> dict:
    results = {}
    for target, paths in plan["targets"].items():
        if target not in observed:
            results[target] = {"status": "unmeasured"}
            continue
        actual = observed[target]
        direct = {test for test, chain in paths.items() if len(chain) <= 2}
        results[target] = {"status": "measured", "observed": sorted(actual),
                           "direct": _metrics(direct, actual),
                           "within_two_edges": _metrics(
                               {test for test, chain in paths.items() if len(chain) <= 3}, actual
                           ),
                           "ranked": sorted(paths, key=lambda test: (len(paths[test]), test)),
                           "transitive": _metrics(set(paths), actual)}
    return results


def coverage_observations(plan: dict, data, root: Path) -> dict[str, set[str]]:
    """Count execution in named pytest phases. Exclude collection-only imports."""
    tests = set(plan["tests"])
    targets = {(root / p).resolve(): p for p in plan["targets"]}
    result = {}
    for filename in data.measured_files():
        target = targets.get((root / filename).resolve())
        if target is None or not target.startswith("src/"):
            continue
        for contexts in data.contexts_by_lineno(filename).values():
            for context in contexts:
                node, _, phase = context.rpartition("|")
                test = node.split("::", 1)[0]
                if phase in {"setup", "run", "teardown"} and test in tests:
                    result.setdefault(target, set()).add(test)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+")
    parser.add_argument("--compare", type=Path, help="Earlier JSON forecast for the same tree")
    args = parser.parse_args()
    root = Path.cwd()
    plan = forecast(root, args.paths)
    if args.compare:
        from coverage import CoverageData
        if plan != json.loads(args.compare.read_text()):
            parser.error("Source, test inventory or forecast changed during the run")
        data = CoverageData()
        data.read()
        result = compare(plan, coverage_observations(plan, data, root))
        del plan["tests"]
        plan["comparison"] = result
    print(json.dumps(plan, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

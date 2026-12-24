"""Run the fix checks on any Python project: work out what to try, try it on a tree, and choose.

``prepare`` reads the report, the fixes and the original tree and decides on probe programs and tests.
``observe`` runs them on one tree. ``check`` does everything for a set of fixes. The code under test is
untrusted: by default it runs with no network and an empty environment (Linux ``unshare``).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from solaceo_autonomous import repair_checks

ISOLATE = ["unshare", "-rn", "env", "-i", "PATH=/usr/bin:/bin", "HOME=/tmp", "PYTHONHASHSEED=0",
           "PYTHONDONTWRITEBYTECODE=1", "MPLBACKEND=agg"]
SOURCE_ROOTS = ("src/", "lib/")
DJANGO_SETUP = ("import django\nfrom django.conf import settings\n"
                "settings.configured or settings.configure(USE_TZ=False)\ndjango.setup()\n")
_TEST_FILE = re.compile(r"(^|/)(test_\w+|\w+_test|tests)\.py$")


@dataclass
class Plan:
    """What to run on the original code and on each fix."""

    setup: str = ""
    modules: list[str] = field(default_factory=list)
    probes: list[str] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)
    direct_tests: list[str] = field(default_factory=list)
    recorders: dict[str, str] = field(default_factory=dict)
    watch: dict[str, list[str]] = field(default_factory=dict)
    note_names: list[str] = field(default_factory=list)
    call_names: list[str] = field(default_factory=list)


def changed_files(fix: str) -> list[str]:
    return [f for f in re.findall(r"(?m)^\+\+\+ (?:b/)?(\S+)", fix) if f.endswith(".py")]


def is_test(path: str) -> bool:
    return bool(_TEST_FILE.search(path) or re.search(r"(^|/)(tests?|testing)/", path))


def module_name(path: str) -> str:
    for root in SOURCE_ROOTS:
        path = path.removeprefix(root)
    return path[:-3].replace("/", ".").removesuffix(".__init__")


def read_tests(tree: Path) -> dict[str, str]:
    """Return every test file that parses, leaving out very large ones."""
    found = {}
    for path in sorted(tree.rglob("*.py")):
        name = path.relative_to(tree).as_posix()
        if _TEST_FILE.search(name) and "/data/" not in name and path.stat().st_size < 1_000_000:
            source = path.read_text(encoding="utf-8", errors="replace")
            if "def test" in source and repair_checks.parses(source):
                found[name] = source
    return found


def _run_tests(tree: Path, files: Sequence[str], budget: float, command: Sequence[str],
               watch: dict[str, list[str]] | None = None) -> dict:
    job = {"tree": str(tree), "tests": list(files), "budget": budget, "seconds": 4, "watch": watch or {}}
    return repair_checks.run_worker(command, job, budget + 30, repair_checks.TEST_WORKER)


def _reach(calls: dict[str, list[list[str]]]) -> dict[str, float]:
    """Score tests by the changed functions they ran, a function that few tests run counting most."""
    ran = {name: {function for function, _ in seen} for name, seen in calls.items()}
    spread = Counter(function for functions in ran.values() for function in functions)
    scores: dict[str, float] = {}
    for name, functions in ran.items():
        test = re.sub(r"\[.*", "", name).replace("::", ".").rpartition(".")[2]
        scores[test] = max(scores.get(test, 0), sum(1 + 1 / spread[function] for function in functions))
    return scores


def _usable_tests(tree: Path, files: dict[str, str], ranked: Sequence[str], names: set[str], report: str,
                  watch: dict[str, list[str]], command: Sequence[str]) -> tuple[list[str], dict[str, str]]:
    """Pick up to three test files that run here and reach the changed code, with their recording versions.

    One file that needs a missing library or database can stop the project's test tool for all of them, so
    each is first tried alone.
    """
    with ThreadPoolExecutor(4) as pool:
        tried = list(pool.map(lambda test: _run_tests(tree, [test], 12, command, watch), ranked))
    works = [i for i, ran in enumerate(tried) if any(s == "pass" for s in ran.get("tests", {}).values())]
    works.sort(key=lambda i: not tried[i]["calls"])  # stable: files that reach the changed code go first
    recorders = {}
    for i in works[:3]:
        reach = _reach(tried[i]["calls"])
        rewritten = repair_checks.recording_tests(files[ranked[i]], report, names, 6, 8, i, reach)
        if rewritten:
            recorders[str(Path(ranked[i]).with_name(f"test_zz_probe_{i}.py"))] = rewritten
    return [ranked[i] for i in works[:3]], recorders


def prepare(tree: Path, report: str, fixes: Sequence[str], command: Sequence[str], setup: str = "") -> Plan:
    """Decide what to run from the report, the fixes and a throwaway copy of the original tree."""
    touched = sorted({f for fix in fixes for f in changed_files(fix) if (tree / f).is_file() and not is_test(f)})
    if not setup and (tree / "django" / "__init__.py").is_file():
        setup = DJANGO_SETUP

    def job(**more: object) -> dict:
        return repair_checks.run_worker(command, {"tree": str(tree), "setup": setup, **more})

    modules = [module_name(f) for f in touched][:12]
    if job(modules=modules).get("broken"):
        modules = [m for m in modules if not job(modules=[m]).get("broken")]
    sources = {f: (tree / f).read_text(encoding="utf-8", errors="replace") for f in touched}
    changed: dict[str, set[str]] = {}
    for fix in fixes:
        for file, functions in repair_checks.changed_functions(fix, sources).items():
            changed.setdefault(file, set()).update(functions)
    names = set().union(*changed.values())
    watch = {file: sorted(functions) for file, functions in changed.items()}
    files = read_tests(tree)
    related = repair_checks.related_tests(files, touched, names, report, 8)
    tests, recorders = _usable_tests(tree, files, related, names, report, watch, command)
    known = repair_checks.known_imports([files[t] for t in tests or related])

    def with_variations(programs: list[str], total: int) -> list[str]:
        called = repair_checks.called_names(programs)
        siblings = job(modules=modules, names=called).get("siblings", {}) if called else {}
        each = max(2, total // max(1, len(programs)))
        return programs + [v for k, p in enumerate(programs) for v in repair_checks.vary(p, siblings, each, k)]

    examples = [repair_checks.add_imports(p, known) for p in repair_checks.extract_programs(report)]
    probes = with_variations(examples, 40)
    direct = [] if tests else related[:4]  # no test tool here, so call plain test functions one by one
    if direct:
        programs = [p for t in direct for p in repair_checks.programs_from_tests(files[t], report, 12)][:24]
        probes += with_variations(programs, 48)
    return Plan(setup, modules, probes, tests, direct, recorders, watch)


def observe(tree: Path, plan: Plan, command: Sequence[str]) -> dict:
    """Run the plan on one throwaway tree; the recording tests are written into it."""
    result = repair_checks.run_worker(command, {
        "tree": str(tree), "setup": plan.setup, "modules": plan.modules, "probes": plan.probes,
        "tests": plan.direct_tests, "probe_budget": 12, "test_budget": 20, "seconds": 2})
    if result.get("broken"):
        return result
    for name, source in plan.recorders.items():
        (tree / name).write_text(source, encoding="utf-8")
    ran: dict[str, dict] = {"tests": result["tests"], "notes": {}, "calls": {}}
    for files, budget, watch in ((list(plan.recorders), 20, plan.watch), (plan.tests, 15, None)):
        part = _run_tests(tree, files, budget, command, watch) if files else {}
        for key, seen in ran.items():
            seen.update(part.get(key, {}))
    return {**result, **ran}


def _join(plan: Plan, result: dict) -> dict:
    """Put what the tests showed after the probe results: one row per recording test, then one per test's calls."""
    joined = repair_checks.add_test_notes(result, result["notes"], plan.note_names)
    return repair_checks.add_test_notes(joined, result["calls"], plan.call_names)


def settle(plan: Plan, first: dict, second: dict) -> dict:
    """Return the original code's result, keeping only what two runs of it agreed on."""
    plan.note_names = sorted(n for n in first["notes"] if first["notes"][n] == second["notes"].get(n))
    plan.call_names = sorted(n for n in first["calls"] if first["calls"][n] == second["calls"].get(n))
    rows = repair_checks.steady(first, second)
    probes = [first["probes"][i] if i in set(rows) else None for i in range(len(first["probes"]))]
    tests = {n: s for n, s in first["tests"].items() if s == second["tests"].get(n)}
    return _join(plan, {**first, "probes": probes, "tests": tests})


def line_up(plan: Plan, before: dict, result: dict) -> dict:
    """Put a fix's result in the same rows as the original's, blank where the original was not steady."""
    if result.get("broken"):
        return result
    joined = _join(plan, result)
    probes = [None if old is None else new for old, new in zip(before["probes"], joined["probes"], strict=True)]
    return {**joined, "probes": probes}


def check(tree: Path, report: str, fixes: Sequence[str], python: str, setup: str = "") -> dict:
    """Run every step and return the pick (an index or None) with the findings for each fix."""
    command = [*ISOLATE, python]
    def copy_to(folder: str) -> Path:
        return Path(shutil.copytree(tree, Path(folder) / "tree", symlinks=True, ignore=shutil.ignore_patterns(".git")))

    with tempfile.TemporaryDirectory() as folder:
        plan = prepare(copy_to(folder), report, fixes, command, setup)

    def run(fix: str) -> dict:
        with tempfile.TemporaryDirectory() as folder:
            copy = copy_to(folder)
            if fix:
                applied = subprocess.run(["patch", "-p1", "-s", "-f", "--no-backup-if-mismatch", "-r", "/dev/null"],
                                         cwd=copy, input=fix, text=True, capture_output=True, check=False)
                if applied.returncode:
                    return {"broken": "patch"}
            return observe(copy, plan, command)

    with ThreadPoolExecutor(4) as pool:
        first, second, *others = pool.map(run, ["", "", *fixes])
    if first.get("broken") or second.get("broken"):
        raise SystemExit(f"The original code does not run here: {first.get('broken') or second.get('broken')}")
    before = settle(plan, first, second)
    results = [line_up(plan, before, other) for other in others]
    best, verdicts = repair_checks.choose(before, results, fixes)
    return {
        "pick": best,
        "probes_see_the_bug": best is not None and verdicts[best].visible,
        "fixes": [{"rejected": v.reasons, "agreement": round(v.agreement, 3)} for v in verdicts],
    }

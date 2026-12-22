"""Choose between proposed fixes to one bug, without a model or a hidden test.

    python scripts/check_fixes.py --tree path/to/project --report bug.txt fix1.diff fix2.diff ...

Fixes are applied to throwaway copies. Their code is untrusted: by default it runs with no network
and an empty environment (Linux ``unshare``), as the current user. ``--find`` only lists where the
bug is likely to be.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from solaceo_autonomous import repair_checks, repair_locate

ISOLATE = ["unshare", "-rn", "env", "-i", "PATH=/usr/bin:/bin", "PYTHONHASHSEED=0", "PYTHONDONTWRITEBYTECODE=1"]


def changed_files(fix: str) -> list[str]:
    return [f for f in re.findall(r"(?m)^\+\+\+ (?:b/)?(\S+)", fix) if f.endswith(".py")]


def check(tree: Path, report: str, fixes: Sequence[str], python: str, setup: str = "") -> dict:
    """Run every step and return the pick (an index or None) with the findings for each fix."""
    command = [*ISOLATE, python]
    touched = sorted({f for fix in fixes for f in changed_files(fix) if (tree / f).is_file() and "/tests/" not in f})
    tests = [t for f in touched if (tree / (t := f"{Path(f).parent}/tests/test_{Path(f).name}")).is_file()][:4]
    modules = [f[:-3].replace("/", ".").removesuffix(".__init__") for f in touched][:12]

    def job(root: Path, **more: object) -> dict:
        return repair_checks.run_worker(command, {"tree": str(root), "setup": setup, "modules": modules, **more})

    def with_variations(programs: list[str], each: int) -> list[str]:
        names = repair_checks.called_names(programs)
        siblings = job(tree, names=names).get("siblings", {}) if names else {}
        return programs + [v for k, p in enumerate(programs) for v in repair_checks.vary(p, siblings, each, k)]

    examples = repair_checks.extract_programs(report)
    probes = with_variations(examples, 60 // max(1, len(examples)))
    related = [p for t in tests for p in repair_checks.programs_from_tests((tree / t).read_text(), report, 12)][:24]
    probes += with_variations(related, max(2, 48 // max(1, len(related))))
    work = {"probes": probes, "tests": tests, "probe_budget": 45, "test_budget": 45, "seconds": 2}

    def run(fix: str) -> dict:
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "tree"
            shutil.copytree(tree, copy, symlinks=True, ignore=shutil.ignore_patterns(".git"))
            applied = subprocess.run(["patch", "-p1", "-s", "-f", "--no-backup-if-mismatch", "-r", "/dev/null"],
                                     cwd=copy, input=fix, text=True, capture_output=True, check=False)
            return {"broken": "patch"} if applied.returncode else job(copy, **work)

    before = job(tree, **work)
    if before.get("broken"):
        raise SystemExit(f"The original code does not run here: {before['broken']}")
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(run, fixes))
    best, verdicts = repair_checks.choose(before, results, fixes)
    return {
        "pick": best,
        "probes_see_the_bug": best is not None and verdicts[best].visible,
        "fixes": [{"rejected": v.reasons, "agreement": round(v.agreement, 3)} for v in verdicts],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tree", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--python", default="python3", help="the Python that runs the project")
    parser.add_argument("--setup", default="", help="code run before every probe, such as 'from sympy import *'")
    parser.add_argument("--find", metavar="PACKAGE", help="list likely places in this package and stop")
    parser.add_argument("fixes", nargs="*", type=Path)
    args = parser.parse_args()
    report = args.report.read_text()
    if args.find:
        found = repair_locate.places(args.tree, args.find)
        examples = repair_checks.extract_programs(report)
        job = {"tree": str(args.tree), "setup": args.setup, "modules": [args.find], "trace": examples, "seconds": 5}
        traces = repair_checks.run_worker([*ISOLATE, args.python], job).get("trace", []) if examples else []
        ranked = repair_locate.rank(found, report, {call for calls in traces for call in calls})
        print(*repair_locate.rank_files(ranked)[:5], sep="\n")
        print(*(f"{p.file}:{p.line} {p.name}" for _score, p in ranked[:10]), sep="\n")
        return
    fixes = [path.read_text() for path in args.fixes]
    print(json.dumps(check(args.tree.resolve(), report, fixes, args.python, args.setup), indent=2))


if __name__ == "__main__":
    main()

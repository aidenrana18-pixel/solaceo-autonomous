"""Choose between proposed fixes to one bug, without a model or a hidden test.

    python scripts/check_fixes.py --tree path/to/project --python path/to/its/python --report bug.txt fix1.diff ...

Works on projects whose tests run with pytest or with Django's own runner. Fixes are applied to throwaway
copies. Their code is untrusted: by default it runs with no network and an empty environment (Linux
``unshare``), as the current user. ``--find`` only lists where the bug is likely to be.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from solaceo_autonomous import repair_checks, repair_locate
from solaceo_autonomous.repair_run import ISOLATE, check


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

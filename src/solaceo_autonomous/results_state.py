"""Compare two copies of the hash-chained registry, for the rolling results branch.

The scheduled loop records results on the ``autonomous-results`` branch, never on main. A
human merges that branch into main when they like. Before each run the workflow asks how
the branch's registry relates to main's:

* ``none``      no branch registry yet: start from main
* ``same``      identical
* ``ahead``     main's registry is a prefix of the branch's: continue on the branch
* ``behind``    the branch's registry is a prefix of main's (it was merged): restart from main
* ``diverged``  both have records the other lacks: stop and ask a human, never splice

Usage: python -m solaceo_autonomous.results_state compare MAIN_REGISTRY BRANCH_REGISTRY
"""
from __future__ import annotations

import sys
from pathlib import Path


def relation(main: bytes, branch: bytes | None) -> str:
    if branch is None:
        return "none"
    if main == branch:
        return "same"
    if branch.startswith(main):
        return "ahead"
    if main.startswith(branch):
        return "behind"
    return "diverged"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3 or args[0] != "compare":
        print("usage: results_state compare MAIN_REGISTRY BRANCH_REGISTRY", file=sys.stderr)
        return 2
    branch_path = Path(args[2])
    branch = branch_path.read_bytes() if branch_path.is_file() and branch_path.stat().st_size else None
    print(relation(Path(args[1]).read_bytes(), branch))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

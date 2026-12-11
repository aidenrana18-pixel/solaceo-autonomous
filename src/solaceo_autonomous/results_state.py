"""Compare and reconcile two copies of the hash-chained registry, for the rolling results branch.

The scheduled loop records results on the ``autonomous-results`` branch, never on main. A
human merges that branch into main when they like. Before each run the workflow asks how
the branch's registry relates to main's:

* ``none``      no branch registry yet: start from main
* ``same``      identical
* ``ahead``     main's registry is a prefix of the branch's: continue on the branch
* ``behind``    the branch's registry is a prefix of main's (it was merged): restart from main
* ``diverged``  both have records the other lacks (other work was merged into main)

When they diverge, ``rechain`` keeps main's chain exactly and appends the branch's own
records after it. Each record's content (event, run, digests, original timestamps) is
unchanged; only its link to the previous record and its own hash are recomputed, so the
result verifies as one unbroken chain. Records main already has are not appended twice.
This is the same re-chaining used when merging per-run results PRs by hand.

Usage: python -m solaceo_autonomous.results_state compare MAIN_REGISTRY BRANCH_REGISTRY
       python -m solaceo_autonomous.results_state rechain MAIN_REGISTRY BRANCH_REGISTRY OUT
"""
from __future__ import annotations

import hashlib
import json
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


def _key(record: dict) -> tuple:
    return (record.get("event"), record.get("run_id"), record.get("dataset_id"), record.get("recorded_utc"))


def rechain(main: bytes, branch: bytes) -> bytes:
    """Main's records unchanged, then the branch's own records re-linked after them."""
    main_lines = main.decode("utf-8").splitlines()
    branch_lines = branch.decode("utf-8").splitlines()
    common = 0
    while common < min(len(main_lines), len(branch_lines)) and main_lines[common] == branch_lines[common]:
        common += 1
    have = {_key(json.loads(line)) for line in main_lines}
    previous = json.loads(main_lines[-1])["record_hash"] if main_lines else "GENESIS"
    out = list(main_lines)
    for line in branch_lines[common:]:
        record = json.loads(line)
        if _key(record) in have:
            continue
        record.pop("record_hash", None)
        record["previous_record_hash"] = previous
        canonical = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
        record["record_hash"] = previous = hashlib.sha256(canonical).hexdigest()
        out.append(json.dumps(record, sort_keys=True, separators=(",", ":")))
    return ("\n".join(out) + "\n").encode("utf-8") if out else b""


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) == 3 and args[0] == "compare":
        branch_path = Path(args[2])
        branch = branch_path.read_bytes() if branch_path.is_file() and branch_path.stat().st_size else None
        print(relation(Path(args[1]).read_bytes(), branch))
        return 0
    if len(args) == 4 and args[0] == "rechain":
        Path(args[3]).write_bytes(rechain(Path(args[1]).read_bytes(), Path(args[2]).read_bytes()))
        return 0
    print("usage: results_state compare MAIN BRANCH | rechain MAIN BRANCH OUT", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

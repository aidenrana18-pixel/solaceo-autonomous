"""How often each test set has been used to judge a candidate.

A test set stops being fresh evidence once the loop has used it to choose between
candidates: the loop's choice is then partly fitted to that set. "The Evaluator
Dilemma" (MIT CSAIL, 2026) found that none of eight self-improving systems it audited
had an evaluator that adequately backed the gains they reported, and recommends
recording how many times each visible test was used to select versions. This ledger
does that from the verified registry: for every registered dataset, the verified runs
on it and the distinct candidates they scored.

Status per set:

- ``sealed``: registered, never scored. Usable as a fresh gate set (G1 needs three).
- ``fresh``: scored by exactly one candidate. Its result is a clean held-back result.
- ``used for selection``: two or more candidates have been scored on it. Treat it as
  development data from now on; it no longer counts towards G1.
- ``exposed``: a person or Claude read its cases to design a method, as recorded in
  ``docs/governance/EXPOSED_SETS.json``. Development data from then on.

Only challenge sets and the reply-track held-back sets are test sets. Training, calibration and dev sets are listed as
``development``. A relabelled ``-rN`` set shares its source set's history.

    python -m solaceo_autonomous.test_set_ledger --write docs/TEST_SET_LEDGER.md
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from .neural_status import completed_runs, load_registry

PACKAGE_ROOT = Path(__file__).resolve().parent
EXPOSED_FILE = PACKAGE_ROOT.parents[1] / "docs" / "governance" / "EXPOSED_SETS.json"


REPLY_HELD_BACK = r"solaceo-(?:reply-quality|empathy-tone|memory|personality)-v\d+"


def is_test_set(dataset_id: str) -> bool:
    """Challenge sets and the sealed reply-track sets (not their -dev practice sets)."""
    import re
    return dataset_id.startswith("solaceo-challenge-") or bool(re.fullmatch(REPLY_HELD_BACK, _base(dataset_id)))


def _base(dataset_id: str) -> str:
    import re
    return re.sub(r"-r\d+$", "", dataset_id)


def exposed_sets(path: Path = EXPOSED_FILE) -> dict[str, str]:
    import json
    if not path.is_file():
        return {}
    return {e["dataset_id"]: e["reason"] for e in json.loads(path.read_text(encoding="utf-8"))["exposed"]}


def ledger(root: Path = PACKAGE_ROOT, exposed: dict[str, str] | None = None) -> list[dict[str, Any]]:
    exposed = exposed_sets() if exposed is None else exposed
    events, _ = load_registry(root)
    registered = [e["dataset_id"] for e in events if e.get("event") == "dataset_registered"]
    runs = completed_runs(root, events)
    rows = []
    for dataset_id in dict.fromkeys(registered):
        family = {d for d in registered if _base(d) == _base(dataset_id)}
        on_it = [r for r in runs if family & set(r["datasets"])]
        candidates = sorted({m for r in on_it for m in r["metrics"]})
        primary = sorted({next(iter(r["metrics"]), "") for r in on_it} - {""})
        if not is_test_set(dataset_id):
            status = "development"
        elif family & set(exposed):
            status = "exposed"
        elif not on_it:
            status = "sealed"
        elif len(primary) <= 1:
            status = "fresh"
        else:
            status = "used for selection"
        rows.append({"dataset_id": dataset_id, "runs": len(on_it), "candidates": len(primary),
                     "models_reported": candidates, "status": status,
                     "first_scored": on_it[0]["recorded"].date().isoformat() if on_it else None,
                     "exposed_because": next((exposed[d] for d in sorted(family) if d in exposed), None)})
    return rows


def as_markdown(rows: list[dict[str, Any]]) -> str:
    lines = ["# Test-set usage ledger", "",
             "Generated from the verified registry by `python -m solaceo_autonomous.test_set_ledger`. "
             "A set scored by two or more candidates no longer counts as a fresh held-back set for gate G1.", "",
             "| Dataset | Status | Verified runs | Candidates scored | First scored | Note |", "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['dataset_id']} | {r['status']} | {r['runs']} | {r['candidates']} | "
                     f"{r['first_scored'] or '-'} | {r['exposed_because'] or ''} |")
    fresh = [r["dataset_id"] for r in rows if r["status"] in ("sealed", "fresh")]
    challenge = [d for d in fresh if d.startswith("solaceo-challenge-")]
    replies = [d for d in fresh if not d.startswith("solaceo-challenge-")]
    lines += ["", f"Challenge sets still usable as fresh G1 evidence: {', '.join(challenge) if challenge else 'none'}."]
    if replies:
        lines += ["", f"Reply-track held-back sets still sealed or fresh: {', '.join(replies)}."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Report how often each test set has judged a candidate.")
    parser.add_argument("--root", type=Path, default=PACKAGE_ROOT)
    parser.add_argument("--write", type=Path, help="write the Markdown table to this file")
    args = parser.parse_args(argv)
    text = as_markdown(ledger(args.root))
    if args.write:
        args.write.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

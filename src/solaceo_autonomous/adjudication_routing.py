"""Strict routing of adjudicated cases before a fresh set is frozen.

Ported from the v1.4 natural-eval pilot (``research/intent_pathways/src/route_v1_4_natural_eval_quarantine.py``).
Every case must carry an ``adjudication_status``, either at the top level or under ``metadata``:

- ``adjudicated``: the label was agreed or decided by an adjudicator; the case may be scored.
- ``quarantined_ambiguous``: reviewers could not agree on a label; kept aside, never scored and never forced
  into a label to fill a quota.
- ``excluded_out_of_scope``: recorded but never scored.

A ``pending`` case, a missing status or an unknown status stops the whole routing: a set with
unreviewed labels must not become a frozen scoring set. Nothing is written when routing fails.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

DESTINATIONS = {
    "adjudicated": "primary_adjudicated.jsonl",
    "quarantined_ambiguous": "quarantined_ambiguous.jsonl",
    "excluded_out_of_scope": "excluded_out_of_scope.jsonl",
}


class AdjudicationError(ValueError):
    """A case is not ready to enter a frozen scoring set."""


def status_of(record: dict[str, Any]) -> str | None:
    if "adjudication_status" in record:
        return record["adjudication_status"]
    metadata = record.get("metadata")
    return metadata.get("adjudication_status") if isinstance(metadata, dict) else None


def route_records(records: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    routed: dict[str, list[dict[str, Any]]] = {status: [] for status in DESTINATIONS}
    for number, record in enumerate(records, 1):
        status = status_of(record)
        if status == "pending":
            raise AdjudicationError(f"case {number}: a pending case cannot enter a frozen scoring set.")
        if status not in DESTINATIONS:
            raise AdjudicationError(f"case {number}: unknown adjudication_status {status!r}.")
        routed[status].append(record)
    return routed


def route_file(source: Path, output_dir: Path) -> dict[str, int]:
    records = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines() if line.strip()]
    routed = route_records(records)  # raises before anything is written
    output_dir.mkdir(parents=True, exist_ok=True)
    for status, name in DESTINATIONS.items():
        (output_dir / name).write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in routed[status]), encoding="utf-8")
    return {status: len(rows) for status, rows in routed.items()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(route_file(args.source, args.output_dir), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

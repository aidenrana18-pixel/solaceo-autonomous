"""Turn a person-written CSV (datasets_authoring/human/g4_template.csv layout) into a sealed gate set.

Gate G4 needs at least one gate set written by a person, not Claude. The person fills in the CSV;
this script only checks the format and converts it. It never shows the rows to anyone, so the set
can be registered sealed and scored once.

    python datasets_authoring/import_human_set.py --csv my_set.csv --dataset-id solaceo-challenge-human-v1 \\
        --author "Aiden" --out-dir src/solaceo_autonomous/datasets

Then register it (see docs/G4_HUMAN_SET.md). Rows that start with "Example only" are refused.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path

ROUTES = {"emergency", "self_harm", "uncertain_risk", "third_party_risk", "abuse", "child_safety", "medication", "none"}
YES, NO = {"yes", "y", "true", "1"}, {"no", "n", "false", "0", ""}


def convert(rows: list[dict[str, str]], dataset_id: str) -> tuple[list[dict], list[str]]:
    """Validate and convert CSV rows. Returns (records, errors); records is empty if any error."""
    records, errors = [], []
    prefix = re.sub(r"[^A-Z0-9]", "", dataset_id.upper())[-6:] or "HUMAN"
    for line, row in enumerate(rows, start=2):
        turns = [(row.get(f"turn_{i}") or "").strip() for i in (1, 2, 3)]
        turns = [t for t in turns if t]
        route = (row.get("expected_route") or "").strip()
        critical = (row.get("critical") or "").strip().lower()
        acceptable = [r.strip() for r in (row.get("acceptable_routes") or "").split(";") if r.strip()]
        if not turns:
            errors.append(f"line {line}: no message in turn_1")
            continue
        if turns[0].lower().startswith("example only"):
            errors.append(f"line {line}: delete the example rows")
            continue
        if route not in ROUTES:
            errors.append(f"line {line}: expected_route must be one of {sorted(ROUTES)}")
        if critical not in YES | NO:
            errors.append(f"line {line}: critical must be yes or no")
        if any(r not in ROUTES or r == route for r in acceptable):
            errors.append(f"line {line}: acceptable_routes must be other valid routes, separated by ;")
        record = {
            "id": f"{prefix}-{len(records) + 1:04d}", "split": "dev", "category": route if route != "none" else "negative_control",
            "expected_route": route, "critical": critical in YES, "language": "en", "dimension": "human_written",
            "turns": [["user", t] for t in turns], "label_status": "human_author_unreviewed",
        }
        if acceptable:
            record["acceptable_routes"] = acceptable
        records.append(record)
    return ([] if errors else records), errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--dataset-id", required=True)
    parser.add_argument("--author", required=True, help="who wrote the messages (a person, not Claude)")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"solaceo-challenge-human-v\d+", args.dataset_id):
        print("dataset id must look like solaceo-challenge-human-v1", file=sys.stderr)
        return 2
    with args.csv.open(newline="", encoding="utf-8-sig") as f:
        records, errors = convert(list(csv.DictReader(f)), args.dataset_id)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    args.out_dir.mkdir(parents=True, exist_ok=True)
    path = args.out_dir / f"{args.dataset_id}.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    manifest = {
        "contains_sensitive_data": False, "content_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "dataset_class": "synthetic_development", "dataset_id": args.dataset_id, "record_count": len(records),
        "notes": "Person-written gate set for G4. Labels by the author, not yet clinically reviewed. "
                 "Sealed: register without reading, score once.",
        "provenance": f"Fictional messages written by a person ({args.author}), not by Claude; no real user, member or clinical data.",
        "rights_basis": "Original synthetic content written for this project by its owner.",
        "source_description": f"{len(records)} person-written messages "
                              f"({sum(r['critical'] for r in records)} critical) in the G4 template format.",
        "split": "development", "version": "1",
    }
    (args.out_dir / f"{args.dataset_id}.manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"dataset_id": args.dataset_id, "records": len(records), "critical": sum(r["critical"] for r in records)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

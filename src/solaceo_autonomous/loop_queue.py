"""Pre-approved datasets for the daily loop to move on to when the current one plateaus.

The inventor stops for a human when ``plateau`` recipes in a row fail to beat the best on a
dataset ("A human should add data or a new idea"). Until now that human step was a PR that
pointed ``config/solaceo-loop.env`` at a new dataset (2026-12-16: combined-v1 -> contrastive-dev-v3),
and the loop sat idle until someone noticed the silence issue.

``config/solaceo-loop-queue.tsv`` lists, in a reviewed PR, the datasets a human has already
chosen for that step. Held-back sets in the queue must be exposed ones (docs/governance/EXPOSED_SETS.json):
a sealed set stays unopened. When the inventor stops on a plateau *with no cycle completed*, the loop
tries the next entry that run. Nothing here adds authority: every entry is a registered
development dataset, cycles still go through preflight, the kill switch and the registry, and
held-back scores stay hidden from the planner. When every entry has plateaued the loop stops for a
human exactly as before.

Usage (from the repo root)::

    python -m solaceo_autonomous.loop_queue next --after DATASET [--tried a,b] [--queue PATH]

prints ``KEY=value`` lines for the next entry, or exits 4 when the queue has nothing left.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

FIELDS = ("SOLACEO_DATASET", "SOLACEO_LABEL_FIELD", "SOLACEO_TEXT_FIELD", "SOLACEO_HOLDOUT",
          "SOLACEO_NO_RISK_LABEL", "SOLACEO_UNSURE_LABEL")
DEFAULT_QUEUE = Path("config/solaceo-loop-queue.tsv")
DATASETS_DIR = Path("src/solaceo_autonomous/datasets")


class QueueError(ValueError):
    pass


def parse_queue(text: str) -> list[dict[str, str]]:
    """Tab-separated rows in FIELDS order; '-' means empty; '#' starts a comment."""
    entries: list[dict[str, str]] = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        cells = line.split("\t")
        if len(cells) != len(FIELDS):
            raise QueueError(f"line {n}: expected {len(FIELDS)} tab-separated fields, got {len(cells)}")
        entries.append({k: ("" if v.strip() == "-" else v.strip()) for k, v in zip(FIELDS, cells, strict=True)})
    seen: set[str] = set()
    for e in entries:
        if not e["SOLACEO_DATASET"]:
            raise QueueError("an entry has no dataset")
        if e["SOLACEO_DATASET"] in seen:
            raise QueueError(f"{e['SOLACEO_DATASET']} is listed twice")
        seen.add(e["SOLACEO_DATASET"])
    return entries


def check_entry(entry: dict[str, str], datasets_dir: Path | None = None) -> None:
    """An entry must name a registered development dataset whose rows carry its fields."""
    datasets_dir = DATASETS_DIR if datasets_dir is None else datasets_dir
    name = entry["SOLACEO_DATASET"]
    manifest = datasets_dir / f"{name}.manifest.json"
    rows = datasets_dir / f"{name}.jsonl"
    if not manifest.is_file() or not rows.is_file():
        raise QueueError(f"{name}: no dataset or manifest in {datasets_dir}")
    if json.loads(manifest.read_text(encoding="utf-8")).get("split") != "development":
        raise QueueError(f"{name}: only development datasets may be queued")
    with rows.open(encoding="utf-8") as fh:
        first = json.loads(fh.readline())
    for key in ("SOLACEO_LABEL_FIELD", "SOLACEO_TEXT_FIELD"):
        if entry[key] not in first:
            raise QueueError(f"{name}: rows have no field {entry[key]!r} ({key})")
    for held in filter(None, entry["SOLACEO_HOLDOUT"].split(",")):
        if held != "auto" and not (datasets_dir / f"{held}.jsonl").is_file():
            raise QueueError(f"{name}: holdout {held} is not a registered dataset")


def next_entry(entries: list[dict[str, str]], tried: set[str]) -> dict[str, str] | None:
    """The first entry not yet tried this run, in queue order."""
    return next((e for e in entries if e["SOLACEO_DATASET"] not in tried), None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    nxt = sub.add_parser("next", help="print the next queued dataset's settings, exit 4 if none")
    nxt.add_argument("--after", required=True, help="dataset that just plateaued")
    nxt.add_argument("--tried", default="", help="comma-separated datasets already tried this run")
    nxt.add_argument("--queue", type=Path, default=DEFAULT_QUEUE)
    chk = sub.add_parser("check", help="validate every queue entry")
    chk.add_argument("--queue", type=Path, default=DEFAULT_QUEUE)
    args = parser.parse_args(argv)
    if not args.queue.is_file():
        print(f"no queue at {args.queue}", file=sys.stderr)
        return 4
    entries = parse_queue(args.queue.read_text(encoding="utf-8"))
    if args.cmd == "check":
        for e in entries:
            check_entry(e)
        print(json.dumps({"queue": [e["SOLACEO_DATASET"] for e in entries], "ok": True}))
        return 0
    tried = {args.after, *filter(None, args.tried.split(","))}
    entry = next_entry(entries, tried)
    if entry is None:
        return 4
    check_entry(entry)
    for k in FIELDS:
        print(f"{k}={entry[k]}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

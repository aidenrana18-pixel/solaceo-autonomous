#!/usr/bin/env python3
"""Score the model-free grid puzzle solver on public ARC-AGI-1 tasks. No model, no network, $0.

    python scripts/eval_grid_puzzles.py --data ARC-AGI --splits splits.json --out DIR [--part design]

``--data`` is a checkout of fchollet/ARC-AGI. ``splits.json`` lists the task ids of each part; ids that
also appear in the frozen campaign-4 ARC-AGI-2 groups were removed by id before any task was opened.
A task counts as solved when every test output is matched by one of two attempts (the official rule).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from hashlib import sha256
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from solaceo_autonomous import grid_puzzles  # noqa: E402


def score(path: Path) -> dict:
    task = json.loads(path.read_text(encoding="utf-8"))
    found = grid_puzzles.solve(task["train"], [t["input"] for t in task["test"]])
    tries = [found.attempts(i) for i in range(len(task["test"]))]
    solved = found.solved and all(t["output"] in a for t, a in zip(task["test"], tries, strict=True))
    return {"id": path.stem, "answered": found.solved, "trusted": found.trusted, "solved": solved,
            "rule": found.rules[0].name if found.solved else None,
            "agreement": found.rules[0].agreement if found.solved else None}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--splits", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--part", action="append", help="only these parts")
    args = parser.parse_args()
    parts = json.loads(args.splits.read_text(encoding="utf-8"))
    report = {"solver_sha256": sha256(Path(grid_puzzles.__file__).read_bytes()).hexdigest(), "parts": {}}
    with Pool(os.cpu_count()) as pool:
        for part in args.part or parts:
            folder = args.data / "data" / ("evaluation" if part == "evaluation" else "training")
            rows = pool.map(score, [folder / f"{t}.json" for t in parts[part]], chunksize=1)
            count = Counter()
            for r in rows:
                count["answered"] += r["answered"]
                count["trusted"] += r["trusted"]
                count["trusted_solved"] += r["trusted"] and r["solved"]
                count["solved"] += r["solved"]
            report["parts"][part] = {"n": len(rows), **count, "tasks": rows}
            print(part, len(rows), dict(count))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "grid_puzzles.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

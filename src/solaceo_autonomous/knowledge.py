"""Render the verified knowledge base as a readable leaderboard.

Reads only hash-verified completed runs (``research_history``), so nothing unverified
can appear. Usage::

    python -m solaceo_autonomous.knowledge --write docs/KNOWLEDGE.md
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
from typing import Any

from . import research_history as history


def leaderboard(runs: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """dataset -> model_id -> best verified result for that model."""
    board: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for run in runs:
        for dataset_id in run["dataset_ids"]:
            for model_id, metrics in run["development_metrics"].items():
                current = board[dataset_id].get(model_id)
                if current is None or metrics.get("accuracy", 0) > current["accuracy"]:
                    board[dataset_id][model_id] = {
                        "accuracy": metrics.get("accuracy", 0.0),
                        "macro_f1": metrics.get("macro_f1"),
                        "run_id": run["run_id"],
                    }
    return board


def render(runs: list[dict[str, Any]]) -> str:
    board = leaderboard(runs)
    lines = [
        "# Knowledge base: verified results",
        "",
        "Generated from the hash-verified registry by `python -m solaceo_autonomous.knowledge`. Do not edit by hand.",
        "",
        "All results are synthetic development data. *Leave-one-out* holds out one sentence; "
        "*grouped* holds out a whole paraphrase group and is the stricter, more honest test. "
        "Compare scores only within the same protocol.",
        "",
        f"Verified runs: {len(runs)}",
    ]
    for dataset_id in sorted(board):
        lines += ["", f"## {dataset_id}"]
        for title, grouped in (("Leave-one-out", False), ("Grouped (stricter)", True)):
            rows = {m: r for m, r in board[dataset_id].items() if m.endswith("-grouped") == grouped}
            if not rows:
                continue
            lines += ["", f"**{title}**", "", "| Method | Accuracy | Macro-F1 | Run |", "|---|---|---|---|"]
            for model_id, r in sorted(rows.items(), key=lambda item: -item[1]["accuracy"]):
                f1 = "" if r["macro_f1"] is None else f"{r['macro_f1']:.3f}"
                name = model_id.removesuffix("-grouped")
                lines.append(f"| {name} | {r['accuracy']:.3f} | {f1} | `{r['run_id']}` |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render the verified knowledge base")
    parser.add_argument("--write", type=Path, help="Write to this file instead of stdout")
    args = parser.parse_args(argv)
    text = render(history.verified_completed_runs())
    if args.write:
        args.write.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

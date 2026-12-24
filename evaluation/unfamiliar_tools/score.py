"""Adds up the runs in a folder as the README fixed it, and writes scores.json."""
from __future__ import annotations

import json
import random
import sys
from collections import defaultdict
from itertools import product
from pathlib import Path
from statistics import mean
from typing import Any


def solved(g: dict) -> bool: return bool(g["said_done"] and g["true"] and g.get("again"))


def sign_flip(d: list[float]) -> float:
    """Exact, two-sided."""
    seen = abs(sum(d))
    return mean(abs(sum(s * x for s, x in zip(signs, d, strict=True))) >= seen - 1e-12 for signs in product((1, -1), repeat=len(d)))


def interval(d: list[float], n: int = 10_000) -> list[float]:
    rng = random.Random(0)
    means = sorted(mean(rng.choices(d, k=len(d))) for _ in range(n))
    return [round(means[int(n * q)], 3) for q in (0.025, 0.975)]


def main(folder: str) -> dict[str, Any]:
    runs = [json.loads(p.read_text()) for p in sorted(Path(folder).glob("*.*.*.json"))]
    share: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    out: dict[str, Any] = {"runs": len(runs), "arms": {}}
    for r in runs:
        share[r["arm"]][r["tool"]].append(mean(map(solved, r["goals"])))
    for arm, by_tool in share.items():
        mine = [r for r in runs if r["arm"] == arm]
        goals = [g for r in mine for g in r["goals"]]
        answers = [a for r in mine for a in r["answers"]]
        row = {"runs": len(mine), "tools": {t: round(mean(v), 3) for t, v in by_tool.items()}, "solved": sum(map(solved, goals)), "goals": len(goals),
               "share": round(mean(mean(v) for v in by_tool.values()), 3), "false_done": sum(g["said_done"] and not solved(g) for g in goals),
               "calls_per_solved_goal": round(mean(len(g["calls"]) for g in goals if solved(g)), 2) if any(map(solved, goals)) else None,
               "calls_explored": sum(len(r["explored"]) for r in mine),
               "right": sum(a["outcome_right"] for a in answers), "answers": len(answers),
               "right_where_something_changed": sum(a["outcome_right"] for a in answers if a["changes"]), "changes": sum(a["changes"] for a in answers),
               "seconds": round(sum(r["seconds"] for r in mine))}
        if any("guesses" in r for r in mine):  # predictions made before every call while exploring and working, by when they were made
            parts = [[g[2] for r in mine for g in r["guesses"][a:b]] for a, b in ((0, 25), (25, 75), (75, 150), (150, None))]
            row["right_by_call"] = {k: round(mean(p), 3) if p else None for k, p in zip(("1-25", "26-75", "76-150", "later"), parts, strict=True)}
        out["arms"][arm] = row
    ours = {t: mean(v) for t, v in share["learner"].items()}
    for arm, by_tool in share.items():
        if arm != "learner":
            d = [ours[t] - mean(by_tool[t]) for t in sorted(ours)]
            out["arms"][arm]["learner_minus_this"] = {"mean": round(mean(d), 3), "interval": interval(d), "p": round(sign_flip(d), 4),
                                                      "better": sum(x > 0 for x in d), "worse": sum(x < 0 for x in d), "tools": len(d)}
    (Path(folder) / "scores.json").write_text(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    got = main(sys.argv[1])
    for name, row in got["arms"].items():
        print(name, json.dumps(row))

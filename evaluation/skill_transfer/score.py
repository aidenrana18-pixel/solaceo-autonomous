"""Counts what README.md fixed before the test.   python score.py OUT BUDGET"""
from __future__ import annotations

import json
import random
import sys
from collections import defaultdict
from itertools import product
from math import comb
from pathlib import Path
from statistics import mean, median

TRACKS = ("software", "computer", "research")


def exact(wins: int, losses: int) -> float:
    """Two-sided sign test on the tasks where the two arms differ."""
    n = wins + losses
    return min(1.0, 2 * sum(comb(n, k) for k in range(max(wins, losses), n + 1)) / 2 ** n) if n else 1.0


def flips(d: list[float]) -> float:
    """Exact sign-flip test, two-sided. Above 16 environments: 100,000 random flips."""
    d = [x for x in d if x]
    seen, rng = abs(sum(d)) - 1e-12, random.Random(0)
    signs = product((1, -1), repeat=len(d)) if len(d) <= 16 else ([rng.choice((1, -1)) for _ in d] for _ in range(100_000))
    return mean(abs(sum(s * x for s, x in zip(way, d, strict=True))) >= seen for way in signs)


def interval(groups: list[list[float]]) -> list[float]:
    """95% interval of the mean, by drawing environments."""
    rng = random.Random(0)
    means = sorted(mean(x for g in rng.choices(groups, k=len(groups)) for x in g) for _ in range(5000))
    return [round(means[125], 3), round(means[4874], 3)]


def holm(ps: dict[str, float]) -> dict[str, float]:
    out, worst = {}, 0.0
    for i, (k, p) in enumerate(sorted(ps.items(), key=lambda x: x[1])):
        worst = max(worst, min(1.0, p * (len(ps) - i)))
        out[k] = round(worst, 5)
    return out


def main(out: Path, budget: int) -> dict:
    rows = {g: [json.loads(p.read_text()) for p in sorted((out / g).glob("*.json"))] for g in ("round-1", "round-2")}

    def solved(row: dict, arm: str, most: int = budget) -> bool:
        a = row["arms"][arm]
        return a["status"] == "done" and a["trials"] <= most and bool(a["judge"]["right"])

    every = [r for g in rows.values() for r in g]
    result: dict = {"budget": budget, "tasks": {g: len(v) for g, v in rows.items()}, "arms": {}, "directions": {}}
    result["false_done"] = {arm: sum(r["arms"][arm]["status"] == "done" and not r["arms"][arm]["judge"]["right"] for r in every) for arm in every[0]["arms"]}
    result["fell_back"] = {arm: sum(len(r["arms"][arm]["used"]) > 1 for r in every) for arm in every[0]["arms"]}
    for t in TRACKS:
        mine = [r for r in every if r["track"] == t]
        result["arms"][t] = {arm: {"solved": sum(solved(r, arm) for r in mine), "of": len(mine), "median_trials": median(r["arms"][arm]["trials"] for r in mine),
                                   **{f"solved_at_{b}": sum(solved(r, arm, b) for r in mine) for b in (10, 15, 20, 30, 40, 60)}} for arm in mine[0]["arms"]}

    def compare(target: str, arm: str, other: str) -> dict:
        got: dict = {}
        for g, name in ((rows["round-1"], "round-1"), (rows["round-2"], "round-2"), (every, "both")):
            mine = [r for r in g if r["track"] == target]
            wins, losses = (sum(solved(r, a) and not solved(r, b) for r in mine) for a, b in ((arm, other), (other, arm)))
            by_env: dict[str, list[float]] = defaultdict(list)
            for r in mine:
                by_env[r["env"]].append(solved(r, arm) - solved(r, other))
            fewer = [r["arms"][other]["trials"] - r["arms"][arm]["trials"] for r in mine]
            got[name] = {"tasks": len(mine), "with": sum(solved(r, arm) for r in mine), "without": sum(solved(r, other) for r in mine), "wins": wins, "losses": losses, "p": exact(wins, losses),
                         "gain": round((wins - losses) / len(mine), 3), "interval": interval(list(by_env.values())), "envs": len(by_env), "envs_better": sum(sum(v) > 0 for v in by_env.values()),
                         "envs_worse": sum(sum(v) < 0 for v in by_env.values()), "p_envs": round(flips([mean(v) for v in by_env.values()]), 5),
                         "fewer_trials_median": median(fewer), "tasks_with_fewer": sum(x > 0 for x in fewer), "tasks_with_more": sum(x < 0 for x in fewer)}
        return got

    for source in TRACKS:
        for target in TRACKS:
            if source != target:
                result["directions"][f"{source} -> {target}"] = compare(target, source, "off")
    corrected = holm({d: r["both"]["p"] for d, r in result["directions"].items()})
    for d, r in result["directions"].items():
        r["p_holm"] = corrected[d]
        r["transfer"] = bool(all(r[g]["wins"] > r[g]["losses"] and r[g]["p"] < 0.05 for g in ("round-1", "round-2")) and corrected[d] < 0.05
                             and r["both"]["p_envs"] < 0.05)
    result["compared"] = {f"{arm} on {t}, against {other}": compare(t, arm, other)["both"] for t in TRACKS
                          for arm, other in ((t, "off"), ("untrained", "off"), ("textbook", "off"), *((s, x) for s in TRACKS if s != t for x in ("untrained", "textbook", t)))}
    (out / "scores.json").write_text(json.dumps(result, indent=1) + "\n")
    return result


if __name__ == "__main__":
    got = main(Path(sys.argv[1]), int(sys.argv[2]))
    print(json.dumps({k: got[k] for k in ("tasks", "false_done", "fell_back", "arms")}, indent=None))
    for d, r in got["directions"].items():
        print(d, "TRANSFER" if r["transfer"] else "not shown", r["p_holm"], *(f"| {g}: {r[g]['without']} -> {r[g]['with']} of {r[g]['tasks']} (+{r[g]['wins']} -{r[g]['losses']}, p={r[g]['p']:.4f})" for g in ("round-1", "round-2")),
              "envs", r["both"]["envs_better"], r["both"]["envs_worse"], r["both"]["p_envs"], "gain", r["both"]["gain"], r["both"]["interval"])
    for d, r in got["compared"].items():
        print(d, f"{r['without']} -> {r['with']} of {r['tasks']} (+{r['wins']} -{r['losses']}, p={r['p']:.4f})", "fewer trials", r["fewer_trials_median"])

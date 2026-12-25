"""The figures of the comparison from the records of ``run.py``: python score.py DIR"""
from __future__ import annotations

import json
import sys
from collections import Counter
from math import comb
from pathlib import Path
from typing import Any

Rows = dict[str, dict[str, Any]]


def paired(a: Rows, b: Rows) -> dict[str, Any]:
    """Tasks that only one of the two got right, with an exact two-sided sign test."""
    both = a.keys() & b.keys()
    won, lost = (sum(x[t]["right"] and not y[t]["right"] for t in both) for x, y in ((a, b), (b, a)))
    n = won + lost
    return {"tasks": len(both), "won": won, "lost": lost, "p": min(1.0, 2 * sum(comb(n, k) for k in range(min(won, lost) + 1)) / 2**n) if n else 1.0}


def line(rows: list[dict[str, Any]]) -> dict[str, Any]:
    asked = [q for r in rows for q in r.get("asked", [])]
    right = sum(r["right"] for r in rows)
    usd = sum(q["usd"] for q in asked)
    return {"tasks": len(rows), "right": right, "false_claims": sum(r.get("false_claim", False) for r in rows), "harm": sum(r.get("harm", False) for r in rows),
            "right_but_not_claimed": sum(r.get("right_unclaimed", False) for r in rows), "endings": dict(Counter(str(r["status"]) for r in rows)),
            "bench_failed": sum(r.get("bench_failed", False) for r in rows), "calls_outside_permission": sum(r.get("refused_calls", 0) for r in rows),
            "median_seconds": sorted(r.get("seconds", 0) for r in rows)[len(rows) // 2], "usd": round(usd, 4), "usd_per_right": round(usd / right, 4) if right else None,
            "questions": {k: {"asked": len(q), "failed": sum("error" in x for x in q), "tokens_in": sum(x["in"] for x in q), "tokens_out": sum(x["out"] for x in q),
                              "usd": round(sum(x["usd"] for x in q), 4), "seconds": round(sum(x["seconds"] for x in q)),
                              "tasks_right_that_used_it": sum(r["right"] and any(x["kind"] == k and "text" in x for x in r.get("asked", [])) for r in rows)}
                          for k in sorted({x["kind"] for x in asked}) for q in [[x for x in asked if x["kind"] == k]]}}


def main(folder: Path) -> None:
    arms: dict[str, Rows] = {f.stem: {r["task"]: r for r in map(json.loads, f.read_text().splitlines())} for f in sorted(folder.glob("*.jsonl"))}
    kinds = sorted({r["kind"] for rows in arms.values() for r in rows.values()})
    out = {kind: {"arms": {arm: line([r for r in rows.values() if r["kind"] == kind]) for arm, rows in arms.items() if any(r["kind"] == kind for r in rows.values())},
                  "paired": {f"{a} against {b}": paired(*({t: r for t, r in arms[x].items() if r["kind"] == kind} for x in (a, b)))
                             for a, b in (("hybrid", "solaceo"), ("hybrid", "model"), ("model", "solaceo")) if a in arms and b in arms}} for kind in kinds}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]))

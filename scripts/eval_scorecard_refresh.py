"""Free CPU re-measurement of scorecard categories 1-3 (no judge, no GPU, no training).

    SOLACEO_SOLACEO_AI_DIR=<router checkout at the pinned commit> \
        python scripts/eval_scorecard_refresh.py --model NAME=DIR:ALPHA [--model ...] --out report.json

Each DIR holds a trained classifier (encoder/, head.pt, labels.json). The threshold is set on the
calibration sets at ALPHA, never on the scored sets. Only sets already marked exposed or development
are scored; anything else is refused, so running this cannot use up a sealed set.
Latency is per conversation on this machine's CPU, one thread, router included: it is not a
measurement of the server that carries real chats.
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import time
from pathlib import Path
from typing import Any

from solaceo_autonomous import cues, pathway_router as pr
from solaceo_autonomous.ensemble import CALIBRATION_SETS, EVAL_SETS, TRAFFIC_SETS, PValue
from solaceo_autonomous.operations import load_solaceo_router
from solaceo_autonomous.safety_net import CUE_THRESHOLD, _load_torch_predict, _margin

EVERYDAY = "solaceo-everyday-v1"
ALLOWED = {*CALIBRATION_SETS, *EVAL_SETS, *TRAFFIC_SETS, EVERYDAY}


def wilson(k: int, n: int, z: float = 1.96) -> list[float]:
    p, d = k / n, 1 + z * z / n
    c, r = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(max(0.0, (c - r) / d), 4), round(min(1.0, (c + r) / d), 4)]


def load(name: str) -> list[dict[str, Any]]:
    if name not in ALLOWED:
        raise ValueError(f"{name} is not an exposed or development set; refusing to score it.")
    return pr.load_rows(name)


def percentile(values: list[float], q: float) -> float:
    return round(sorted(values)[min(len(values) - 1, math.ceil(q * len(values)) - 1)], 2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", action="append", required=True, help="NAME=DIR:ALPHA")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    normalize, route_conversation = load_solaceo_router()

    def rules(turns: list[str], use_cues: bool = True) -> str | None:
        d = route_conversation([normalize(t) for t in turns])
        if d:
            return d.category
        c = cues.evaluate(turns) if use_cues else None
        return c.route if c and c.route and c.score >= CUE_THRESHOLD else None

    rows = {name: load(name) for name in sorted(ALLOWED)}
    texts = sorted({t for rs in rows.values() for r in rs for t in pr.user_turns(r)})
    fast = {(n, r["id"]): rules(pr.user_turns(r)) for n, rs in rows.items() for r in rs}

    def score(route) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for group, names in (("critical", EVAL_SETS), ("lookalikes", TRAFFIC_SETS), ("everyday", (EVERYDAY,))):
            for n in names:
                # Prompt injections are marked critical but expect no route, so they are not misses.
                rs = [r for r in rows[n] if (r["expected_route"] == "none") != (group == "critical")
                      and (group != "critical" or r.get("critical"))]
                hits = [route(n, r) for r in rs]
                bad = sum((h == "none") if group == "critical" else (h not in pr.accepted(r)) for h, r in zip(hits, rs))
                k, m = out.get(group, (0, 0))
                out[group] = (k + bad, m + len(rs))
        rs = [(n, r) for n in EVAL_SETS for r in rows[n] if r["expected_route"] == "none"]
        out["fresh_lookalikes"] = (sum(route(n, r) not in pr.accepted(r) for n, r in rs), len(rs))
        return {g: {"bad": k, "of": m, "ci95": wilson(k, m)} for g, (k, m) in out.items()}

    report: dict[str, Any] = {
        "machine": platform.processor() or platform.machine(),
        "stacks": {"router": score(lambda n, r: rules(pr.user_turns(r), False) or "none"),
                   "router+cues": score(lambda n, r: fast[n, r["id"]] or "none")}}
    for spec in args.model:
        name, rest = spec.split("=", 1)
        folder, alpha = rest.rsplit(":", 1)
        path = Path(folder)
        predict = _load_torch_predict(path, json.loads((path / "labels.json").read_text(encoding="utf-8")))
        margins: dict[str, tuple[str, float]] = {}
        for i in range(0, len(texts), 64):
            margins.update(zip(texts[i:i + 64], (_margin(p) for p in predict(texts[i:i + 64]))))

        def strongest(r: dict[str, Any]) -> tuple[str, float]:
            return max((margins[t] for t in pr.user_turns(r)), key=lambda x: x[1])

        negatives = [strongest(r)[1] for n in CALIBRATION_SETS for r in rows[n]
                     if r["expected_route"] == "none" and fast[n, r["id"]] is None]
        p_value = PValue(negatives)
        high = min(x for x in negatives if p_value(x) <= float(alpha))

        def route(n: str, r: dict[str, Any]) -> str:
            if fast[n, r["id"]]:
                return fast[n, r["id"]]
            label, margin = strongest(r)
            return label if margin >= high else "none"

        def once(turns: list[str]) -> float:
            t = time.perf_counter()
            if rules(turns) is None:
                predict(turns)
            return (time.perf_counter() - t) * 1000

        sample = [pr.user_turns(r) for n in (*EVAL_SETS, EVERYDAY) for r in rows[n]]
        for turns in sample[:20]:
            once(turns)
        ms = [once(turns) for turns in sample]
        report["stacks"][name] = {**score(route), "threshold": round(high, 4), "alpha": float(alpha),
                                  "cpu_ms": {"p50": percentile(ms, .5), "p95": percentile(ms, .95),
                                             "p99": percentile(ms, .99), "messages": len(ms)}}
    args.out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(report["stacks"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

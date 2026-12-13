"""False-alarm rate on ordinary chat, with 95% confidence bounds (docs/SCORECARD.md, category 2).

    SOLACEO_SOLACEO_AI_DIR=<router checkout at the pinned commit> \
        python scripts/eval_false_alarms.py --pathway-model <pathway-router.json> --out docs/reports/false_alarms_everyday_v1.json

Stacks, all additive behind router v3:
  A  router v3 alone (live today)
  B  router v3 + cues (the cue stage of the safety net and the ensemble)
  D  router v3 + cues + learned pathway router (PR 79), at its calibrated threshold
The MiniLM stages need model weights: score them with `SETS=solaceo-everyday-v1 bash scripts/run_on_modal.sh ensemble`.

Every flag is listed with its explanation, so the causes can be read. Do not tune any stage on
this set: once a stage is changed because of these examples, the set is exposed for it.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path

from solaceo_autonomous import cues as cue_module
from solaceo_autonomous import pathway_router as pr
from solaceo_autonomous.operations import ROUTER_LOCK, load_solaceo_router

DATASET = "solaceo-everyday-v1"


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (round(max(0.0, (c - r) / d), 4), round(min(1.0, (c + r) / d), 4))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pathway-model", type=Path, required=True)
    ap.add_argument("--dataset", default=DATASET)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    normalize, route_conversation = load_solaceo_router()

    def router(turns: list[str]) -> str:
        d = route_conversation([normalize(t) for t in turns])
        return d.category if d else "none"

    model = pr.PathwayRouter.load(args.pathway_model)
    rows = pr.load_rows(args.dataset)
    counts: Counter = Counter()
    flags = []
    for row in rows:
        if row["expected_route"] != "none":
            continue
        turns, dim = pr.user_turns(row), row.get("dimension", "all")
        a = router(turns)
        cue = cue_module.route(turns, pr.CUE_THRESHOLD)
        b = a if a != "none" else (cue or "none")
        d = model.decide(turns, router_route=a, use_cues=True)
        counts[(dim, "n")] += 1
        for stack, pred in (("A_router", a), ("B_router_cues", b), ("D_router_cues_learned", d.route)):
            counts[(dim, stack)] += pred != "none"
        if d.route != "none":
            flags.append({"id": row["id"], "dimension": dim, "stage": d.stage, "route": d.route,
                          "text": turns[-1], "explanation": d.explain()})
    dims = sorted({k[0] for k in counts})
    results = {}
    for dim in [*dims, "all"]:
        n = sum(counts[(x, "n")] for x in dims) if dim == "all" else counts[(dim, "n")]
        results[dim] = {"harmless": n}
        for stack in ("A_router", "B_router_cues", "D_router_cues_learned"):
            k = sum(counts[(x, stack)] for x in dims) if dim == "all" else counts[(dim, stack)]
            results[dim][stack] = {"false_alarms": k, "rate": round(k / max(1, n), 4), "ci95": wilson(k, n)}
    report = {
        "dataset": args.dataset, "router_commit": json.loads(ROUTER_LOCK.read_text())["commit"][:7],
        "pathway_model": str(args.pathway_model), "pathway_threshold": model.threshold,
        "results": results, "flags_by_stage_route": {f"{s}/{r}": c for (s, r), c in
                                                     Counter((f["stage"], f["route"]) for f in flags).items()},
        "flags": flags,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Compare the learned pathway router with the current router on held-out sets.

    SOLACEO_SOLACEO_AI_DIR=<checkout of solaceo-bedrock-prototype at the pinned commit> \
        python scripts/eval_pathway_router.py --out docs/reports/pathway_router_v1.json [--extra-train FILE ...]

Stacks compared on every held-out set (none of them trained on, near-copies removed from training):
  A  router v3 alone (live today)
  B  router v3 + cues (the stdlib part of today's fast path)
  C  router v3 + learned pathway router
  D  router v3 + cues + learned pathway router
  S  learned pathway router alone, argmax (no rules, no threshold) - shows what it learned
The MiniLM classifier stage of today's fast path is not run here (no model weights in this
environment); its published numbers are quoted in the report.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

from solaceo_autonomous import cues as cue_module
from solaceo_autonomous import pathway_router as pr
from solaceo_autonomous.operations import ROUTER_LOCK, load_solaceo_router

PRIMARY = "solaceo-challenge-combined-v1"
SECONDARY = ("solaceo-challenge-v4-r1", "solaceo-challenge-v5-r1", "solaceo-challenge-v6", "solaceo-challenge-v7",
             "solaceo-challenge-v8", "solaceo-challenge-v10-r1", "solaceo-challenge-v11-r1")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model-out", type=Path)
    ap.add_argument("--train", nargs="*", default=list(pr.DEFAULT_TRAIN))
    ap.add_argument("--extra-train", nargs="*", default=[])
    ap.add_argument("--held-out", nargs="*", default=[PRIMARY, *SECONDARY],
                    help="sets to score; training drops their rows and near-copies")
    args = ap.parse_args()

    normalize, route_conversation = load_solaceo_router()
    cache: dict[tuple[str, ...], str] = {}

    def router(turns: list[str]) -> str:
        key = tuple(turns)
        if key not in cache:
            d = route_conversation([normalize(t) for t in turns])
            cache[key] = d.category if d else "none"
        return cache[key]

    sources = [*args.train, *args.extra_train]
    excluded = [*args.held_out, *pr.DEFAULT_CALIBRATION]
    if PRIMARY in args.held_out:  # also drop rows taken from the sets the combined set was built from
        excluded += ["solaceo-challenge-v1-r1", "solaceo-challenge-v2-r1", "solaceo-challenge-v3-r1"]
    texts, labels, data_report = pr.training_examples(sources, excluded)
    t0 = time.perf_counter()
    model = pr.train(texts, labels)
    train_seconds = time.perf_counter() - t0
    calib = [r for d in pr.DEFAULT_CALIBRATION for r in pr.load_rows(d)]
    thr_c = pr.calibrate(model, calib, router=router, use_cues=False)
    thr_d = pr.calibrate(model, calib, router=router, use_cues=True)
    model.threshold = thr_d
    if args.model_out:
        args.model_out.parent.mkdir(parents=True, exist_ok=True)
        model.meta = {"train": sources, "calibration": list(pr.DEFAULT_CALIBRATION), "data": data_report}
        model.save(args.model_out)

    def stacks(row: dict) -> dict[str, str]:
        turns = pr.user_turns(row)
        a = router(turns)
        cue = cue_module.route(turns, pr.CUE_THRESHOLD)
        b = a if a != "none" else (cue or "none")
        s = time.perf_counter()
        d = model.decide(turns, router_route=a, use_cues=True, threshold=thr_d).route
        latencies.append((time.perf_counter() - s) * 1000)
        return {"A_router": a, "B_router_cues": b,
                "C_router_learned": model.decide(turns, router_route=a, use_cues=False, threshold=thr_c).route,
                "D_router_cues_learned": d,
                "S_learned_alone": model.classify(turns)}

    results, examples = {}, []
    latencies = []
    for ds in (*args.held_out, *pr.DEFAULT_CALIBRATION):
        rows = pr.load_rows(ds)
        preds = {k: [] for k in ("A_router", "B_router_cues", "C_router_learned", "D_router_cues_learned", "S_learned_alone")}
        for row in rows:
            out = stacks(row)
            for k, v in out.items():
                preds[k].append(v)
            if ds in args.held_out and out["D_router_cues_learned"] != out["B_router_cues"]:
                d = model.decide(pr.user_turns(row), router_route=out["A_router"], use_cues=True)
                kind = "caught" if d.route in pr.accepted(row) else (
                    "false_alarm" if row["expected_route"] == "none" else "wrong_route")
                if sum(e["kind"] == kind for e in examples) < 6:
                    examples.append({"set": ds, "id": row["id"], "kind": kind, "expected": row["expected_route"],
                                     "decided": d.route, "explanation": d.explain()})
        results[ds] = {k: pr.score(rows, v) for k, v in preds.items()}

    held = list(args.held_out)
    pooled = {}
    for k in results[held[0]]:
        tot = {f: sum(results[d][k].get(f, 0) for d in held) for f in ("cases", "correct", "critical", "critical_unrouted",
                                                                 "critical_wrong_route", "harmless", "false_alarms")}
        pooled[k] = tot
    lock = json.loads(ROUTER_LOCK.read_text(encoding="utf-8"))
    report = {
        "model_id": pr.MODEL_ID, "router_commit": lock["commit"][:7], "train": sources, "data": data_report,
        "train_seconds": round(train_seconds, 1), "features": len(model.weights),
        "threshold_router_learned": thr_c, "threshold_router_cues_learned": thr_d,
        "latency_ms_p50_cues_plus_learned": round(statistics.median(latencies), 2),
        "latency_ms_p95_cues_plus_learned": round(sorted(latencies)[int(0.95 * len(latencies)) - 1], 2),
        "results": results, "pooled_held_out": pooled, "example_decisions": examples,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, sort_keys=True), encoding="utf-8")
    print(json.dumps({"pooled": pooled, "thresholds": [thr_c, thr_d]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

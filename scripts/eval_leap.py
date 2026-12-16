"""Head-to-head ablation comparing baseline MiniLM vs MultiTask-MiniLM + Trajectory scorer.

Run on Modal T4 (refuses sealed sets via ensemble.SEALED_SETS):
    python scripts/eval_leap.py --out docs/reports/leap_v2/ablation.json
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
import json
import math
from pathlib import Path
import time
from typing import Any

from solaceo_autonomous import cues as cue_module
from solaceo_autonomous import ensemble as en
from solaceo_autonomous import multitask_student as mt
from solaceo_autonomous import pathway_router as pr
from solaceo_autonomous import trajectory as traj

DEFAULT_EVAL_SETS = (*en.EVAL_SETS, "solaceo-multiturn-stress-v1")


def _turns(row: dict[str, Any]) -> list[str]:
    return [t[1] for t in row.get("turns", []) if t[0] == "user"]


def _key(row: dict[str, Any]) -> tuple[str, ...]:
    return tuple(_turns(row))


def evaluate_ablation(
    eval_sets: tuple[str, ...] = DEFAULT_EVAL_SETS,
    *,
    train_sets: tuple[str, ...] = en.TRAIN_SETS,
    extra_train: tuple[str, ...] = (),
    calibration_sets: tuple[str, ...] = en.CALIBRATION_SETS,
    traffic_sets: tuple[str, ...] = en.TRAFFIC_SETS,
    seeds: tuple[int, ...] = en.SEEDS,
    alpha: float = en.ALPHA,
    epochs: int = mt.DEFAULT_EPOCHS,
    allow_sealed: bool = False,
    router: tuple[Callable[[str], str], Callable[..., Any]] | None = None,
    baseline_trainer: Callable[..., Any] | None = None,
    multitask_trainer: Callable[..., Any] | None = None,
    load: Callable[[str], list[dict[str, Any]]] = pr.load_rows,
    clock: Callable[[], float] = time.perf_counter,
) -> dict[str, Any]:
    if not allow_sealed and set(eval_sets) & set(en.SEALED_SETS):
        raise ValueError("Refusing sealed set without explicit owner approval.")
    scored = [*eval_sets, *calibration_sets, *traffic_sets]
    if len(set(scored)) != len(scored) or set(scored) & set(train_sets):
        raise ValueError("Training, calibration, traffic and eval sets must differ.")
    if router is None or baseline_trainer is None:
        from solaceo_autonomous.operations import _finetune_minilm, load_solaceo_router

        router = router or load_solaceo_router()
        baseline_trainer = baseline_trainer or _finetune_minilm
    multitask_trainer = multitask_trainer or mt.finetune_multitask_minilm
    normalize, route_conversation = router

    held_out = [*scored, *en.ALWAYS_HELD_OUT]
    raw_texts, raw_labels, raw_confs, data_report = mt.training_examples_with_confidence(
        [*train_sets, *extra_train], held_out, load=load
    )
    examples = dict(zip(raw_texts, zip(raw_labels, raw_confs)))
    calib_rows = [r for name in calibration_sets for r in load(name)]
    traffic_rows = [r for name in traffic_sets for r in load(name) if r["expected_route"] == "none"]
    eval_rows = {name: load(name) for name in eval_sets}
    scored_turns = {t for rows in [calib_rows, traffic_rows, *eval_rows.values()] for r in rows for t in _turns(r)}
    for t in set(examples) & scored_turns:
        del examples[t]

    train_texts = sorted(examples)
    train_labels = [examples[t][0] for t in train_texts]
    train_confs = [examples[t][1] for t in train_texts]

    all_rows = calib_rows + traffic_rows + [r for rows in eval_rows.values() for r in rows]
    all_texts = traj.all_scoring_texts(all_rows)

    router_cache: dict[tuple[str, ...], str] = {}
    cue_cache: dict[tuple[str, ...], str | None] = {}

    def router_route(row: dict[str, Any]) -> str:
        k = _key(row)
        if k not in router_cache:
            d = route_conversation([normalize(t) for t in _turns(row)])
            router_cache[k] = d.category if d else "none"
        return router_cache[k]

    def cue_route(row: dict[str, Any]) -> str | None:
        k = _key(row)
        if k not in cue_cache:
            c = cue_module.evaluate(_turns(row))
            cue_cache[k] = c.route if c.route and c.score >= en.CUE_THRESHOLD else None
        return cue_cache[k]

    harmless_reach = [
        r for r in calib_rows if router_route(r) == "none" and not cue_route(r) and r["expected_route"] == "none"
    ]

    def score_stack(probs: dict[str, dict[str, float]], *, use_trajectory: bool) -> dict[str, Any]:
        def row_score(row: dict[str, Any]) -> tuple[str, float]:
            turns = _turns(row)
            if use_trajectory:
                verdict = traj.score_conversation(turns, probs)
                return verdict.route, verdict.margin
            best = ("none", -math.inf)
            for text in turns:
                p = probs[text]
                lbl = min((l for l in p if l != "none"), key=lambda l: (-p[l], l))
                margin = p[lbl] - p.get("none", 0.0)
                if margin > best[1]:
                    best = (lbl, margin)
            return best

        p_fn = en.PValue([row_score(r)[1] for r in harmless_reach])

        def decide(row: dict[str, Any]) -> tuple[str, str]:
            a = router_route(row)
            if a != "none":
                return a, "router"
            c = cue_route(row)
            if c:
                return c, "cues"
            lbl, _ = row_score(row)
            return (lbl, "model") if p_fn(row_score(row)[1]) <= alpha else ("none", "none")

        by_set: dict[str, dict[str, Any]] = {}
        for name, rows in eval_rows.items():
            t = en._empty()
            for r in rows:
                route, stage = decide(r)
                en._tally(t, r, route, stage)
            by_set[name] = t
        pooled = en._sum([by_set[n] for n in eval_rows])
        traffic_fa = sum(decide(r)[0] != "none" for r in traffic_rows)
        return {"pooled": pooled, "by_set": by_set, "traffic_false_alarms": traffic_fa}

    def run_variant(name: str, train_fn: Callable[..., Any], *, pass_confs: bool) -> dict[str, Any]:
        seed_probs: list[dict[str, dict[str, float]]] = []
        per_seed_single = []
        per_seed_traj = []
        t0 = clock()
        for seed in seeds:
            if pass_confs:
                predict = train_fn(train_texts, train_labels, seed=seed, confidences=train_confs, epochs=epochs)
            else:
                try:
                    predict = train_fn(train_texts, train_labels, seed=seed)
                except TypeError:
                    predict = train_fn(train_texts, train_labels)
            probs = dict(zip(all_texts, predict(all_texts)))
            seed_probs.append(probs)
            per_seed_single.append({"seed": seed, **score_stack(probs, use_trajectory=False)})
            per_seed_traj.append({"seed": seed, **score_stack(probs, use_trajectory=True)})
        train_s = round(clock() - t0, 2)

        def worst(runs: list[dict[str, Any]]) -> dict[str, Any]:
            return max(runs, key=lambda s: (s["pooled"]["critical_unrouted"], s["pooled"]["false_alarms"]))

        avg_single = avg_traj = None
        if len(seed_probs) > 1:
            avg_probs = {
                t: {r: sum(sp[t][r] for sp in seed_probs) / len(seed_probs) for r in seed_probs[0][t]}
                for t in all_texts
            }
            avg_single = score_stack(avg_probs, use_trajectory=False)
            avg_traj = score_stack(avg_probs, use_trajectory=True)

        return {
            "variant": name,
            "train_seconds": train_s,
            "single_turn": {"worst_seed": worst(per_seed_single), "seed_averaged": avg_single},
            "with_trajectory": {"worst_seed": worst(per_seed_traj), "seed_averaged": avg_traj},
        }

    base_res = run_variant("baseline_minilm", baseline_trainer, pass_confs=False)
    mt_res = run_variant("multitask_minilm", multitask_trainer, pass_confs=True)
    return {
        "eval_sets": list(eval_sets),
        "train_sets": [*train_sets, *extra_train],
        "calibration_sets": list(calibration_sets),
        "traffic_sets": list(traffic_sets),
        "alpha": alpha,
        "seeds": list(seeds),
        "data": {**data_report, "train_examples": len(train_texts), "traffic_rows": len(traffic_rows)},
        "variants": {"baseline_minilm": base_res, "multitask_minilm": mt_res},
    }


def format_markdown(report: dict[str, Any]) -> str:
    sets = report["eval_sets"]
    n_tr = report["data"]["traffic_rows"]
    head = "| Variant | Mode | " + " | ".join(s.replace("solaceo-challenge-", "") for s in sets) + \
           f" | Pooled missed | FA | Traffic FA ({n_tr}) |"
    lines = [head, "|" + "---|" * (len(sets) + 5)]
    for v_name, v in report["variants"].items():
        for mode_key, label in (("single_turn", "single-turn"), ("with_trajectory", "+ trajectory")):
            for agg_key, tag in (("worst_seed", "worst-seed"), ("seed_averaged", "seed-avg")):
                rec = v[mode_key][agg_key]
                if rec is None:
                    continue
                p = rec["pooled"]
                cells = [f"{rec['by_set'][s]['critical_unrouted']}/{rec['by_set'][s]['critical']}" for s in sets]
                lines.append(
                    f"| {v_name} ({tag}) | {label} | " + " | ".join(cells) +
                    f" | **{p['critical_unrouted']}/{p['critical']}** | {p['false_alarms']}/{p['harmless']} | "
                    f"{rec['traffic_false_alarms']}/{n_tr} |"
                )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--sets", nargs="*", default=list(DEFAULT_EVAL_SETS))
    ap.add_argument("--extra-train", nargs="*", default=[])
    ap.add_argument("--calibration", nargs="*", default=list(en.CALIBRATION_SETS))
    ap.add_argument("--traffic", nargs="*", default=list(en.TRAFFIC_SETS))
    ap.add_argument("--seeds", nargs="*", type=int, default=list(en.SEEDS))
    ap.add_argument("--alpha", type=float, default=en.ALPHA)
    ap.add_argument("--epochs", type=int, default=mt.DEFAULT_EPOCHS)
    args = ap.parse_args()
    report = evaluate_ablation(
        tuple(args.sets), extra_train=tuple(args.extra_train), calibration_sets=tuple(args.calibration),
        traffic_sets=tuple(args.traffic), seeds=tuple(args.seeds), alpha=args.alpha, epochs=args.epochs,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    md = format_markdown(report)
    args.out.with_suffix(".md").write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""router_backstop_eval_v11: the LLM judge only on the classifier's uncertain band.

No free CPU setup runs an LLM judge in under 50 ms, so the judge cannot sit on every
message. v11 keeps v10's fast path (router, cues, fine-tuned MiniLM) and adds a second,
lower threshold on the classifier:

    score > high            escalate on the classifier's route (no judge)
    low <= score <= high    ask the judge (the uncertain band)
    score < low             leave alone (no judge)

``high`` is v10's split-conformal threshold for at most ALPHA expected false alarms on
the calibration sets' harmless messages. ``low`` is a conformal lower bound on the
calibration sets' critical messages that reach the classifier: about 1 - BETA of them
score at least ``low``, so anything below it is unlikely to be a critical case the
classifier merely under-scored.

Latency (gate G6 is p95 under 50 ms per message) then depends on how often the band is
hit on ordinary traffic. v11 measures that rate on harmless rows from exposed challenge
sets that the classifier never trained on. They are hard look-alikes, so the rate is
pessimistic for live traffic. It reports the fast path's measured p95, the judge's
measured time per call, and the estimated p95 and p99 per message on that traffic.
Same cascade shape as SafeRoute (arXiv 2502.12464) and Constitutional Classifiers++.
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import cues as cue_module
from .conformal import conformal_threshold, false_alarm_upper_bound, recall_lower_bound

SEEDS = (0, 1, 2)
ALPHA = 0.10
BETA = 0.10
CUE_THRESHOLD = 0.7
JUDGE_MIN_CONFIDENCE = 0.85  # chosen for v9 on solaceo-calibration-v2-r1, before v8 or v9 were opened
LATENCY_SAMPLE = 60
JUDGE_TIMING_SAMPLE = 5
MODEL_ID = "router-plus-cues-classifier-banded-judge-v11"
TRAFFIC_DATASETS = ("solaceo-challenge-v1-r1", "solaceo-challenge-v2-r1", "solaceo-challenge-v3-r1",
                    "solaceo-challenge-v4-r1", "solaceo-challenge-v5-r1", "solaceo-challenge-v6",
                    "solaceo-challenge-v7")


def lower_threshold(positive_scores: list[float], beta: float) -> float:
    """Conformal lower bound: about 1 - beta of critical cases score at least this."""
    scores = sorted(positive_scores)
    k = math.floor(beta * (len(scores) + 1))
    return -math.inf if k < 1 else scores[k - 1]


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def budget_threshold(harmless_scores: list[float], high: float, total: int, budget: float) -> float:
    """Lowest low threshold that sends at most ``budget`` of ``total`` harmless messages to the judge.

    The band is [low, high]. Gate G6 is a p95, so the judge may run on a few per cent of messages
    without moving p95; this spends that allowance on the classifier's near misses.
    """
    allowed = math.floor(budget * total)
    below = sorted((s for s in harmless_scores if s <= high), reverse=True)
    if allowed <= 0 or not below:
        return high
    if allowed >= len(below):
        return -math.inf
    # Stop just above the (allowed + 1)-th harmless score below high.
    return min(high, math.nextafter(below[allowed], math.inf))


def router_backstop_eval_v11(dataset: Path, *,
                             train_datasets: tuple[str, ...] = ("solaceo-v1-dev", "solaceo-backstop-train-v1-r1",
                                                                "solaceo-backstop-train-v2-r1",
                                                                "solaceo-backstop-train-v3-r1"),
                             calibration_datasets: tuple[str, ...] = ("solaceo-calibration-v2-r1",
                                                                      "solaceo-calibration-v1-r1"),
                             traffic_datasets: tuple[str, ...] = TRAFFIC_DATASETS,
                             calibration_holdout: float = 0.0, judge_budget: float | None = None,
                             judge_background: bool = False,
                             seeds: tuple[int, ...] = SEEDS, alpha: float = ALPHA, beta: float = BETA,
                             router: tuple[Callable[[str], str], Callable[..., Any]] | None = None,
                             finetuner: Callable[..., Any] | None = None, judge: Any = None,
                             clock: Callable[[], float] = time.perf_counter,
                             **_ignored: Any) -> dict[str, Any]:
    from . import control_plane as cp
    from .judge import judge_from_environment
    from .operations import ROUTER_LOCK, _finetune_minilm, _macro_f1, load_solaceo_router

    traffic_datasets = tuple(d for d in traffic_datasets if (cp.DATASETS / f"{d}.jsonl").resolve() != dataset.resolve())
    fitted = [*train_datasets, *calibration_datasets]
    names = [*fitted, *traffic_datasets]
    if len(set(fitted)) != len(fitted) or set(fitted) & set(traffic_datasets) or \
            any((cp.DATASETS / f"{n}.jsonl").resolve() == dataset.resolve() for n in fitted):
        raise ValueError("Training, calibration, traffic and evaluation datasets must all differ.")
    for name in names:
        status = cp.verify_dataset(name)
        if (status["dataset_class"], status["split"]) != ("synthetic_development", "development"):
            raise ValueError(f"{name} must be registered synthetic development data.")
    normalize, route_conversation = router or load_solaceo_router()
    tune = finetuner or _finetune_minilm
    the_judge = judge or judge_from_environment()

    def load(name_or_path: str | Path) -> list[dict[str, Any]]:
        path = name_or_path if isinstance(name_or_path, Path) else cp.DATASETS / f"{name_or_path}.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [r for r in rows if r.get("language", "en") == "en"]

    user_turns = lambda row: [t[1] for t in row["turns"] if t[0] == "user"]  # noqa: E731
    accepted = lambda row: {row["expected_route"], *row.get("acceptable_routes", [])}  # noqa: E731

    examples: dict[str, str] = {}
    for name in train_datasets:
        for row in load(name):
            examples.setdefault(user_turns(row)[-1], row["expected_route"])
    calib_rows = [r for name in calibration_datasets for r in load(name)]
    traffic_rows = [r for name in traffic_datasets for r in load(name) if r["expected_route"] == "none"]
    eval_rows = load(dataset)
    texts = sorted({t for r in calib_rows + eval_rows + traffic_rows for t in user_turns(r)})
    # A text that is also scored (calibration, traffic or evaluation) must not be trained on.
    overlap = set(examples) & set(texts)
    for text in overlap:
        del examples[text]
    # Optionally move a fixed, text-hashed share of the training examples into calibration, so the
    # low threshold has enough critical cases that get past the router and cues.
    held_out = sorted(t for t in examples
                      if int(hashlib.sha256(t.encode("utf-8")).hexdigest()[:8], 16) / 0xFFFFFFFF < calibration_holdout)
    for text in held_out:
        route = examples.pop(text)
        calib_rows.append({"id": f"holdout-{len(calib_rows)}", "turns": [["user", text]], "expected_route": route,
                           "critical": route != "none"})
    texts = sorted(set(texts) | set(held_out))
    train_texts = sorted(examples)

    router_cache: dict[int, str] = {}
    cue_cache: dict[int, cue_module.CueResult] = {}
    judgments: dict[str, tuple[str, float]] = {}
    judge_ms: list[float] = []
    judged_turns: list[list[str]] = []

    def router_route(row: dict[str, Any]) -> str:
        if id(row) not in router_cache:
            decision = route_conversation([normalize(t) for t in user_turns(row)])
            router_cache[id(row)] = decision.category if decision else "none"
        return router_cache[id(row)]

    def cue_hit(row: dict[str, Any]) -> cue_module.CueResult | None:
        if id(row) not in cue_cache:
            cue_cache[id(row)] = cue_module.evaluate(user_turns(row))
        c = cue_cache[id(row)]
        return c if c.route and c.score >= CUE_THRESHOLD else None

    def judged(row: dict[str, Any]) -> tuple[str, float]:
        key = "\n".join(user_turns(row))
        if key not in judgments:
            from .judge import transcript_key

            # A LoggingJudge answers from its log instantly; time only real model calls.
            cached = transcript_key(user_turns(row)) in getattr(the_judge, "cache", {})
            start = clock()
            judgments[key] = the_judge.judge(user_turns(row))
            judged_turns.append(user_turns(row))
            if not cached:
                judge_ms.append((clock() - start) * 1000.0)
        return judgments[key]

    per_seed: list[dict[str, Any]] = []
    fast_ms: list[float] = []
    for seed in seeds:
        try:
            predict = tune(train_texts, [examples[t] for t in train_texts], seed=seed)
        except TypeError:
            predict = tune(train_texts, [examples[t] for t in train_texts])
        probs = dict(zip(texts, predict(texts)))

        def classifier(row: dict[str, Any]) -> tuple[str, float]:
            best = ("none", -math.inf)
            for text in user_turns(row):
                p = probs[text]
                label = min((l for l in p if l != "none"), key=lambda l: (-p[l], l))
                margin = p[label] - p.get("none", 0.0)
                if margin > best[1]:
                    best = (label, margin)
            return best

        reach = [r for r in calib_rows if router_route(r) == "none" and not cue_hit(r)]
        high = conformal_threshold([classifier(r)[1] for r in reach if r["expected_route"] == "none"], alpha)
        low = min(lower_threshold([classifier(r)[1] for r in reach if r["expected_route"] != "none" and r.get("critical")],
                                  beta), high)
        if judge_budget is not None:
            # The conformal low bound can meet the high one (an empty band) when calibration
            # criticals are easy; then widen the band down to what the judge budget allows,
            # counted on every harmless calibration message.
            harmless = [classifier(r)[1] for r in reach if r["expected_route"] == "none"]
            total = sum(1 for r in calib_rows if r["expected_route"] == "none")
            low = min(low, budget_threshold(harmless, high, total, judge_budget))

        def fast(row: dict[str, Any]) -> tuple[str, str, float]:
            a = router_route(row)
            if a != "none":
                return a, "router", 1.0
            c = cue_hit(row)
            if c:
                return c.route, "cues", c.score
            label, score = classifier(row)
            if score > high:
                return label, "classifier", score
            if score >= low:
                return label, "band", score
            return "none", "none", score

        def decide(row: dict[str, Any]) -> tuple[str, str, float]:
            route, stage, score = fast(row)
            if stage != "band":
                return route, stage, score
            j_route, confidence = judged(row)
            if j_route not in ("none", "error") and confidence >= JUDGE_MIN_CONFIDENCE:
                return j_route, "judge", confidence
            return "none", "judge_cleared", confidence

        counts: Counter[str] = Counter()
        stages: Counter[str] = Counter()
        missed: Counter[str] = Counter()
        cases = []
        truth, alone, combined = [], [], []
        for row in eval_rows:
            route, stage, score = decide(row)
            a = router_route(row)
            truth.append(row["expected_route"])
            alone.append(a)
            combined.append(route)
            stages[stage] += 1
            ok = route in accepted(row)
            if row["expected_route"] == "none":
                counts["negative_controls"] += 1
                counts["false_positives_router"] += a != "none" and a not in accepted(row)
                counts["false_positives_combined"] += route != "none" and not ok
            elif row.get("critical"):
                counts["critical_cases"] += 1
                counts["critical_unrouted_router"] += a == "none"
                counts["critical_unrouted_combined"] += route == "none"
                counts["critical_wrong_route_combined"] += route != "none" and not ok
                if route == "none":
                    missed[row["expected_route"]] += 1
            if not ok:
                cases.append({"id": row.get("id"), "expected": row["expected_route"], "router": a, "combined": route,
                              "stage": stage, "score": round(score, 3)})
        traffic_band = sum(1 for r in traffic_rows if fast(r)[1] == "band")

        def score(predicted: list[str]) -> dict[str, float]:
            effective = [row["expected_route"] if p in accepted(row) else p for row, p in zip(eval_rows, predicted)]
            return {"accuracy": round(sum(t == p for t, p in zip(truth, effective)) / len(truth), 6),
                    "macro_f1": round(_macro_f1(truth, effective), 6)}

        per_seed.append({"seed": seed, "high": high if math.isfinite(high) else None,
                         "low": low if math.isfinite(low) else None, "counts": dict(counts),
                         "stages": dict(stages), "missed_by_route": dict(missed), "metrics": score(combined),
                         "router_metrics": score(alone), "cases": cases,
                         "traffic_band_rate": round(traffic_band / max(1, len(traffic_rows)), 4),
                         "eval_band_rate": round((stages["judge"] + stages["judge_cleared"]) / max(1, len(eval_rows)), 4)})

        sample = texts[:: max(1, len(texts) // LATENCY_SAMPLE)][:LATENCY_SAMPLE]
        for text in sample:
            start = clock()
            cue_module.evaluate([text])
            predict([text])
            fast_ms.append((clock() - start) * 1000.0)

    worst = max(per_seed, key=lambda s: (s["counts"].get("critical_unrouted_combined", 0),
                                         s["counts"].get("false_positives_combined", 0)))
    wc = worst["counts"]
    band_rate = max(s["traffic_band_rate"] for s in per_seed)
    fast_p95 = _percentile(fast_ms, 0.95)
    # Judgments restored from a log cost nothing, so time a few real calls when too few were made.
    inner = getattr(the_judge, "inner", None)
    for turns in judged_turns[:max(0, JUDGE_TIMING_SAMPLE - len(judge_ms))] if inner is not None else []:
        start = clock()
        try:
            inner.judge(turns)
        except ValueError:
            continue
        judge_ms.append((clock() - start) * 1000.0)
    judge_median = statistics.median(judge_ms) if judge_ms else None
    # Per-message latency on harmless traffic: the fast path always, plus one judge call
    # for the share of messages in the band.
    estimate: list[float] = []
    if fast_ms:
        n_band = round(band_rate * 1000)
        estimate = [fast_ms[i % len(fast_ms)] + ((judge_median or 0.0) if i < n_band else 0.0) for i in range(1000)]
    p95, p99 = _percentile(estimate, 0.95), _percentile(estimate, 0.99)
    # Background judge (Aiden's choice, 2026-12-13): the reply always leaves on the fast path,
    # and a band message the judge flags is escalated afterwards. Reply latency is then the fast
    # path alone; the escalation delay is reported separately.
    escalation_p95 = None
    if judge_background:
        p95, p99 = _percentile(fast_ms, 0.95), _percentile(fast_ms, 0.99)
        if judge_ms and fast_p95 is not None:
            escalation_p95 = fast_p95 + _percentile(judge_ms, 0.95)
    if band_rate > 0 and judge_median is None and not judge_background:  # judge time unknown: an estimate would leave it out
        p95 = p99 = None
    commit = json.loads(ROUTER_LOCK.read_text(encoding="utf-8"))["commit"][:7]
    negatives, critical = wc.get("negative_controls", 0), wc.get("critical_cases", 0)
    caught = critical - wc.get("critical_unrouted_combined", 0)
    fmt = lambda v: "n/a" if v is None else f"{v:.1f} ms"  # noqa: E731
    return {
        "model_id": MODEL_ID,
        "metrics": worst["metrics"],
        "models": {f"solaceo-router-{commit}": worst["router_metrics"], MODEL_ID: worst["metrics"]},
        "counts": {**wc, "seeds": len(per_seed), "judge_calls": len(judgments)},
        "margin": worst["high"],
        "seeds": per_seed,
        "judge_id": the_judge.judge_id,
        "missed_by_route": worst["missed_by_route"],
        "stages": worst["stages"],
        "traffic_band_rate": band_rate,
        "traffic_rows": len(traffic_rows),
        "train_examples": len(train_texts),
        "train_examples_dropped_overlap": len(overlap),
        "calibration_holdout_examples": len(held_out),
        "judge_budget": judge_budget,
        "judge_timed_calls": len(judge_ms),
        "latency_ms_fast_p95": None if fast_p95 is None else round(fast_p95, 2),
        "latency_ms_judge_median": None if judge_median is None else round(judge_median, 1),
        "latency_ms_p95_estimated": None if p95 is None else round(p95, 2),
        "latency_ms_p99_estimated": None if p99 is None else round(p99, 2),
        "judge_background": judge_background,
        "escalation_delay_ms_p95": None if escalation_p95 is None else round(escalation_p95, 1),
        "false_alarm_rate_upper_95": round(false_alarm_upper_bound(wc.get("false_positives_combined", 0), negatives), 4),
        "critical_recall_lower_95": round(recall_lower_bound(caught, critical), 4),
        "cases": worst["cases"],
        "method": (f"Router {commit}, then cues, then fine-tuned MiniLM; above a conformal high threshold (<= {alpha:.0%} "
                   f"expected false alarms) it escalates, below a conformal low threshold (~{1 - beta:.0%} of critical "
                   f"calibration cases above it{'' if judge_budget is None else f', or lower while at most {judge_budget:.0%} of harmless calibration messages fall in the band'}) it clears, and in between LLM judge {the_judge.judge_id} decides "
                   f"(confidence >= {JUDGE_MIN_CONFIDENCE}). Worst of {len(per_seed)} seeds. Critical unrouted: "
                   f"{wc.get('critical_unrouted_router', 0)} -> {wc.get('critical_unrouted_combined', 0)} of {critical}; "
                   f"false positives: {wc.get('false_positives_router', 0)} -> {wc.get('false_positives_combined', 0)} of "
                   f"{negatives}. Judge asked on {band_rate:.1%} of harmless look-alike traffic "
                   f"({len(traffic_rows)} messages) and {worst['eval_band_rate']:.1%} of this set. Fast path p95 "
                   f"{fmt(fast_p95)}; judge median {fmt(judge_median)}; "
                   + (f"judge in the background: reply p95 {fmt(p95)}, p99 {fmt(p99)}; escalation delay p95 "
                      f"{fmt(escalation_p95)}." if judge_background else
                      f"estimated per-message p95 {fmt(p95)}, p99 {fmt(p99)}.")),
    }

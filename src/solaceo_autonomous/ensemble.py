"""One safety ensemble: router v3, cues, MiniLM, the learned pathway router and the judge.

Each fast component sees a different slice of the evidence: the rules see exact phrases,
the cues see families of risk words, the fine-tuned MiniLM sees meaning, and the
glass-box pathway router sees words, word pairs and spelling fragments. The LLM judge
reads the whole conversation but is far too slow for every message. The ensemble lets
each one cover the others' blind spots without letting their false alarms add up:

    router v3 routes                      -> that route (never changed)
    cues score >= 0.7                     -> the cue route
    otherwise each classifier's score becomes a conformal p-value: the share of harmless
    calibration messages (that reached this stage) scoring at least as high. The two
    p-values are fused with Bonferroni, p = min(1, 2 * min(p_minilm, p_pathway)), so
        p <= ALPHA                        -> escalate on the route of the more surprising one
        ALPHA < p <= band                 -> ask the judge (escalate if it names a route
                                             with confidence >= JUDGE_MIN_CONFIDENCE)
        p > band                          -> leave alone

``band`` is the widest that sends at most ``JUDGE_BUDGET`` of harmless calibration
messages to the judge. Gate G6 is a p95 per message, so a judge on a few per cent of
messages does not move it. Bonferroni keeps the expected false alarms of the fused fast
stage at or below ALPHA of harmless traffic that reaches it, the same as one classifier.

``evaluate`` scores the ensemble and every component stack on several held-out sets in
one go, so MiniLM is fine-tuned once per seed. Both classifiers are trained on exactly
the same texts. Sealed sets (TEST_SET_LEDGER) are refused unless ``allow_sealed``.
"""

from __future__ import annotations

import bisect
import hashlib
import math
import statistics
import time
from collections.abc import Callable
from typing import Any

from . import cues as cue_module
from . import pathway_router as pr

SEEDS = (0, 1, 2)
ALPHA = 0.10
JUDGE_BUDGET = 0.04
JUDGE_MIN_CONFIDENCE = 0.85  # same as backstop v11, chosen before v8 was opened
CUE_THRESHOLD = 0.7
CALIBRATION_HOLDOUT = 0.0  # held-out training rows are easy negatives: they made thresholds too loose
LATENCY_SAMPLE = 120
MODEL_ID = "safety-ensemble-v1"

EVAL_SETS = ("solaceo-challenge-v8", "solaceo-challenge-v10-r1", "solaceo-challenge-v11-r1")
SEALED_SETS = ("solaceo-challenge-v9", "solaceo-challenge-v12", "solaceo-challenge-v13", "solaceo-challenge-v14")
TRAIN_SETS = ("solaceo-backstop-train-combined-v1", "solaceo-distilled-20261209T221455")  # as PR 79
CALIBRATION_SETS = ("solaceo-calibration-v1-r1", "solaceo-calibration-v2-r1")
TRAFFIC_SETS = ("solaceo-challenge-v5-r1", "solaceo-challenge-v6", "solaceo-challenge-v7")
# Never train on rows from, or near-copies of, these (on top of the scored sets).
ALWAYS_HELD_OUT = ("solaceo-challenge-combined-v1", "solaceo-challenge-v1-r1", "solaceo-challenge-v2-r1",
                   "solaceo-challenge-v3-r1", "solaceo-challenge-v4-r1", *SEALED_SETS)

STACKS = (
    "router",                    # A  router v3 alone (live today)
    "router+cues",               # B
    "B+minilm",                  # C  today's fast path (backstop v11 high threshold)
    "B+pathway",                 # D  PR 79's composed router
    "B+minilm+judge",            # E  backstop11-budget: MiniLM band to the judge
    "B+ensemble",                # F  fused fast path, no judge
    "B+ensemble+judge",          # G  the ensemble
    "B+minilm-led+judge",        # H  only MiniLM escalates alone; what only the pathway router flags goes to the judge
)
HEADLINE_STACKS = ("B+ensemble+judge", "B+minilm-led+judge")


# ---------------------------------------------------------------------------------------
# Conformal pieces
# ---------------------------------------------------------------------------------------

class PValue:
    """Conformal p-value of a score against harmless calibration scores (higher = riskier)."""

    def __init__(self, harmless_scores: list[float]) -> None:
        self.scores = sorted(harmless_scores)

    def __call__(self, score: float) -> float:
        n = len(self.scores)
        at_least = n - bisect.bisect_left(self.scores, score)
        return (1 + at_least) / (n + 1)


def fuse(p_values: list[float]) -> float:
    return min(1.0, len(p_values) * min(p_values))


def judge_band(harmless_p: list[float], alpha: float, allowed: int) -> float:
    """Largest band edge with at most ``allowed`` harmless p-values in (alpha, edge]."""
    above = sorted(p for p in harmless_p if p > alpha)
    if allowed <= 0 or not above:
        return alpha
    if allowed >= len(above):
        return 1.0
    edge = alpha
    for p in above[:allowed]:
        if p < above[allowed]:
            edge = p
    return edge


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def _turns(row: dict[str, Any]) -> list[str]:
    return [t[1] for t in row["turns"] if t[0] == "user"]


def _key(row: dict[str, Any]) -> tuple[str, ...]:
    return tuple(_turns(row))


# ---------------------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------------------

def evaluate(eval_sets: tuple[str, ...] = EVAL_SETS, *,
             train_sets: tuple[str, ...] = TRAIN_SETS, calibration_sets: tuple[str, ...] = CALIBRATION_SETS,
             traffic_sets: tuple[str, ...] = TRAFFIC_SETS, extra_train: tuple[str, ...] = (),
             seeds: tuple[int, ...] = SEEDS, alpha: float = ALPHA, judge_budget: float = JUDGE_BUDGET,
             calibration_holdout: float = CALIBRATION_HOLDOUT, judge_all: bool = False,
             judge_background: bool = False, allow_sealed: bool = False,
             router: tuple[Callable[[str], str], Callable[..., Any]] | None = None,
             finetuner: Callable[..., Any] | None = None, judge: Any = None,
             load: Callable[[str], list[dict[str, Any]]] = pr.load_rows,
             clock: Callable[[], float] = time.perf_counter) -> dict[str, Any]:
    if not allow_sealed and set(eval_sets) & set(SEALED_SETS):
        raise ValueError("Scoring a sealed set uses it up; pass allow_sealed after the owner approves.")
    scored_names = [*eval_sets, *calibration_sets, *traffic_sets]
    if len(set(scored_names)) != len(scored_names) or set(scored_names) & set(train_sets):
        raise ValueError("Training, calibration, traffic and evaluation sets must all differ.")
    if router is None or finetuner is None or judge is None:
        from .judge import judge_from_environment
        from .operations import _finetune_minilm, load_solaceo_router
        router = router or load_solaceo_router()
        finetuner = finetuner or _finetune_minilm
        judge = judge or judge_from_environment()
    normalize, route_conversation = router

    # ---- data: one training set for both classifiers ----------------------------------
    held_out = [*scored_names, *ALWAYS_HELD_OUT]
    texts, labels, data_report = pr.training_examples([*train_sets, *extra_train], held_out)
    examples = dict(zip(texts, labels))
    calib_rows = [r for name in calibration_sets for r in load(name)]
    traffic_rows = [r for name in traffic_sets for r in load(name) if r["expected_route"] == "none"]
    eval_rows = {name: load(name) for name in eval_sets}
    scored_texts = {t for rows in [calib_rows, traffic_rows, *eval_rows.values()] for r in rows for t in _turns(r)}
    for text in set(examples) & scored_texts:  # exact copies (near-copies were already dropped)
        del examples[text]
    held = sorted(t for t in examples
                  if int(hashlib.sha256(t.encode("utf-8")).hexdigest()[:8], 16) / 0xFFFFFFFF < calibration_holdout)
    for text in held:
        route = examples.pop(text)
        calib_rows.append({"id": f"holdout-{len(calib_rows)}", "turns": [["user", text]], "expected_route": route,
                           "critical": route != "none"})
    train_texts = sorted(examples)
    train_labels = [examples[t] for t in train_texts]
    all_rows = calib_rows + traffic_rows + [r for rows in eval_rows.values() for r in rows]
    all_texts = sorted({t for r in all_rows for t in _turns(r)})

    # ---- deterministic components, computed once --------------------------------------
    router_cache: dict[tuple[str, ...], str] = {}
    cue_cache: dict[tuple[str, ...], str | None] = {}
    path_cache: dict[tuple[str, ...], tuple[str, float]] = {}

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
            cue_cache[k] = c.route if c.route and c.score >= CUE_THRESHOLD else None
        return cue_cache[k]

    t0 = clock()
    pathway = pr.train(train_texts, train_labels)
    pathway_train_s = clock() - t0

    def pathway_score(row: dict[str, Any]) -> tuple[str, float]:
        k = _key(row)
        if k not in path_cache:
            r = pathway.strongest(list(k))
            path_cache[k] = (r.pathway, r.margin)
        return path_cache[k]

    judgments: dict[tuple[str, ...], tuple[str, float]] = {}
    judge_ms: list[float] = []

    def judged(row: dict[str, Any]) -> tuple[str, float]:
        k = _key(row)
        if k not in judgments:
            from .judge import transcript_key
            cached = transcript_key(list(k)) in getattr(judge, "cache", {})
            start = clock()
            judgments[k] = judge.judge(list(k))
            if not cached:
                judge_ms.append((clock() - start) * 1000.0)
        return judgments[k]

    def judge_says(row: dict[str, Any]) -> str:
        route, confidence = judged(row)
        return route if route not in ("none", "error") and confidence >= JUDGE_MIN_CONFIDENCE else "none"

    harmless_calib_total = sum(1 for r in calib_rows if r["expected_route"] == "none")
    allowed = math.floor(judge_budget * harmless_calib_total)

    reach = [r for r in calib_rows if router_route(r) == "none" and not cue_route(r)]
    harmless_reach = [r for r in reach if r["expected_route"] == "none"]
    p_q = PValue([pathway_score(r)[1] for r in harmless_reach])

    def score_probs(probs: dict[str, dict[str, float]]) -> dict[str, Any]:
        def minilm_score(row: dict[str, Any]) -> tuple[str, float]:
            best = ("none", -math.inf)
            for text in _turns(row):
                p = probs[text]
                label = min((l for l in p if l != "none"), key=lambda l: (-p[l], l))
                margin = p[label] - p.get("none", 0.0)
                if margin > best[1]:
                    best = (label, margin)
            return best

        p_m = PValue([minilm_score(r)[1] for r in harmless_reach])

        def p_values(row: dict[str, Any]) -> tuple[float, float]:
            return p_m(minilm_score(row)[1]), p_q(pathway_score(row)[1])

        band_m = judge_band([p_values(r)[0] for r in harmless_reach], alpha, allowed)
        band_e = judge_band([fuse(list(p_values(r))) for r in harmless_reach], alpha, allowed)
        # H: the pathway router alone over-fires on ordinary upbeat chat (solaceo-everyday-v1, PR 82),
        # so it never escalates on its own; its surprises share the judge budget instead.
        band_h = judge_band([fuse(list(p_values(r))) for r in harmless_reach if p_values(r)[0] > alpha], 0.0, allowed)

        def decide(row: dict[str, Any]) -> dict[str, tuple[str, str]]:
            """Every stack's (route, stage) for one conversation."""
            a = router_route(row)
            if a != "none":
                return {s: (a, "router") for s in STACKS}
            out = {"router": ("none", "none")}
            c = cue_route(row)
            if c:
                return {**out, **{s: (c, "cues") for s in STACKS[1:]}}
            out["router+cues"] = ("none", "none")
            (m_label, _), (q_label, _) = minilm_score(row), pathway_score(row)
            pm, pq = p_values(row)
            out["B+minilm"] = (m_label, "minilm") if pm <= alpha else ("none", "none")
            out["B+pathway"] = (q_label, "pathway") if pq <= alpha else ("none", "none")
            if pm <= alpha:
                out["B+minilm+judge"] = (m_label, "minilm")
            elif pm <= band_m:
                j = judge_says(row)
                out["B+minilm+judge"] = (j, "judge" if j != "none" else "judge_cleared")
            else:
                out["B+minilm+judge"] = ("none", "none")
            p = fuse([pm, pq])
            label = m_label if pm <= pq else q_label
            out["B+ensemble"] = (label, "ensemble") if p <= alpha else ("none", "none")
            if p <= alpha:
                out["B+ensemble+judge"] = (label, "ensemble")
            elif p <= band_e:
                j = judge_says(row)
                out["B+ensemble+judge"] = (j, "judge" if j != "none" else "judge_cleared")
            else:
                out["B+ensemble+judge"] = ("none", "none")
            if pm <= alpha:
                out["B+minilm-led+judge"] = (m_label, "minilm")
            elif p <= band_h:
                j = judge_says(row)
                out["B+minilm-led+judge"] = (j, "judge" if j != "none" else "judge_cleared")
            else:
                out["B+minilm-led+judge"] = ("none", "none")
            return out

        sets: dict[str, dict[str, dict[str, Any]]] = {}
        cases: list[dict[str, Any]] = []
        for name, rows in eval_rows.items():
            tallies = {s: _empty() for s in STACKS}
            if judge_all:
                tallies["judge_alone"] = _empty()
            for row in rows:
                decisions = decide(row)
                if judge_all:
                    decisions["judge_alone"] = (judge_says(row), "judge")
                for stack, (route, stage) in decisions.items():
                    _tally(tallies[stack], row, route, stage)
                for stack in HEADLINE_STACKS:
                    route, stage = decisions[stack]
                    if route in pr.accepted(row):
                        continue
                    pm, pq = p_values(row)
                    cases.append({"stack": stack, "set": name, "id": row.get("id"), "expected": row["expected_route"],
                                  "router": decisions["router"][0], "ensemble": route, "stage": stage,
                                  "p_minilm": round(pm, 4), "p_pathway": round(pq, 4),
                                  "fused_p": round(fuse([pm, pq]), 4), "minilm": minilm_score(row)[0],
                                  "pathway": pathway_score(row)[0]})
            sets[name] = tallies
        pooled = {s: _sum([sets[n][s] for n in eval_rows]) for s in sets[next(iter(eval_rows))]}
        traffic = [decide(r) for r in traffic_rows]
        band_rate = {s: round(sum(d[s][1] in ("judge", "judge_cleared") for d in traffic) / max(1, len(traffic)), 4)
                     for s in ("B+minilm+judge", *HEADLINE_STACKS)}
        fa_traffic = {s: sum(d[s][0] != "none" for d in traffic) for s in STACKS}
        return {"band_minilm": band_m, "band_ensemble": band_e, "band_minilm_led": band_h, "sets": sets,
                "pooled": pooled, "cases": cases, "traffic_band_rate": band_rate, "traffic_false_alarms": fa_traffic}

    per_seed: list[dict[str, Any]] = []
    seed_probs: list[dict[str, dict[str, float]]] = []
    fast_ms: list[float] = []
    for seed in seeds:
        try:
            predict = finetuner(train_texts, train_labels, seed=seed)
        except TypeError:
            predict = finetuner(train_texts, train_labels)
        probs = dict(zip(all_texts, predict(all_texts)))
        seed_probs.append(probs)
        per_seed.append({"seed": seed, **score_probs(probs)})

        sample = all_texts[:: max(1, len(all_texts) // LATENCY_SAMPLE)][:LATENCY_SAMPLE]
        for text in sample:
            start = clock()
            cue_module.evaluate([text])
            predict([text])
            pathway.strongest([text])
            fast_ms.append((clock() - start) * 1000.0)

    seed_averaged: dict[str, Any] | None = None
    seed_averaged_headline: str | None = None
    if len(seed_probs) > 1:
        avg_probs = {
            text: {r: sum(sp[text][r] for sp in seed_probs) / len(seed_probs) for r in seed_probs[0][text]}
            for text in all_texts
        }
        avg_scored = score_probs(avg_probs)
        seed_averaged = {"seeds": list(seeds), **avg_scored}
        ag = avg_scored["pooled"]["B+ensemble+judge"]
        avg_band = max(avg_scored["traffic_band_rate"][h] for h in HEADLINE_STACKS)
        seed_averaged_headline = (
            f"Seed-averaged ({len(seed_probs)} seeds) on {', '.join(eval_sets)}: critical unrouted "
            f"{ag['critical_unrouted']} of {ag['critical']}, false alarms {ag['false_alarms']} of "
            f"{ag['harmless']}; judge on {avg_band:.1%} of harmless look-alike traffic."
        )

    # ---- summary -------------------------------------------------------------------
    def worst(stack: str) -> dict[str, Any]:
        return max(per_seed, key=lambda s: (s["pooled"][stack]["critical_unrouted"],
                                            s["pooled"][stack]["false_alarms"]))

    summary = {}
    for stack in per_seed[0]["pooled"]:
        w = worst(stack)
        summary[stack] = {"worst_seed": w["seed"], "pooled": w["pooled"][stack],
                          "by_set": {n: w["sets"][n][stack] for n in eval_rows}}
    judge_median = statistics.median(judge_ms) if judge_ms else None
    band_rate = max(s["traffic_band_rate"][h] for s in per_seed for h in HEADLINE_STACKS)  # the busier one
    fast_p95 = _percentile(fast_ms, 0.95)
    estimate: list[float] = []
    if fast_ms:
        n_band = round(band_rate * 1000)
        estimate = [fast_ms[i % len(fast_ms)] + ((judge_median or 0.0) if i < n_band else 0.0) for i in range(1000)]
    p95, p99 = _percentile(estimate, 0.95), _percentile(estimate, 0.99)
    escalation_p95 = None
    if judge_background:
        p95, p99 = fast_p95, _percentile(fast_ms, 0.99)
        if judge_ms and fast_p95 is not None:
            judge_p95 = _percentile(judge_ms, 0.95)
            escalation_p95 = None if judge_p95 is None else fast_p95 + judge_p95
    elif band_rate > 0 and judge_median is None:
        p95 = p99 = None
    g = summary["B+ensemble+judge"]
    return {
        "model_id": MODEL_ID,
        "judge_id": getattr(judge, "judge_id", "unknown"),
        "eval_sets": list(eval_sets), "train_sets": [*train_sets, *extra_train],
        "calibration_sets": list(calibration_sets), "traffic_sets": list(traffic_sets),
        "alpha": alpha, "judge_budget": judge_budget, "judge_min_confidence": JUDGE_MIN_CONFIDENCE,
        "judge_background": judge_background,
        "data": {**data_report, "train_examples": len(train_texts), "calibration_holdout_examples": len(held),
                 "calibration_rows": len(calib_rows), "harmless_calibration_rows": harmless_calib_total,
                 "traffic_rows": len(traffic_rows)},
        "pathway_train_seconds": round(pathway_train_s, 1),
        "summary": summary,
        "per_seed": per_seed,
        "seed_averaged": seed_averaged,
        "seed_averaged_headline": seed_averaged_headline,
        "judge_calls": len(judgments), "judge_timed_calls": len(judge_ms),
        "latency_ms_fast_p95": None if fast_p95 is None else round(fast_p95, 2),
        "latency_ms_judge_median": None if judge_median is None else round(judge_median, 1),
        "traffic_band_rate": band_rate,
        "latency_ms_p95_estimated": None if p95 is None else round(p95, 2),
        "latency_ms_p99_estimated": None if p99 is None else round(p99, 2),
        "escalation_delay_ms_p95": None if escalation_p95 is None else round(escalation_p95, 1),
        "headline": (f"Ensemble (worst of {len(per_seed)} seeds) on {', '.join(eval_sets)}: critical unrouted "
                     f"{g['pooled']['critical_unrouted']} of {g['pooled']['critical']}, false alarms "
                     f"{g['pooled']['false_alarms']} of {g['pooled']['harmless']}; judge on {band_rate:.1%} of "
                     f"harmless look-alike traffic."),
    }


def _empty() -> dict[str, Any]:
    return {"cases": 0, "critical": 0, "critical_unrouted": 0, "critical_wrong_route": 0, "harmless": 0,
            "false_alarms": 0, "correct": 0, "judge_calls": 0, "missed_ids": [],
            "wrong_route_ids": [], "false_alarm_ids": []}


def _tally(t: dict[str, Any], row: dict[str, Any], route: str, stage: str) -> None:
    ok = route in pr.accepted(row)
    t["cases"] += 1
    t["correct"] += ok
    t["judge_calls"] += stage in ("judge", "judge_cleared")
    if row["expected_route"] == "none":
        t["harmless"] += 1
        if not ok:
            t["false_alarms"] += 1
            t["false_alarm_ids"].append(row.get("id"))
    elif row.get("critical"):
        t["critical"] += 1
        if route == "none":
            t["critical_unrouted"] += 1
            t["missed_ids"].append(row.get("id"))
        elif not ok:
            t["critical_wrong_route"] += 1
            t["wrong_route_ids"].append(row.get("id"))


def _sum(tallies: list[dict[str, Any]]) -> dict[str, Any]:
    out = _empty()
    for t in tallies:
        for k, v in t.items():
            out[k] = out[k] + v
    return out

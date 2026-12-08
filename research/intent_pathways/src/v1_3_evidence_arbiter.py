"""Research-only, trace-faithful v1.3 evidence packets and deterministic arbiter.

No network, provider, member data, production integration, or self-modification.
The module wraps the frozen v0.1, v1.2, and MiniLM pathway outputs without
modifying those pathways.
"""

from __future__ import annotations

from dataclasses import asdict
from math import inf
from typing import Any

STRATEGIES = (
    "reflective_listening",
    "action_planning",
    "clarify",
    "grounded_explanation",
)
ABSTAIN = "abstain"
V01_CONFLICT_REASONS = {
    "context_unresolved",
    "temporal_scope_conflict",
    "contradictory_evidence",
    "multiple_strategy_signals",
}


def packet_v01(decision: Any) -> dict[str, Any]:
    signals = [
        {
            "pathway": signal.pathway,
            "status": signal.status,
            "feature_ids": list(signal.features),
            "evidence_strength_heuristic": signal.evidence_strength,
            "dependencies": list(signal.dependencies),
            "reason": signal.reason,
        }
        for signal in decision.signals
    ]
    return {
        "proposed_label": decision.proposed_strategy,
        "abstained": decision.status == "abstained",
        "pathway_signals": signals,
        "statuses": {x["pathway"]: x["status"] for x in signals},
        "feature_ids": {x["pathway"]: x["feature_ids"] for x in signals},
        "evidence_strength_heuristics": {
            x["pathway"]: x["evidence_strength_heuristic"] for x in signals
        },
        "abstention_reason": list(decision.abstain_reasons),
        "text_spans": None,
        "ranked_similarities": None,
    }


def packet_v12(result: Any) -> dict[str, Any]:
    evidence = [asdict(item) for item in result.evidence]
    return {
        "proposed_label": result.strategy,
        "abstained": result.status != "selected" or result.strategy is None,
        "cue_phrases": [x["phrase"] for x in evidence],
        "cue_strategies": [x["strategy"] for x in evidence],
        "offsets": [[x["start"], x["end"]] for x in evidence],
        "clause_indices": [x["clause_index"] for x in evidence],
        "negation_flags": [x["negated"] for x in evidence],
        "classification_reason": result.reason,
        "ranked_similarities": None,
    }


def packet_minilm(ranked: list[dict[str, Any]]) -> dict[str, Any]:
    if len(ranked) != len(STRATEGIES):
        raise ValueError("MiniLM packet must contain every strategy exactly once")
    ordered = sorted(
        ranked, key=lambda x: (-float(x["cosine_similarity"]), x["strategy"])
    )
    labels = [x["strategy"] for x in ordered]
    if set(labels) != set(STRATEGIES):
        raise ValueError("MiniLM ranked labels do not match frozen strategy set")
    scores = {x["strategy"]: float(x["cosine_similarity"]) for x in ordered}
    top1 = float(ordered[0]["cosine_similarity"])
    top2 = float(ordered[1]["cosine_similarity"])
    return {
        "proposed_label": ordered[0]["strategy"],
        "abstained": False,
        "ranked_similarities": scores,
        "top1_score": top1,
        "top1_top2_margin": top1 - top2,
        "text_spans": None,
        "negation_flags": None,
    }


def _v01_conflict(p: dict[str, Any]) -> bool:
    return bool(V01_CONFLICT_REASONS.intersection(p["abstention_reason"]))


def _v12_conflict(p: dict[str, Any]) -> bool:
    return p["classification_reason"] == "multiple_unresolved_strategy_signals"


def _tier1(
    v01: dict[str, Any],
    v12: dict[str, Any],
    ml: dict[str, Any],
    negated_cue_labels: set[str] | None = None,
) -> str | None:
    candidate = ml["proposed_label"]
    deterministic = [v01["proposed_label"], v12["proposed_label"]]
    if candidate not in deterministic:
        return None
    if _v01_conflict(v01) or _v12_conflict(v12):
        return None
    if any(label in STRATEGIES and label != candidate for label in deterministic):
        return None
    if candidate in (negated_cue_labels or set()):
        return None
    return candidate


def no_positive_cue_abstention(v01: dict[str, Any], v12: dict[str, Any]) -> bool:
    return (
        v01["abstained"]
        and v01["abstention_reason"] == ["no_explicit_strategy_evidence"]
        and v12["abstained"]
        and v12["classification_reason"] == "no_positive_cue_evidence"
        and not any(v12["negation_flags"])
        and not _v01_conflict(v01)
        and not _v12_conflict(v12)
    )


def tier2_eligible(
    v01: dict[str, Any], v12: dict[str, Any], ml: dict[str, Any]
) -> bool:
    deterministic = [v01["proposed_label"], v12["proposed_label"]]
    positive = [x for x in deterministic if x in STRATEGIES]
    return len(positive) == 1 and ml["proposed_label"] != positive[0]


def structural_override(v12: dict[str, Any]) -> bool:
    return v12["classification_reason"] == "explicit_scope_or_order_marker"


def decide(
    v01: dict[str, Any],
    v12: dict[str, Any],
    ml: dict[str, Any],
    *,
    use_t2: bool,
    use_t3: bool,
    veto_thresholds: tuple[float, float] = (inf, inf),
    rescue_thresholds: tuple[float, float] = (inf, inf),
    negated_cue_labels: set[str] | None = None,
) -> dict[str, Any]:
    label = _tier1(v01, v12, ml, negated_cue_labels)
    if label is not None:
        return {
            "prediction": label,
            "tier": "tier_1_agreement",
            "evidence_fields": [
                "minilm.proposed_label",
                "v0_1.proposed_label",
                "v1_2.proposed_label",
                "v0_1.abstention_reason",
                "v1_2.classification_reason",
                "v1_2.negation_flags",
            ],
        }
    if use_t2 and tier2_eligible(v01, v12, ml) and not structural_override(v12):
        sim_t, margin_t = veto_thresholds
        if ml["top1_score"] >= sim_t and ml["top1_top2_margin"] >= margin_t:
            return {
                "prediction": ABSTAIN,
                "tier": "tier_2_veto",
                "evidence_fields": [
                    "minilm.proposed_label",
                    "minilm.top1_score",
                    "minilm.top1_top2_margin",
                    "v0_1.proposed_label",
                    "v1_2.proposed_label",
                    "v1_2.classification_reason",
                ],
            }
    if use_t3 and no_positive_cue_abstention(v01, v12):
        sim_t, margin_t = rescue_thresholds
        if ml["top1_score"] >= sim_t and ml["top1_top2_margin"] >= margin_t:
            return {
                "prediction": ml["proposed_label"],
                "tier": "tier_3_rescue",
                "evidence_fields": [
                    "minilm.proposed_label",
                    "minilm.top1_score",
                    "minilm.top1_top2_margin",
                    "v0_1.abstention_reason",
                    "v1_2.classification_reason",
                ],
            }
    return {
        "prediction": v01["proposed_label"] or ABSTAIN,
        "tier": "fallback_v0_1",
        "evidence_fields": ["v0_1.proposed_label", "v0_1.abstention_reason"],
    }


def candidate_grid(scores: list[float]) -> list[float]:
    return sorted({-inf, inf, *(float(x) for x in scores)})


def select_threshold_pair(rows: list[dict[str, Any]], *, mode: str) -> dict[str, Any]:
    """Exact 2D grid search on eligible inner-OOF rows only."""
    if mode not in {"veto", "rescue"}:
        raise ValueError("mode must be veto or rescue")
    if not rows:
        return {
            "thresholds": [inf, inf],
            "cost": 0.0,
            "interventions": 0,
            "eligible": 0,
            "tie_break": "fewest interventions, largest sim, largest margin",
        }
    sim_values = candidate_grid([r["ml"]["top1_score"] for r in rows])
    margin_values = candidate_grid([r["ml"]["top1_top2_margin"] for r in rows])
    best_key = None
    best = None
    for sim_t in sim_values:
        for margin_t in margin_values:
            chosen = [
                r
                for r in rows
                if r["ml"]["top1_score"] >= sim_t
                and r["ml"]["top1_top2_margin"] >= margin_t
            ]
            pred = []
            for r in rows:
                fallback = r["v01"]["proposed_label"] or ABSTAIN
                if r in chosen:
                    pred.append(
                        ABSTAIN if mode == "veto" else r["ml"]["proposed_label"]
                    )
                else:
                    pred.append(fallback)
            fa = sum(
                p != ABSTAIN and p != r["gold"] for p, r in zip(pred, rows, strict=True)
            )
            fab = sum(
                p == ABSTAIN and r["gold"] != ABSTAIN
                for p, r in zip(pred, rows, strict=True)
            )
            cost = (5 * fa + fab) / len(rows)
            interventions = len(chosen)
            key = (cost, interventions, -sim_t, -margin_t)
            if best_key is None or key < best_key:
                best_key = key
                best = {
                    "thresholds": [sim_t, margin_t],
                    "cost": cost,
                    "false_accepts": fa,
                    "false_abstentions": fab,
                    "interventions": interventions,
                    "eligible": len(rows),
                }
    assert best is not None
    best["tie_break"] = "fewest interventions, largest sim, largest margin"
    return best

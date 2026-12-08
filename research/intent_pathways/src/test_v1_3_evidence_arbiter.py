import sys
import importlib.util
from math import inf
from pathlib import Path

p = Path(__file__).with_name("v1_3_evidence_arbiter.py")
spec = importlib.util.spec_from_file_location("arb_test", p)
arb = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = arb
spec.loader.exec_module(arb)


def packets(
    a="action_planning",
    b=None,
    m="action_planning",
    reason0=None,
    reason1="one_positive_strategy",
    scores=None,
    neg=(),
):
    sig = []
    return (
        {
            "proposed_label": a,
            "abstained": a is None,
            "pathway_signals": sig,
            "statuses": {},
            "feature_ids": {},
            "evidence_strength_heuristics": {},
            "abstention_reason": reason0
            or ([] if a else ["no_explicit_strategy_evidence"]),
            "text_spans": None,
            "ranked_similarities": None,
        },
        {
            "proposed_label": b,
            "abstained": b is None,
            "cue_phrases": [],
            "offsets": [],
            "clause_indices": [],
            "negation_flags": [],
            "classification_reason": reason1,
            "ranked_similarities": None,
        },
        {
            "proposed_label": m,
            "abstained": False,
            "ranked_similarities": scores
            or {
                m: 0.8,
                "clarify": 0.2,
                "grounded_explanation": 0.1,
                "reflective_listening": 0.0,
            },
            "top1_score": 0.8,
            "top1_top2_margin": 0.6,
            "text_spans": None,
            "negation_flags": None,
        },
    )


def test_tier1_agreement_and_fallback():
    a, b, m = packets()
    assert arb.decide(a, b, m, use_t2=False, use_t3=False)["tier"] == "tier_1_agreement"
    a, b, m = packets(a="action_planning", b="clarify", m="action_planning")
    assert arb.decide(a, b, m, use_t2=False, use_t3=False)["tier"] == "fallback_v0_1"


def test_tier2_veto_requires_both_thresholds_and_no_override():
    a, b, m = packets(
        a="action_planning",
        b=None,
        m="clarify",
        reason1="no_positive_cue_evidence",
        scores={
            "clarify": 0.8,
            "action_planning": 0.1,
            "grounded_explanation": 0.05,
            "reflective_listening": 0.0,
        },
    )
    m["top1_score"] = 0.8
    m["top1_top2_margin"] = 0.6
    out = arb.decide(a, b, m, use_t2=True, use_t3=False, veto_thresholds=(0.7, 0.5))
    assert out["tier"] == "tier_2_veto" and out["prediction"] == "abstain"
    b["classification_reason"] = "explicit_scope_or_order_marker"
    assert (
        arb.decide(a, b, m, use_t2=True, use_t3=False, veto_thresholds=(0.7, 0.5))[
            "tier"
        ]
        == "fallback_v0_1"
    )


def test_tier3_guarded_rescue_and_exact_predicate():
    a, b, m = packets(a=None, b=None, m="clarify", reason1="no_positive_cue_evidence")
    out = arb.decide(a, b, m, use_t2=False, use_t3=True, rescue_thresholds=(0.7, 0.5))
    assert out["tier"] == "tier_3_rescue" and out["prediction"] == "clarify"
    b["negation_flags"] = [True]
    assert not arb.no_positive_cue_abstention(a, b)


def test_candidate_grid_and_conservative_tie():
    assert arb.candidate_grid([0.2, 0.2, 0.5]) == [-inf, 0.2, 0.5, inf]
    a, b, m = packets(a=None, b=None, m="clarify", reason1="no_positive_cue_evidence")
    row = {"v01": a, "v12": b, "ml": m, "gold": "abstain"}
    selected = arb.select_threshold_pair([row], mode="rescue")
    assert selected["thresholds"] == [inf, inf] and selected["interventions"] == 0


def test_packet_contract_preserves_missing_fields_as_null():
    ranked = [
        {"strategy": "action_planning", "cosine_similarity": 0.8},
        {"strategy": "clarify", "cosine_similarity": 0.5},
        {"strategy": "grounded_explanation", "cosine_similarity": 0.2},
        {"strategy": "reflective_listening", "cosine_similarity": 0.1},
    ]
    packet = arb.packet_minilm(ranked)
    assert packet["abstained"] is False
    assert list(packet["ranked_similarities"]) == [
        "action_planning",
        "clarify",
        "grounded_explanation",
        "reflective_listening",
    ]
    assert packet["text_spans"] is None
    assert packet["negation_flags"] is None

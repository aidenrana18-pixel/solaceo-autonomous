import sys
import importlib.util
from pathlib import Path

root = Path(__file__).parent
arb_spec = importlib.util.spec_from_file_location("arb_v14_test", root / "v1_3_evidence_arbiter.py")
arb = importlib.util.module_from_spec(arb_spec)
sys.modules[arb_spec.name] = arb
arb_spec.loader.exec_module(arb)
spec = importlib.util.spec_from_file_location("v14_test", root / "v1_4_evidence_representation.py")
v14 = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = v14
spec.loader.exec_module(v14)


def packets():
    v01 = {
        "proposed_label": "action_planning",
        "abstained": False,
        "feature_ids": {"reasoning": ["candidate:action_planning"]},
        "abstention_reason": [],
    }
    v12 = {
        "proposed_label": "clarify",
        "abstained": False,
        "cue_phrases": ["ask me", "plan"],
        "cue_strategies": ["clarify", "action_planning"],
        "offsets": [[4, 10], [20, 24]],
        "clause_indices": [0, 1],
        "negation_flags": [False, True],
        "classification_reason": "multiple_unresolved_strategy_signals",
    }
    ml = {
        "proposed_label": "grounded_explanation",
        "ranked_similarities": {
            "grounded_explanation": 0.4,
            "clarify": 0.3,
            "action_planning": 0.2,
            "reflective_listening": 0.1,
        },
    }
    return v01, v12, ml


def test_bundle_preserves_provenance_and_explicit_negation():
    v01, v12, ml = packets()
    bundle = v14.build_evidence_bundle("Please ask me, not plan.", v01, v12, ml)
    assert bundle.schema_version == "1.4.0-prototype"
    cues = [x for x in bundle.atoms if x.kind == "lexical_cue"]
    assert [x.strategy for x in cues] == ["clarify", "action_planning"]
    assert [x.stance for x in cues] == ["positive", "negated"]
    assert cues[0].coordinate_space == "v1.2_normalized_text"
    assert cues[1].provenance == "v1.2.evidence[1]"
    assert any(x["type"] == "pathway_proposal_disagreement" for x in bundle.conflicts)


def test_missing_cue_strategy_is_not_guessed():
    v01, v12, ml = packets()
    del v12["cue_strategies"]
    bundle = v14.build_evidence_bundle("some text", v01, v12, ml)
    assert "v1.2_evidence_arrays_length_mismatch" in bundle.unresolved
    assert not any(x.kind == "lexical_cue" for x in bundle.atoms)


def test_unknown_similarity_labels_are_flagged():
    v01, v12, ml = packets()
    ml["ranked_similarities"] = {"unknown": 0.9}
    bundle = v14.build_evidence_bundle("x", v01, v12, ml)
    assert "minilm_ranked_labels_incomplete_or_unexpected" in bundle.unresolved
    unknown = [x for x in bundle.atoms if x.kind == "similarity_rank"]
    assert unknown[0].strategy is None


def test_text_hash_is_stable_and_raw_input_is_not_stored():
    v01, v12, ml = packets()
    bundle = v14.build_evidence_bundle("private raw text", v01, v12, ml)
    assert len(bundle.input_text_sha256) == 64
    assert "private raw text" not in str(bundle.to_dict())


def test_normalization_offset_map_handles_curly_apostrophe_and_whitespace():
    source = "  DON’T   do not   stop  "
    mapped = v14.normalize_with_offset_map(source)
    assert mapped.normalized_text == "don't don't stop"
    start = mapped.normalized_text.index("don't")
    original = v14.map_v12_cue_span_to_original(mapped, start, start + 5)
    assert source[original[0]:original[1]] == "DON’T"
    second = mapped.normalized_text.index("don't", start + 1)
    original_second = mapped.original_span(second, second + 5)
    assert source[original_second[0]:original_second[1]] == "do not"


def test_normalization_offset_map_handles_casefold_expansion_and_unicode():
    source = "Straße  café"
    mapped = v14.normalize_with_offset_map(source)
    assert mapped.normalized_text == "strasse café"
    start = mapped.normalized_text.index("ss")
    original = mapped.original_span(start, start + 2)
    assert source[original[0]:original[1]] == "ß"


def test_clause_status_tags_negation_and_active_contrast():
    frames = v14.segment_clause_evidence("I don't want a plan, but I need an explanation.")
    assert [x.discourse_status for x in frames] == ["negated", "active_current"]
    assert frames[1].text.startswith("I need an explanation")


def test_clause_status_tags_quotes_deferred_and_hypothetical():
    frames = v14.segment_clause_evidence('My manager said "make a plan". Tomorrow I will review it. If hypothetically I needed help, I would ask.')
    assert frames[0].discourse_status == "quoted_attributed"
    assert frames[1].discourse_status == "deferred_future"
    assert frames[2].discourse_status == "hypothetical"


def test_clause_tagger_preserves_ambiguous_quote_boundary():
    frames = v14.segment_clause_evidence('I want help with "a plan')
    assert frames[0].discourse_status == "unresolved"



def test_active_clause_projection_excludes_suppressed_and_tracks_spans():
    frames = v14.segment_clause_evidence("Don't make a plan, but explain the options. Tomorrow I will decide.")
    projection = v14.active_clause_text(frames)
    assert projection.text == "explain the options"
    assert projection.source_spans == ((23, 42),)
    assert projection.excluded_clause_indices == (0, 2)
    assert projection.unresolved_clause_indices == ()


def test_superseded_clause_is_not_active():
    frames = v14.segment_clause_evidence("I was going to request a plan. Actually, explain the choices.")
    assert frames[0].discourse_status == "superseded_past"
    assert frames[1].discourse_status == "active_current"


def test_single_quote_apostrophe_is_not_mistaken_for_quote_boundary():
    frames = v14.segment_clause_evidence("I don't want a plan.")
    assert frames[0].discourse_status == "negated"

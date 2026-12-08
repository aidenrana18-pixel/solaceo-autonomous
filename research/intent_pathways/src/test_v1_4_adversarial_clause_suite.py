import sys
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "v14_adversarial", Path(__file__).parent / "v1_4_evidence_representation.py"
)
v14 = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = v14
spec.loader.exec_module(v14)


# Domain-neutral discourse patterns. These are authored adversarial probes,
# not examples copied from the previously inspected development failure log.
CASES = [
    ("simple_negation", "I do not need a summary.", ["negated"]),
    ("negation_then_contrast", "I do not need a summary, but I need an explanation.", ["negated", "active_current"]),
    ("imperative_retraction", "Skip the first option. Compare the remaining two.", ["negated", "active_current"]),
    ("attributed_double_quote", 'My colleague said, "send the message now".', ["quoted_attributed"]),
    ("attributed_curly_single_quote", "My colleague said, ‘send the message now’.", ["quoted_attributed"]),
    ("mention_phrase", "The phrase ‘make a decision’ appears in the document.", ["quoted_attributed"]),
    ("deferred_future", "Tomorrow I will decide.", ["deferred_future"]),
    ("future_dependency", "After the meeting, I might ask a question.", ["deferred_future"]),
    ("superseded_intent", "I was going to request a summary.", ["superseded_past"]),
    ("planned_then_revised", "I planned to request a summary. Actually, explain the choices.", ["superseded_past", "active_current"]),
    ("hypothetical_if", "If this were hypothetical, what would happen?", ["hypothetical"]),
    ("explicit_hypothetical", "Hypothetically, consider another outcome.", ["hypothetical"]),
    ("ambiguous_unclosed_quote", 'I need help with "this phrase', ["unresolved"]),
    ("negation_scope_ambiguous", "I do not think the first option is wrong.", ["negated"]),
    ("negation_and_future_overlap", "Do not decide until tomorrow.", ["unresolved"]),
    ("active_contrast_clause", "I prefer the first approach, but use the second.", ["active_current", "active_current"]),
    ("sequence_clause", "First describe the issue, then compare alternatives.", ["active_current"]),
    ("dual_request_same_clause", "I want both an explanation and a comparison.", ["active_current"]),
    ("dual_request_contrast", "I want an explanation, and I also want a comparison.", ["active_current"]),
    ("correction", "The earlier version was unclear. Now provide a concise account.", ["active_current", "active_current"]),
    ("unicode_apostrophe_negation", "I don’t need that option.", ["negated"]),
    ("apostrophe_not_quote", "I don't want to stop.", ["negated"]),
    ("quoted_term_inside_active_request", "Explain the term ‘choice’ in this sentence.", ["unresolved"]),
    ("simple_active", "Please explain the difference.", ["active_current"]),
]


def test_adversarial_clause_status_matrix():
    failures = []
    for case_id, text, expected in CASES:
        actual = [frame.discourse_status for frame in v14.segment_clause_evidence(text)]
        if actual != expected:
            failures.append({"case_id": case_id, "expected": expected, "actual": actual})
    assert not failures, failures


def test_context_preserving_projection_keeps_unresolved_anaphoric_antecedent():
    text = 'The statement "option B" is unclear. It also has a lower cost.'
    frames = v14.segment_clause_evidence(text)
    active = v14.active_clause_text(frames)
    contextual = v14.context_preserving_active_text(frames)
    assert frames[0].discourse_status == "unresolved"
    assert active.text == "It also has a lower cost"
    assert contextual.text == 'The statement "option B" is unclear It also has a lower cost'
    assert contextual.context_only_clause_indices == (0,)


def test_context_projection_does_not_restore_suppressed_clause():
    text = "I was going to choose the first option. Now compare the alternatives."
    frames = v14.segment_clause_evidence(text)
    contextual = v14.context_preserving_active_text(frames)
    assert "I was going to" not in contextual.text
    assert contextual.text == "Now compare the alternatives"
    assert contextual.context_only_clause_indices == ()


def test_active_and_context_projections_agree_without_anaphora():
    frames = v14.segment_clause_evidence("Explain the issue. Compare the options.")
    assert v14.active_clause_text(frames).text == v14.context_preserving_active_text(frames).text

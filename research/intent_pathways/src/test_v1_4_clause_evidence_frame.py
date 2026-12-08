from __future__ import annotations

import pytest

from v1_4_clause_evidence_frame import build_clause_evidence_frame


def test_support_requires_explicit_upstream_evidence() -> None:
    frame = build_clause_evidence_frame("Please explain the concept.")
    assert not any(frame.supporting_clauses.values())
    assert not frame.active_conflict


def test_active_support_indices_are_validated() -> None:
    with pytest.raises(ValueError, match="active clause indices"):
        build_clause_evidence_frame(
            "Don't build a plan.", supporting_clauses={"action_planning": [0]}
        )


def test_opposition_must_reference_negated_clause() -> None:
    frame = build_clause_evidence_frame(
        "Don't build a plan.", opposing_clauses={"action_planning": [0]}
    )
    assert frame.opposing_clauses["action_planning"] == (0,)
    with pytest.raises(ValueError, match="negated clause indices"):
        build_clause_evidence_frame(
            "Build a plan.", opposing_clauses={"action_planning": [0]}
        )


def test_symmetric_marker_and_two_explicit_strategies_flag_conflict() -> None:
    frame = build_clause_evidence_frame(
        "I want both options at the same time.",
        supporting_clauses={
            "action_planning": [0],
            "grounded_explanation": [0],
        },
    )
    assert frame.active_conflict


def test_two_strategies_without_symmetric_marker_do_not_auto_conflict() -> None:
    frame = build_clause_evidence_frame(
        "Explain this and suggest a next step.",
        supporting_clauses={
            "action_planning": [0],
            "grounded_explanation": [0],
        },
    )
    assert not frame.active_conflict


def test_empty_active_projection_is_conflict_diagnostic() -> None:
    frame = build_clause_evidence_frame("Don't build anything.")
    assert not frame.active_clause_indices
    assert frame.active_conflict


def test_narrow_missing_referent_pattern() -> None:
    assert build_clause_evidence_frame("Fix it.").missing_referent
    assert build_clause_evidence_frame("Fix the broken handle.").missing_referent is False
    assert build_clause_evidence_frame("Please explain the concept.").missing_referent is False


def test_unknown_strategy_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown strategy"):
        build_clause_evidence_frame("Explain this.", supporting_clauses={"other": [0]})

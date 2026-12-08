"""Research-only clause-scoped evidence frame for v1.4.

This module does not infer strategy support from raw text. Callers must supply
strategy evidence with provenance from an upstream extractor. The lexical
underspecification and conflict markers are conservative diagnostics only.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from v1_4_evidence_representation import ClauseFrame, segment_clause_evidence

STRATEGIES = (
    "reflective_listening",
    "action_planning",
    "clarify",
    "grounded_explanation",
)

# Generic imperative forms, deliberately independent of mental-health domain terms.
_IMPERATIVE = re.compile(r"^\s*(?:please\s+)?(fix|write|compare|build|tell|explain|describe|summarize|choose|make)\b", re.IGNORECASE)
_UNRESOLVED_OBJECT = re.compile(r"^\s*(?:it|this|that|them|these|those|those\s+two)\b", re.IGNORECASE)
_SYMMETRIC_PRIORITY = re.compile(
    r"\b(?:both|equally|at\s+the\s+same\s+time|don't\s+pick|do\s+not\s+pick|neither\s+one)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ClauseEvidenceFrame:
    schema_version: str
    clauses: tuple[ClauseFrame, ...]
    supporting_clauses: Mapping[str, tuple[int, ...]]
    opposing_clauses: Mapping[str, tuple[int, ...]]
    active_clause_indices: tuple[int, ...]
    active_conflict: bool
    missing_referent: bool
    unresolved_clause_indices: tuple[int, ...]
    limitations: tuple[str, ...]


def _validated_indices(value: Mapping[str, tuple[int, ...] | list[int]],
                       clauses: tuple[ClauseFrame, ...]) -> dict[str, tuple[int, ...]]:
    unknown = set(value) - set(STRATEGIES)
    if unknown:
        raise ValueError(f"unknown strategy labels: {sorted(unknown)}")
    result: dict[str, tuple[int, ...]] = {}
    valid = {c.clause_index for c in clauses if c.discourse_status == "active_current"}
    for label in STRATEGIES:
        indices = tuple(sorted(set(value.get(label, ()))))
        if any(not isinstance(i, int) or isinstance(i, bool) or i not in valid for i in indices):
            raise ValueError(f"{label} evidence must reference active clause indices")
        result[label] = indices
    return result


def _has_missing_referent(clauses: tuple[ClauseFrame, ...]) -> bool:
    """Flag a narrow imperative + unresolved-object surface pattern.

    This is not coreference resolution. It intentionally avoids deciding whether
    an earlier clause grounds the pronoun; such cases remain diagnostic risks.
    """
    active = [c for c in clauses if c.discourse_status == "active_current"]
    for clause in active:
        match = _IMPERATIVE.match(clause.text)
        if not match:
            continue
        remainder = clause.text[match.end():].strip()
        if _UNRESOLVED_OBJECT.match(remainder):
            return True
    return False


def build_clause_evidence_frame(
    text: str,
    supporting_clauses: Mapping[str, tuple[int, ...] | list[int]] | None = None,
    opposing_clauses: Mapping[str, tuple[int, ...] | list[int]] | None = None,
) -> ClauseEvidenceFrame:
    """Build a frame from conservative discourse tags and explicit evidence.

    Supports are never inferred from cue words here. A strategy can be supported
    only when an upstream extractor supplies its active clause index. Opposing
    evidence must likewise be explicitly supplied and must refer to a clause
    tagged negated by the clause segmenter in a future schema revision; for this
    prototype it is represented separately and validated against all clauses.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    clauses = segment_clause_evidence(text)
    supports = _validated_indices(supporting_clauses or {}, clauses)

    opposing: dict[str, tuple[int, ...]] = {}
    negated_indices = {c.clause_index for c in clauses if c.discourse_status == "negated"}
    supplied_opposition = opposing_clauses or {}
    unknown = set(supplied_opposition) - set(STRATEGIES)
    if unknown:
        raise ValueError(f"unknown strategy labels: {sorted(unknown)}")
    for label in STRATEGIES:
        indices = tuple(sorted(set(supplied_opposition.get(label, ()))))
        if any(not isinstance(i, int) or isinstance(i, bool) or i not in negated_indices for i in indices):
            raise ValueError(f"{label} opposing evidence must reference negated clause indices")
        opposing[label] = indices

    active_indices = tuple(c.clause_index for c in clauses if c.discourse_status == "active_current")
    unresolved = tuple(c.clause_index for c in clauses if c.discourse_status == "unresolved")
    positive_labels = {label for label, indices in supports.items() if indices}
    symmetric_marker = any(
        _SYMMETRIC_PRIORITY.search(clauses[i].text)
        for i in active_indices
    )
    all_supported_opposed = bool(positive_labels) and all(
        bool(opposing[label]) for label in positive_labels
    )
    # Distinct strategy proposals alone are not enough: the symmetric-priority
    # marker is required to call this an explicit multi-intent conflict.
    active_conflict = (
        not active_indices
        or (len(positive_labels) >= 2 and symmetric_marker)
        or all_supported_opposed
    )
    return ClauseEvidenceFrame(
        schema_version="1.4.1-prototype",
        clauses=clauses,
        supporting_clauses=supports,
        opposing_clauses=opposing,
        active_clause_indices=active_indices,
        active_conflict=active_conflict,
        missing_referent=_has_missing_referent(clauses),
        unresolved_clause_indices=unresolved,
        limitations=(
            "strategy support and opposition are caller-supplied, not inferred from raw text",
            "discourse tagger is incomplete and may miss scope, attribution, or quotation boundaries",
            "missing_referent is a narrow surface heuristic, not coreference resolution",
            "active_conflict is a diagnostic predicate, not a response or safety decision",
            "not clinically validated and not authorized for production use",
        ),
    )

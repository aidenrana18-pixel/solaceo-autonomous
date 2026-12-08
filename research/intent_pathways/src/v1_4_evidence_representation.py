"""v1.4 research-only typed evidence representation prototype.

Normalizes already-produced pathway outputs into traceable evidence atoms.
It does not infer intent, change pathway predictions, arbitrate, or access data.
All spans are explicitly marked as normalized-text coordinates because v1.2
normalizes input before extracting offsets.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

STRATEGIES = {
    "reflective_listening",
    "action_planning",
    "clarify",
    "grounded_explanation",
}
SOURCES = {"v0.1", "v1.2", "minilm"}


@dataclass(frozen=True)
class EvidenceAtom:
    atom_id: str
    source: str
    kind: str
    strategy: str | None
    value: str
    stance: str
    clause_index: int | None
    span_start: int | None
    span_end: int | None
    coordinate_space: str | None
    provenance: str
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvidenceBundle:
    schema_version: str
    input_text_sha256: str
    atoms: tuple[EvidenceAtom, ...]
    pathway_proposals: dict[str, str | None]
    conflicts: tuple[dict[str, Any], ...]
    unresolved: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "input_text_sha256": self.input_text_sha256,
            "atoms": [asdict(atom) for atom in self.atoms],
            "pathway_proposals": dict(self.pathway_proposals),
            "conflicts": [dict(x) for x in self.conflicts],
            "unresolved": list(self.unresolved),
        }


def _atom(atom_id: str, source: str, kind: str, strategy: str | None,
          value: str, stance: str, provenance: str, clause_index: int | None = None,
          span: tuple[int, int] | None = None, limitations: tuple[str, ...] = ()) -> EvidenceAtom:
    start, end = span if span is not None else (None, None)
    return EvidenceAtom(
        atom_id=atom_id, source=source, kind=kind, strategy=strategy,
        value=value, stance=stance, clause_index=clause_index,
        span_start=start, span_end=end,
        coordinate_space="v1.2_normalized_text" if span is not None else None,
        provenance=provenance, limitations=limitations,
    )


def build_evidence_bundle(text: str, v01: dict[str, Any],
                          v12: dict[str, Any], ml: dict[str, Any]) -> EvidenceBundle:
    """Build a typed, provenance-preserving bundle from frozen pathway packets."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    import hashlib
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    atoms: list[EvidenceAtom] = []
    unresolved: list[str] = []
    conflicts: list[dict[str, Any]] = []

    # v0.1 feature identifiers are categorical observations, not text spans.
    for pathway, features in v01.get("feature_ids", {}).items():
        for index, feature in enumerate(features):
            atoms.append(_atom(
                f"v01:{pathway}:{index}", "v0.1", "pathway_feature",
                None, str(feature), "observed", f"v0.1.feature_ids.{pathway}",
                limitations=("heuristic_feature_not_probability", "no_text_span"),
            ))
    for reason in v01.get("abstention_reason", []):
        atoms.append(_atom(
            f"v01:abstain:{len(atoms)}", "v0.1", "abstention_reason",
            None, str(reason), "caution", "v0.1.abstention_reason",
        ))

    phrases = v12.get("cue_phrases", [])
    offsets = v12.get("offsets", [])
    clauses = v12.get("clause_indices", [])
    negations = v12.get("negation_flags", [])
    cue_strategies = v12.get("cue_strategies", [])
    lengths = {len(phrases), len(offsets), len(clauses), len(negations), len(cue_strategies)}
    if len(lengths) != 1:
        unresolved.append("v1.2_evidence_arrays_length_mismatch")
    else:
        for i, (phrase, strategy, offset, clause, negated) in enumerate(
            zip(phrases, cue_strategies, offsets, clauses, negations, strict=True)
        ):
            valid_span = (
                isinstance(offset, list) and len(offset) == 2
                and all(isinstance(x, int) and not isinstance(x, bool) for x in offset)
                and 0 <= offset[0] <= offset[1]
            )
            span = (offset[0], offset[1]) if valid_span else None
            if not valid_span:
                unresolved.append(f"v1.2_invalid_span:{i}")
            if strategy not in STRATEGIES:
                strategy = None
                unresolved.append(f"v1.2_unknown_cue_strategy:{i}")
            atoms.append(_atom(
                f"v12:cue:{i}", "v1.2", "lexical_cue", strategy,
                str(phrase), "negated" if bool(negated) else "positive",
                f"v1.2.evidence[{i}]",
                clause_index=clause if isinstance(clause, int) else None,
                span=span,
                limitations=("cue_strategy_unavailable",) if strategy is None else (),
            ))
    reason = v12.get("classification_reason")
    if reason:
        atoms.append(_atom(
            "v12:classification", "v1.2", "classification_reason", None,
            str(reason), "interpretation", "v1.2.classification_reason",
        ))

    ranked = ml.get("ranked_similarities") or {}
    if set(ranked) != STRATEGIES:
        unresolved.append("minilm_ranked_labels_incomplete_or_unexpected")
    for strategy, score in ranked.items():
        atoms.append(_atom(
            f"ml:rank:{strategy}", "minilm", "similarity_rank",
            strategy if strategy in STRATEGIES else None, str(score),
            "ranking_only", f"minilm.ranked_similarities.{strategy}",
            limitations=("uncalibrated_similarity_not_probability",),
        ))
    if ml.get("proposed_label") in STRATEGIES:
        atoms.append(_atom(
            "ml:proposal", "minilm", "pathway_proposal",
            ml["proposed_label"], ml["proposed_label"], "proposal",
            "minilm.proposed_label",
            limitations=("not_a_calibrated_probability",),
        ))

    proposals = {
        "v0.1": v01.get("proposed_label"),
        "v1.2": v12.get("proposed_label"),
        "minilm": ml.get("proposed_label"),
    }
    positive = {k: v for k, v in proposals.items() if v in STRATEGIES}
    if len(set(positive.values())) > 1:
        conflicts.append({
            "type": "pathway_proposal_disagreement",
            "proposals": positive,
            "resolution": "unresolved",
        })
    negated_labels = set()
    negated_labels = {atom.strategy for atom in atoms if atom.stance == "negated" and atom.strategy}
    if negated_labels:
        unresolved.append("negated_strategy_cue_present")
    if any(atom.kind == "lexical_cue" for atom in atoms):
        unresolved.append("cue_spans_are_normalized_text_coordinates")
    if not text.strip():
        unresolved.append("empty_input")
    return EvidenceBundle(
        schema_version="1.4.0-prototype",
        input_text_sha256=digest,
        atoms=tuple(atoms),
        pathway_proposals=proposals,
        conflicts=tuple(conflicts),
        unresolved=tuple(sorted(set(unresolved))),
    )


# Clause-scoped representation primitives. These are deliberately conservative:
# unresolved discourse is retained rather than coerced into an active intent.
import re
from dataclasses import dataclass

DISCOURSE_STATUSES = {
    "active_current", "negated", "quoted_attributed", "deferred_future",
    "superseded_past", "hypothetical", "unresolved",
}


@dataclass(frozen=True)
class ClauseFrame:
    clause_index: int
    text: str
    span_start: int
    span_end: int
    discourse_status: str
    status_evidence: tuple[str, ...]


@dataclass(frozen=True)
class NormalizedTextMap:
    original_text: str
    normalized_text: str
    # One original half-open span for each normalized character.
    normalized_char_to_original: tuple[tuple[int, int], ...]

    def original_span(self, start: int, end: int) -> tuple[int, int]:
        if not (0 <= start < end <= len(self.normalized_text)):
            raise ValueError("normalized span must be a non-empty in-range half-open span")
        mapped = self.normalized_char_to_original[start:end]
        return min(x[0] for x in mapped), max(x[1] for x in mapped)


def normalize_with_offset_map(text: str) -> NormalizedTextMap:
    """Mirror v1.2 normalization while retaining reversible source coordinates.

    Per-character casefold expansion and whitespace/rewrite operations preserve
    conservative source coverage. Rewritten characters map to the complete
    original span that produced the rewrite.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    chars: list[tuple[str, int, int]] = []
    for index, char in enumerate(text):
        folded = char.casefold().replace("’", "'")
        chars.extend((out, index, index + 1) for out in folded)

    def replace(pattern: str, replacement: str) -> None:
        nonlocal chars
        source = "".join(x[0] for x in chars)
        matches = list(re.finditer(pattern, source))
        if not matches:
            return
        result: list[tuple[str, int, int]] = []
        cursor = 0
        for match in matches:
            result.extend(chars[cursor:match.start()])
            covered = chars[match.start():match.end()]
            lo = min(x[1] for x in covered)
            hi = max(x[2] for x in covered)
            result.extend((out, lo, hi) for out in replacement)
            cursor = match.end()
        result.extend(chars[cursor:])
        chars = result

    replace(r"\bdo not\b", "don't")
    replace(r"\bcannot\b", "can't")

    collapsed: list[tuple[str, int, int]] = []
    index = 0
    while index < len(chars):
        char, lo, hi = chars[index]
        if char.isspace():
            run_lo, run_hi = lo, hi
            index += 1
            while index < len(chars) and chars[index][0].isspace():
                run_lo = min(run_lo, chars[index][1])
                run_hi = max(run_hi, chars[index][2])
                index += 1
            collapsed.append((" ", run_lo, run_hi))
        else:
            collapsed.append((char, lo, hi))
            index += 1

    while collapsed and collapsed[0][0] == " ":
        collapsed.pop(0)
    while collapsed and collapsed[-1][0] == " ":
        collapsed.pop()
    normalized = "".join(x[0] for x in collapsed)
    mapping = tuple((x[1], x[2]) for x in collapsed)
    return NormalizedTextMap(text, normalized, mapping)


def map_v12_cue_span_to_original(text_map: NormalizedTextMap,
                                 start: int, end: int) -> tuple[int, int]:
    """Translate a v1.2 normalized-text cue span to original input coordinates."""
    return text_map.original_span(start, end)


_CLAUSE_SPLIT = re.compile(
    r"[.!?;]+|\s*,?\s+(?:but|however|whereas|yet|instead|actually)\s+", re.IGNORECASE
)
_NEGATION = re.compile(
    r"\b(?:don't|don’t|do not|doesn't|didn't|not|never|no need to|not looking for|"
    r"skip|stop|neither|nor|cannot|can't|won't)\b", re.IGNORECASE
)
_DEFERRED = re.compile(
    r"(?:^\s*(?:tomorrow|later|afterward|afterwards|once\b|after\b|next time\b)|"
    r"\b(?:until|once|after)\s+(?:tomorrow|later|afterward|afterwards)\b)",
    re.IGNORECASE,
)
_SUPERSEDED = re.compile(
    r"^\s*(?:i was going to|i initially|initially|earlier|i used to|"
    r"part of me thought|i had planned to|i planned to)\b", re.IGNORECASE,
)
_HYPOTHETICAL = re.compile(
    r"^\s*(?:if\b|hypothetically\b|imagine\s+if\b|even\s+if\b)",
    re.IGNORECASE,
)
_ATTRIBUTION = re.compile(
    r"^\s*(?:my\s+\w+\s+said|they\s+said|the\s+book\s+says|"
    r"the\s+textbook\s+says|the\s+phrase|the\s+term|the\s+words|according\s+to)\b", re.IGNORECASE,
)


def segment_clause_evidence(text: str) -> tuple[ClauseFrame, ...]:
    """Split clauses and assign conservative discourse status, not intent.

    Quotes and attributed speech are inert. Ambiguous partial quote boundaries,
    overlapping status triggers, and clauses with uncertain scope are unresolved.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    frames: list[ClauseFrame] = []
    quote_spans: list[tuple[int, int]] = []
    quote_start: int | None = None
    quote_mode: str | None = None
    for i, char in enumerate(text):
        if char in ('"', '“', '‘'):
            if quote_start is None:
                quote_start = i
                quote_mode = {'"': 'double', '“': 'curly_double', '‘': 'curly_single'}[char]
            elif char == '"' and quote_mode == 'double':
                quote_spans.append((quote_start, i + 1))
                quote_start = None
                quote_mode = None
        elif (char == '”' and quote_mode == 'curly_double') or (char == '’' and quote_mode == 'curly_single'):
            quote_spans.append((quote_start, i + 1))
            quote_start = None
            quote_mode = None
    unmatched_quote = quote_start is not None

    cursor = 0
    for match in _CLAUSE_SPLIT.finditer(text):
        if text[cursor:match.start()].strip():
            frames.append(_classify_clause(text, cursor, match.start(), len(frames), quote_spans, unmatched_quote))
        cursor = match.end()
    if text[cursor:].strip():
        frames.append(_classify_clause(text, cursor, len(text), len(frames), quote_spans, unmatched_quote))
    return tuple(frames)


def _classify_clause(text: str, start: int, end: int, index: int,
                     quote_spans: list[tuple[int, int]], unmatched_quote: bool) -> ClauseFrame:
    raw = text[start:end]
    stripped = raw.strip()
    lead = len(raw) - len(raw.lstrip())
    actual_start = start + lead
    actual_end = actual_start + len(stripped)
    evidence: list[str] = []
    overlaps = [(a, b) for a, b in quote_spans if a < actual_end and b > actual_start]
    fully_quoted = any(a <= actual_start and b >= actual_end for a, b in overlaps)
    partial_quote = bool(overlaps) and not fully_quoted
    if fully_quoted or _ATTRIBUTION.search(stripped):
        status = "quoted_attributed"
        evidence.append("quotation_or_attribution")
    else:
        triggers = []
        if _NEGATION.search(stripped):
            triggers.append(("negated", "explicit_negation_marker"))
        if _DEFERRED.search(stripped):
            triggers.append(("deferred_future", "future_time_or_dependency_marker"))
        if _SUPERSEDED.search(stripped):
            triggers.append(("superseded_past", "retrospective_or_retracted_intent_marker"))
        if _HYPOTHETICAL.search(stripped):
            triggers.append(("hypothetical", "conditional_or_hypothetical_marker"))
        if partial_quote or unmatched_quote or len(triggers) > 1:
            status = "unresolved"
            evidence.append("ambiguous_scope_or_quote_boundary")
            evidence.extend(reason for _, reason in triggers)
        elif triggers:
            status, reason = triggers[0]
            evidence.append(reason)
        else:
            status = "active_current"
            evidence.append("no_suppressing_discourse_marker_detected")
    return ClauseFrame(index, stripped, actual_start, actual_end, status, tuple(evidence))


@dataclass(frozen=True)
class ClauseScopedText:
    text: str
    source_spans: tuple[tuple[int, int], ...]
    excluded_clause_indices: tuple[int, ...]
    unresolved_clause_indices: tuple[int, ...]
    context_only_clause_indices: tuple[int, ...] = ()


def active_clause_text(frames: tuple[ClauseFrame, ...]) -> ClauseScopedText:
    """Return only explicitly active clauses, preserving their source spans.

    This is an input-preparation primitive only. It does not resolve pronouns,
    infer omitted context, or claim that active-only encoding is superior.
    """
    active = [frame for frame in frames if frame.discourse_status == "active_current"]
    excluded = tuple(
        frame.clause_index for frame in frames
        if frame.discourse_status not in {"active_current", "unresolved"}
    )
    unresolved = tuple(
        frame.clause_index for frame in frames
        if frame.discourse_status == "unresolved"
    )
    return ClauseScopedText(
        text=" ".join(frame.text for frame in active),
        source_spans=tuple((frame.span_start, frame.span_end) for frame in active),
        excluded_clause_indices=excluded,
        unresolved_clause_indices=unresolved,
    )


_ANAPHORIC_REFERENCE = re.compile(
    r"\b(?:it|this|that|these|those|them|they|one|ones|former|latter)\b",
    re.IGNORECASE,
)
_CONTEXT_CONNECTIVE = re.compile(r"^\\s*(?:but|however|instead|actually|yet|whereas)\\b", re.IGNORECASE)


def context_preserving_active_text(frames: tuple[ClauseFrame, ...]) -> ClauseScopedText:
    """Retain active clauses plus narrowly needed unresolved antecedent context.

    An immediately preceding unresolved clause is retained as context-only when
    an active clause contains an explicit anaphoric reference. Negated, quoted,
    deferred and superseded clauses are never reintroduced. Context-only clauses
    remain separately identified and are not reclassified as active evidence.
    """
    selected: set[int] = set()
    context_only: set[int] = set()
    by_index = {frame.clause_index: frame for frame in frames}
    for frame in frames:
        if frame.discourse_status != "active_current":
            continue
        selected.add(frame.clause_index)
        if _ANAPHORIC_REFERENCE.search(frame.text):
            previous = [
                item for item in frames
                if item.clause_index < frame.clause_index
                and item.discourse_status == "unresolved"
            ]
            if previous:
                antecedent = previous[-1]
                selected.add(antecedent.clause_index)
                context_only.add(antecedent.clause_index)
    ordered = [by_index[i] for i in sorted(selected)]
    excluded = tuple(
        frame.clause_index for frame in frames
        if frame.discourse_status not in {"active_current", "unresolved"}
    )
    unresolved = tuple(
        frame.clause_index for frame in frames
        if frame.discourse_status == "unresolved"
    )
    return ClauseScopedText(
        text=" ".join(frame.text for frame in ordered),
        source_spans=tuple((frame.span_start, frame.span_end) for frame in ordered),
        excluded_clause_indices=excluded,
        unresolved_clause_indices=unresolved,
        context_only_clause_indices=tuple(sorted(context_only)),
    )

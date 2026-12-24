"""Decide whether two remembered claims agree, clash, or replace one another. Pure functions, no I/O.

Used by ``grounded_memory``. Two levels of certainty are kept apart on purpose:

* Records under the same topic key are about the same thing, so ``settles`` may retire the older one.
* Records under different keys are only *compared by wording* (``same_slot``). That is a guess, so it can
  flag and reorder search results but never changes what is stored.

Evidence: docs/reports/memory-updates-20261222.
"""
from __future__ import annotations

import re
from datetime import datetime, time
from functools import lru_cache
from typing import Any

from .campaign.longmemeval import STOP

MIN_CONFIDENCE_TO_SETTLE = 0.5
MAX_VALUE_WORDS = 8
_COPULA = frozenset({"is", "was", "are", "were", "be", "=", ":", "equals"})
_MEASURE_VERBS = _COPULA | {"scored", "reached", "takes", "took", "costs", "cost", "has", "had", "uses", "used"}
_NEGATION = frozenset({"not", "never", "no", "longer", "isn't", "wasn't", "aren't", "weren't", "doesn't", "didn't",
                       "cannot", "can't", "don't"})
_AUXILIARY = frozenset({"do", "does", "did"})
_OPPOSITES = {frozenset(pair) for pair in (
    ("open", "closed"), ("on", "off"), ("enabled", "disabled"), ("true", "false"), ("passed", "failed"),
    ("passes", "fails"), ("increased", "decreased"), ("up", "down"), ("supported", "unsupported"),
    ("available", "unavailable"), ("allowed", "forbidden"), ("active", "inactive"), ("higher", "lower"))}
_JOINERS = frozenset({"of", "to", "by", "in", "for", "with", "at", "on", "from", "as"})
_NUMBER = re.compile(r"[~$<>]?\d[\d.,:/%-]*[a-z%]{0,3}", re.IGNORECASE)


@lru_cache(maxsize=2048)
def _words(claim: str) -> tuple[str, ...]:
    spaced = re.sub(r"\s*=\s*", " = ", claim.replace("\u2019", "'"))
    return tuple(w for w in (raw.strip(".,;!?\"()[]") for raw in spaced.split()) if w)


def same_claim(a: str, b: str) -> bool:
    """The same words, ignoring case, spacing and closing punctuation."""
    return [w.casefold() for w in _words(a)] == [w.casefold() for w in _words(b)]


def same_slot(a: str, b: str) -> bool:
    """True if the claims look like two different values for one thing ("X is 5" and "X is 7").

    The claims must share their opening (what is described) and differ in one place only (the value).
    """
    left, right = _words(a), _words(b)
    low_left, low_right = [w.casefold() for w in left], [w.casefold() for w in right]
    if low_left == low_right:
        return False
    if (bool(_NEGATION & set(low_left)) != bool(_NEGATION & set(low_right))
            and _drop_negation(low_left) == _drop_negation(low_right)):
        return True

    start = 0
    while start < min(len(left), len(right)) and low_left[start] == low_right[start]:
        start += 1
    end = 0
    while end < min(len(left), len(right)) - start and low_left[-1 - end] == low_right[-1 - end]:
        end += 1
    opening = low_left[:start]
    value_a, value_b = left[start:len(left) - end], right[start:len(right) - end]
    if not value_a or not value_b or max(len(value_a), len(value_b)) > MAX_VALUE_WORDS:
        return False
    if not any(w not in STOP and w not in _COPULA for w in opening):
        return False  # nothing shared says what the claims are about
    if len(value_a) == len(value_b) == 1 and frozenset((value_a[0].casefold(), value_b[0].casefold())) in _OPPOSITES:
        return True
    if all(_NUMBER.fullmatch(v[0]) for v in (value_a, value_b)):
        # a number after a verb is a measurement; before one ("run 3 scored") it is a name.
        # "120ms on CPU" and "450ms on GPU" differ in two places, so both can be true.
        after = set(low_left[start:] + low_right[start:])
        differing = {w.casefold() for w in value_a + value_b}
        return not _COPULA & after and not _JOINERS & differing and bool(_MEASURE_VERBS & set(opening))
    # A shared short ending belongs to the values ("Harvard | University"); a longer one is another detail.
    ending = low_left[len(left) - end:]
    if end > 2 or (_JOINERS | _COPULA) & set(ending):
        return False
    # So does a shared capitalised start ("by | The Clash", "in | San Antonio"). If that uses up the opening,
    # the claims only share part of a name ("Carl | Sagan is ...").
    while start and not (left[start - 1][:1].islower() or left[start - 1] in {"=", ":"}):
        start -= 1
    if not any(w not in STOP and w not in _COPULA for w in low_left[:start]):
        return False
    return not (_is_clause(left[start:]) or _is_clause(right[start:]))


def _drop_negation(words: list[str]) -> list[str]:
    # the plural/verb "s" goes too: "it runs" and "it does not run"
    return [w.removesuffix("s") for w in words if w not in _NEGATION and w not in _AUXILIARY]


def _is_clause(value: tuple[str, ...]) -> bool:
    """The differing part says more than a value: it has its own verb, or a phrase like "married to"."""
    if _COPULA & {w.casefold() for w in value}:
        return True
    if value[0].casefold() in _JOINERS:
        return True
    return any(word[:1].islower() and word not in STOP and nxt in _JOINERS
               for word, nxt in zip(value, value[1:], strict=False))


def observed(entry: dict[str, Any]) -> datetime | None:
    """When the claim was seen to be true, if the writer said so. Arrival time is not a substitute."""
    stamp = entry.get("observed_utc")
    return datetime.fromisoformat(stamp) if isinstance(stamp, str) else None


def stands_from(entry: dict[str, Any]) -> datetime | None:
    """From when on the claim counts. A correction counts from the moment it was made, whatever date it is about."""
    seen = observed(entry)
    if entry.get("supersedes"):
        made = datetime.fromisoformat(entry["created_utc"])
        return max(made, seen) if seen else made
    return seen


def newer(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether ``a`` counts from later than ``b`` and is sound enough to replace it.

    A guess, a weak claim, or one that will itself expire, never replaces anything: the clash stays visible.
    """
    from_a, from_b = stands_from(a), stands_from(b)
    if from_a is None or from_b is None or from_a <= from_b:
        return False
    if from_a.date() == from_b.date() and time() in (from_a.time(), from_b.time()):
        return False  # one of them only gives the day
    return (a.get("expires_utc") is None and a.get("basis") != "guess"
            and float(a.get("confidence", 0.0)) >= MIN_CONFIDENCE_TO_SETTLE)


def settles(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Same-topic rule: a later, sound observation of the same kind with a different claim retires ``b``.

    Skills are left out: they enter prompts, so only an explicit, reviewed replacement may retire one.
    One person's instruction does not retire another's.
    """
    if a.get("basis") == b.get("basis") == "instruction" and a.get("provenance") != b.get("provenance"):
        return False
    return a.get("kind") == b.get("kind") != "skill" and newer(a, b) and not same_claim(a["claim"], b["claim"])


def clash(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Same-topic rule: records of one kind that say the same thing agree; anything else clashes."""
    return a.get("kind") != b.get("kind") or not same_claim(a["claim"], b["claim"])


def order_by_wording(entries: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Find likely clashes between different topics in ranked results and put the newer claim first.

    Returns the reordered entries and one record per pair; ``current`` is None when nothing says which is newer.
    """
    ranked = list(entries)
    pairs: list[dict[str, Any]] = []
    for i, first in enumerate(entries):
        for second in entries[i + 1:]:
            if (first["topic_key"] == second["topic_key"] or first["kind"] != second["kind"]
                    or first["scope"] != second["scope"] or not same_slot(first["claim"], second["claim"])):
                continue
            current = first if newer(first, second) else second if newer(second, first) else None
            pairs.append({"memory_ids": [first["memory_id"], second["memory_id"]],
                          "current": current["memory_id"] if current else None})
    # oldest first within the ranking's own slots, so three or more versions also end up newest first
    by_id = {e["memory_id"]: e for e in entries}
    position = {mid: i for i, mid in enumerate(by_id)}
    for _ in pairs:
        moved = False
        for pair in pairs:
            if pair["current"] is None:
                continue
            old = next(m for m in pair["memory_ids"] if m != pair["current"])
            if position[old] < position[pair["current"]]:
                position[old], position[pair["current"]] = position[pair["current"]], position[old]
                moved = True
        if not moved:
            break
    ranked.sort(key=lambda e: position[e["memory_id"]])
    return ranked, pairs

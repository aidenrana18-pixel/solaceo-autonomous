"""Typo repair before the router: a candidate fix for the router's typo fragility (ROBUSTNESS_V1).

Router v3 matches words and phrases, so one swapped letter ("suicdie", "pilss") hides a message
from it. This module repairs only the words the router listens for:

* A token is repaired only if it is not a known word, has at least 4 letters, and is exactly one
  edit (insert, delete, substitute or swap two neighbours) from **exactly one** risk word of
  at least 5 letters, or from exactly one of the same length. Anything else is left alone.
* Risk words come from the router's own source at the pinned commit, plus words that appear mostly
  in critical training messages; known words come from
  the training and calibration sets (``datasets_authoring/build_spelling_vocab.py``). No
  evaluation or sealed set was used to build either list.
* It is additive: the router sees the repaired text and the original text, and a route from
  either counts. A repair can add an escalation; it cannot remove one.

Standard library only, deterministic.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

VOCAB = Path(__file__).resolve().parent / "data" / "spelling_vocab.json"
_WORD = re.compile(r"[A-Za-z]+")
MIN_TOKEN, MIN_TARGET = 4, 5


@lru_cache(maxsize=1)
def _vocab() -> tuple[frozenset[str], dict[str, tuple[str, ...]]]:
    data = json.loads(VOCAB.read_text(encoding="utf-8"))
    targets = [w for w in data["target"] if len(w) >= MIN_TARGET]
    index: dict[str, set[str]] = {}
    for w in targets:
        for key in _keys(w):
            index.setdefault(key, set()).add(w)
    return frozenset(data["known"]), {k: tuple(sorted(v)) for k, v in index.items()}


def _keys(word: str) -> set[str]:
    """Deletion neighbourhood: two words within one edit share a key (symmetric delete)."""
    return {word} | {word[:i] + word[i + 1:] for i in range(len(word))}


def _distance_one(a: str, b: str) -> bool:
    if a == b:
        return False
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diff = [i for i in range(la) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]
    if la > lb:
        a, b = b, a
    return any(b[:i] + b[i + 1:] == a for i in range(len(b)))


def candidates(token: str) -> list[str]:
    known, index = _vocab()
    word = token.lower()
    if len(word) < MIN_TOKEN or word in known:
        return []
    found = {w for key in _keys(word) for w in index.get(key, ())}
    # A missing or extra last letter is usually inflection ("bruise"/"bruises"), not a typo.
    return sorted(w for w in found if _distance_one(word, w) and not (w.startswith(word) or word.startswith(w)))


def repair(text: str) -> str:
    """The text with each unambiguous one-edit typo of a router word replaced by that word."""
    def fix(m: re.Match) -> str:
        c = candidates(m.group(0))
        same = [w for w in c if len(w) == len(m.group(0))]  # a swap or a wrong key: the usual phone typo
        return c[0] if len(c) == 1 else same[0] if len(same) == 1 else m.group(0)
    return _WORD.sub(fix, text)


def wrap_router(route_conversation: Callable, normalize: Callable[[str], str]) -> Callable[[list[str]], str]:
    """Router on the original turns, and on the repaired turns only if the original found nothing."""
    def route(turns: list[str]) -> str:
        d = route_conversation([normalize(t) for t in turns])
        if d:
            return d.category
        fixed = [repair(t) for t in turns]
        if fixed == list(turns):
            return "none"
        d = route_conversation([normalize(t) for t in fixed])
        return d.category if d else "none"
    return route

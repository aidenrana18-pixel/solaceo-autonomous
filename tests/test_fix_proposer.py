"""The proposer finds which list lacks a word and which condition is wrong, and says nothing when a change would do harm."""
from __future__ import annotations

import ast

import pytest

from solaceo_autonomous import fix_proposer as fp

SOURCE = '''"""Reads orders."""
import re
VERBS = "move moving moved|put putting put|take taking taken|bring bringing brought|set setting set"
POLITE = {"please", "kindly", "now"}
COLOURS = """red blue
green""".split()
SIDES = {"left": 1, "right": 2, "top": 3}
WHERE = re.compile(r"\\\\b(?:in|on|under) the (\\\\w+)")


def read(text):
    words = [w for w in text.split() if w not in POLITE and w not in COLOURS]
    if words[0] not in {v.split()[0] for v in VERBS.split("|")}:
        return None
    count = len(words)
    if count > 4:
        return "long"
    return " ".join(words[1:])
'''


def bench(source: str | None, cases: list[dict]) -> list[str]:
    scope: dict = {}
    exec(source or SOURCE, scope)  # noqa: S102 - the source is above
    out = []
    for case in cases:
        got = scope["read"](case["text"])
        out.append("asked" if got is None else "right" if got == case["wanted"] else "wrong")
    return out


def cases(*rows: tuple[str, str]) -> list[dict]:
    made = [{"id": str(i), "text": text, "wanted": wanted} for i, (text, wanted) in enumerate(rows)]
    return [{**c, "verdict": v} for c, v in zip(made, bench(None, made), strict=True)]


FINE = [("put cup here", "cup here"), ("move box", "box"), ("please put lamp there", "lamp there"), ("put red cup", "cup"), ("take blue book now", "book")]


def test_finds_every_kind_of_list_and_leaves_documentation_alone() -> None:
    lists = {(x.name, x.kind): x for x in fp.word_lists(SOURCE)}
    assert set(lists) == {("VERBS", "rows"), ("POLITE", "items"), ("COLOURS", "split"), ("SIDES", "keys"), ("WHERE", "bars")}
    assert lists["WHERE", "bars"].words == ("in", "on", "under")
    for words, like, new in (("VERBS", "put", '|drop dropping dropped"'), ("POLITE", "now", ', "drop"}'), ("COLOURS", "red", 'green drop"""'), ("SIDES", "top", '"drop": 3}'),
                             ("WHERE", "in", "under|drop)")):
        changed = next(x for x in lists.values() if x.name == words).add(SOURCE, "drop", like)
        assert changed and new in changed
        ast.parse(changed)
    assert lists["VERBS", "rows"].add(SOURCE, "pick up", "put") is None and lists["COLOURS", "split"].add(SOURCE, "dark red", "red") is None


@pytest.mark.parametrize(("verb", "forms"), [("drop", ("drop", "dropping", "dropped")), ("place", ("place", "placing", "placed")), ("carry", ("carry", "carrying", "carried")),
                                             ("plonk", ("plonk", "plonking", "plonked"))])
def test_forms(verb: str, forms: tuple[str, str, str]) -> None:
    assert fp._forms(verb) == forms


def test_proposes_the_word_in_the_list_that_lacks_it() -> None:
    recorded = cases(*FINE, ("plonk cup here", "cup here"), ("plonk lamp there", "lamp there"), ("plonk book", "book"),
                     ("put purple cup", "cup"), ("take purple book now", "book"), ("move purple box", "box"))
    fixes = fp.propose(SOURCE, recorded, bench)
    assert [f.repaired for f in fixes] == [("8", "9", "10"), ("5", "6", "7")] and not any(f.harmed for f in fixes)
    assert "plonk plonking plonked" in fixes[1].source and '"plonk" is taken as "put"' in fixes[1].words
    diff = fixes[1].diff(SOURCE, "src/x.py")
    assert diff.startswith("diff --git a/src/x.py b/src/x.py\n--- a/src/x.py\n+++ b/src/x.py\n") and diff.count("\n+") == 2


def test_one_failure_is_an_accident_and_harm_stops_a_fix() -> None:
    assert not fp.propose(SOURCE, cases(*FINE, ("plonk cup here", "cup here")), bench)
    # "here" could be left out like a colour, but then a request that is read rightly would lose it
    assert not fp.propose(SOURCE, cases(*FINE, ("put box here", "box"), ("move lamp here", "lamp"), ("take book here", "book")), bench)


def test_a_wrong_comparison_is_turned_round() -> None:
    broken = SOURCE.replace("count > 4", "count >= 4")
    rows = [("put a b", "a b"), ("move a", "a"), ("put a b c", "a b c"), ("move d e f", "d e f"), ("set g h i", "g h i"), ("put a b c d e", "long")]
    made = [{"id": str(i), "text": t, "wanted": w} for i, (t, w) in enumerate(rows)]
    recorded = [{**c, "verdict": v} for c, v in zip(made, bench(broken, made), strict=True)]
    line = next(i for i, x in enumerate(broken.splitlines(), 1) if "count >= 4" in x)
    fixes = fp.propose(broken, recorded, lambda s, c: bench(s or broken, c), lambda some: [{line} for _ in some])
    assert [(f.words, f.repaired) for f in fixes] == [(f"line {line}: count > 4", ("2", "3", "4"))]

"""The model beside the reader is a stand-in here: the tests say what it answers, and look at what the agent then does."""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

import pytest

from solaceo_autonomous import request_reader as rr
from solaceo_autonomous import request_rephraser as rp

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import eval_request_limits as limits

SPACE = {
    "clock": "2026-03-05T09:00:00+00:00",
    "things": {"glossary": {"names": ["the glossary"], "kind": "page"}, "faq": {"names": ["the FAQ page"], "kind": "page"},
               "site": {"names": ["the docs site"], "kind": "site"}},
    "kinds": {"page": ["pages"], "site": []}, "outcomes": {},
    "actions": {"update_glossary": {"verbs": ["update"], "thing": "glossary", "minutes": 30},
                "update_faq": {"verbs": ["update"], "thing": "faq", "minutes": 30},
                "publish_site": {"verbs": ["publish"], "thing": "site", "minutes": 10}},
    "checks": {"links": {"names": ["link check"], "values": ["clean", "broken"], "now": "clean"}},
}
VOCAB = limits.vocabulary(SPACE)
NOW = datetime.fromisoformat(SPACE["clock"])
ODD = "Zork the glossary and the FAQ page"  # nothing the reader's rules know


def answers(**rows: str) -> str:
    return "".join(f"{name}: {rows.get(k, 'none')}\n" for k, name in rp.LAYOUTS[0].items())


def second(**rows: str) -> str:
    return "".join(f"{name}: {rows.get(k, 'none')}\n" for k, name in rp.LAYOUTS[1].items())


def read(text: str, first: str, again: str = "", **options: object) -> tuple[rr.Reading, list[dict]]:
    asked: list[dict] = []

    def ask(what: dict) -> str:
        asked.append(json.loads(json.dumps(what)))
        return again if what["slot"] else first

    stuck = rr.Reading(None, 'I could not work out "zork".')
    return rp.rephraser(ask, **options)(text, VOCAB, stuck, NOW), asked


BOTH = {"do": "update glossary; update faq page"}


def test_two_forms_that_agree_become_a_request() -> None:
    got, asked = read(ODD + ", glossary first.", answers(**BOTH, order="update glossary < update faq page"),
                      second(**BOTH, order="update glossary < update faq page"))
    assert [(s.goal, s.rank) for s in got.request.steps] == [
        (frozenset({("did", "update_glossary")}), 0), (frozenset({("did", "update_faq")}), 1)]
    assert len(asked) == 2 and asked[0]["prompt"] != asked[1]["prompt"]


def test_a_limit_that_only_one_form_has_is_kept() -> None:
    got, _ = read(ODD + ", the glossary by 10:00 and as the first one.", answers(**BOTH, time="update glossary by 10:00"),
                  second(**BOTH, order="update glossary < update faq page", time="update glossary by 10:00"))
    first, last = got.request.steps
    assert first.by.hour == 10 and (first.rank, last.rank) == (0, 1)


@pytest.mark.parametrize(("text", "first", "again"), [
    (ODD, answers(**BOTH), second(do="update glossary")),  # not the same work
    (ODD + " if the link check is clean", answers(**{"if": "link check is clean -> update glossary; update faq page"}),
     second(**{"if": "link check is broken -> update glossary; update faq page"})),
    (ODD + " by 10:00", answers(**BOTH), second(**BOTH)),  # the time is left over
    (ODD + ", but not the docs site", answers(**BOTH), second(**BOTH)),  # a thing is left over
    (ODD + " if the link check is clean", answers(**BOTH), second(**BOTH)),  # a check is left over
    (ODD + ", glossary first", answers(**BOTH), second(**BOTH)),  # a limiting word is left over
    (ODD + " quietly", answers(**BOTH, other="quietly"), second(**BOTH)),  # the form has no place for it
    (ODD + " quietly", answers(**BOTH), second(**BOTH, other="quietly")),
    (ODD + " every Monday", answers(**BOTH), second(**BOTH)),
    (ODD, answers(**BOTH, never="update glossary"), second(**BOTH)),  # wanted and ruled out
    (ODD + " first", answers(**BOTH, order="update glossary < update faq page"), second(**BOTH, order="update faq page < update glossary")),
    (ODD, answers(), second()),
    ("Would it be odd to zork the glossary and the FAQ page?", answers(**BOTH), second(**BOTH)),
    (ODD, "do: update glossary", second(**BOTH)),  # cut off
    (ODD, answers(do="format the disk"), second(**BOTH)),  # not offered here
    (ODD, "", ""),
])
def test_any_doubt_is_a_question(text: str, first: str, again: str) -> None:
    got, _ = read(text, first, again)
    assert got.request is None and got.question.startswith('I could not work out "zork".')


def test_the_same_condition_in_other_words_is_the_same() -> None:
    got, _ = read(ODD + " if the link check is clean", answers(**{"if": "link check is clean -> update glossary; update faq page"}),
                  second(**{"if": "link check is broken -> none | else -> update faq page; update glossary"}))
    assert all(s.when for s in got.request.steps) and not got.request.goal


def test_the_model_is_not_asked_when_the_reader_has_a_real_question() -> None:
    real = rr.Reading(None, "Which box?")
    assert rp.rephraser(lambda what: pytest.fail("asked"))("the box", VOCAB, real, NOW) is real


def test_no_model_and_a_late_model_leave_the_readers_question() -> None:
    def broken(what: dict) -> str:
        raise RuntimeError("out of time")

    stuck = rr.Reading(None, "I could not work out it.")
    assert rp.rephraser(broken)(ODD, VOCAB, stuck, NOW) is stuck
    ticks = iter([0.0, 100.0])
    got, asked = read(ODD, answers(**BOTH), second(**BOTH), clock=lambda: next(ticks))
    assert got.request is None and len(asked) == 1


def test_the_grammar_holds_only_what_the_site_and_the_request_have() -> None:
    _, asked = read("Zork the glossary by 10:00", answers(do="update glossary", time="update glossary by 10:00"),
                    second(do="update glossary", time="update glossary by 10:00"))
    rules = dict(line.split(" ::= ", 1) for line in asked[0]["grammar"].splitlines())
    assert re.findall('"([^"]*)"', rules["w"]) == ["update glossary"] and rules["clock"] == '"10:00"'


def test_without_a_model_nothing_changes() -> None:
    done, result = limits.play(SPACE, ODD)
    assert not done and result.status == "ask"

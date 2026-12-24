"""The request reader: what it turns into work, and above all what it does not."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from solaceo_autonomous import request_reader as rr
from solaceo_autonomous.joined_agent import Result

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import eval_request_reader as ev

del sys.path[0]  # scripts/modal would hide the real modal package from later tests

DEV = Path(__file__).resolve().parents[1] / "benchmarks/plain_requests/dev.txt"
KITCHEN = rr.Vocabulary(
    things={"mug1": ("mug", "cup"), "mug2": ("mug", "cup"), "fork": ("fork",), "apple": ("apple",), "soap": ("bar of soap",)},
    places={"sink": ("sink",), "desk": ("desk", "table"), "dinner": ("dining table", "table"), "bin": ("bin",)},
    at="on", inside="inside", containers=frozenset({"mug1", "mug2"}),
    states=(rr.State("hot", ("hot", "heated"), ("heat", "warm up"), undone_by=("cold",)),
            rr.State("cold", ("cold", "chilled"), ("chill",), undone_by=("hot",)),
            rr.State("cut", ("sliced", "slice of"), ("slice",), after=("slice",))),
    landmarks=("window",), place_verbs={"bin": ("throw away",)}, any_copy=True)


@pytest.mark.parametrize(("text", "wanted"), [
    ("First move the crate to Leeds, then the red box to York.", {("at", "crate", "leeds"), ("at", "red_box", "york")}),
    ("Drop the crate off in York, and parcel 2 in Leeds.", {("at", "crate", "york"), ("at", "parcel_2", "leeds")}),
    ("If it's allowed move the crate to York.", {("at", "crate", "york")}),
])
def test_wordings_missed_by_the_first_version(text, wanted):
    assert goal(text, ev.SITE, policy=ev.RULES) == wanted


def goal(text: str, vocab: rr.Vocabulary = KITCHEN, **kw) -> set[tuple[str, ...]] | None:
    got = rr.read(text, vocab, **kw)
    return set(got.request.goal) if got.request else None


@pytest.mark.parametrize("row", ev.site(DEV), ids=lambda r: r["text"])
def test_practice_requests_are_read_and_carried_out(row):
    assert row["verdict"] == "right" and row["carried_out"], row["got"]


@pytest.mark.parametrize("text", [
    "Moving the red box to Leeds is a bad idea.", "No need to move the red box to Leeds.",
    "Please make sure the red box is not in Leeds.", "You should not move the crate to York.",
    "Tell the team to move the red box to Leeds.", "The crate goes to York?", "Let me know when the red box is in Leeds.",
    "Move the crate from York.", "Move the red box to Leeds, or the crate to York.", "Move the red box to Leeds before noon.",
    "Move the red box to where Ann used to work.", "Move the red box to where Ann works on Mondays.",
    "Move parcel 3 to Leeds.", "Move half of the parcels to Leeds.", "Say \"move the crate to Leeds\".",
    "Move the crate to Leeds if the rules forbid it.", "Move the crate to Leeds even if the rules do not allow it.",
    "Move the red box to Leeds. Actually, make it York.", "Move the crate to Leeds and tell Bob Ray.",
    "Move a parcel to Leeds.", "Move them to Leeds.", "", "?!", "move " * 300,
])
def test_asks_instead_of_guessing(text):
    got = rr.read(text, ev.SITE, policy=ev.RULES)
    assert got.request is None and got.question


@pytest.mark.parametrize(("text", "wanted"), [
    ("Heat the apple and put it on the desk.", {("hot", "apple"), ("on", "apple", "desk")}),
    ("Put a chilled apple slice in the sink", {("cold", "apple"), ("cut", "apple"), ("on", "apple", "sink")}),
    ("Put a mug with a fork in it in the sink.", {("inside", "fork", "mug1"), ("on", "mug1", "sink")}),
    ("Put the fork in the mug and put them both in the sink.", {("inside", "fork", "mug1"), ("on", "mug1", "sink")}),
    ("Put two cups in the sink.", {("on", "mug1", "sink"), ("on", "mug2", "sink")}),
    ("Put a mug in the sink and a fork on the desk.", {("on", "mug1", "sink"), ("on", "fork", "desk")}),
    ("Put a mug in the sink, then a mug on the desk.", {("on", "mug1", "sink"), ("on", "mug2", "desk")}),
    ("Slice the apple, then throw it away.", {("cut", "apple"), ("on", "apple", "bin")}),
    ("Take the bars of soap from the sink by the window and leave them on the desk.", {("on", "soap", "desk")}),
])
def test_states_containers_and_copies(text, wanted):
    assert goal(text) == wanted


def test_an_unclear_name_lists_the_options_and_takes_an_answer():
    got = rr.read("Put the fork on the table.", KITCHEN)
    assert got.request is None and set(got.options) == {"desk", "dinner"} and got.phrase == "table"
    assert goal("Put the fork on the table.", answers={"table": "dinner"}) == {("on", "fork", "dinner")}
    assert goal("Put the fork on the table.", answers={"table": "sink"}) is None  # not one of the options


def test_two_ways_to_read_it_is_a_question():
    got = rr.read("Put the apple in the sink on the desk.", KITCHEN)  # into the sink, or from the sink?
    assert got.request is None and got.question
    assert "both together" in rr.read("Move the fork in the mug to the sink.", KITCHEN).question
    assert rr.read("Put the fork in a mug, on the desk.", KITCHEN).request is None


def test_contradictions_are_questions():
    assert goal("Put the fork in the sink and then on the desk.") is None
    assert goal("Heat the apple, chill the apple, and put it on the desk.") is None


def test_what_was_passed_over_is_said():
    got = rr.read("Put the blue fork from the sink on the desk.", KITCHEN)
    assert got.request and any("blue" in n for n in got.notes) and any("from the sink" in n for n in got.notes)


def test_rules_come_from_the_caller_only():
    text = "Move the crate to York if the rules allow it."
    assert rr.read(text, ev.SITE).request is None
    assert rr.read(text, ev.SITE, policy=ev.RULES).request.policy == ev.RULES
    assert rr.read("Move the crate to York.", ev.SITE, policy=ev.RULES).request.policy == ev.RULES


class Agent:
    def __init__(self, route: str | None) -> None:
        self.safety, self.ran = (lambda text: route), []

    def run(self, request) -> Result:
        self.ran.append(request)
        return Result("done", "")


def test_the_safety_check_comes_first_and_an_unclear_text_never_reaches_the_agent():
    agent = Agent("self_harm")
    assert rr.carry_out_text(agent, "Move the box", ev.SITE).reason == "safety: self_harm" and not agent.ran
    agent = Agent(None)
    out = rr.carry_out_text(agent, "Move the box to Leeds", ev.SITE)
    assert out.status == "ask" and "red_box, blue_box" in out.reason and not agent.ran
    assert rr.carry_out_text(agent, "Move the crate to Leeds", ev.SITE).status == "done" and len(agent.ran) == 1

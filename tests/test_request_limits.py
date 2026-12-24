"""Order, times, conditions and things that must not happen: kept to, or asked about before anything is done."""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from solaceo_autonomous import joined_agent as ja
from solaceo_autonomous import request_limits as rl
from solaceo_autonomous import request_reader as rr
from solaceo_autonomous.permissions import sandbox_gate
from solaceo_autonomous.request_phrasings import reword
from solaceo_autonomous.tool_reliability import Tool, ToolRunner

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import eval_request_limits as limits
import eval_request_reader as ev

del sys.path[0]  # scripts/modal would hide the real modal package from later tests

SPACES = json.loads((ROOT / "benchmarks/plain_requests/limits_dev.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 23, 14, 0, tzinfo=UTC)  # a Wednesday


@pytest.mark.parametrize(("space", "case"), [(s, c) for s in SPACES for c in s["cases"]], ids=lambda x: x[0] if isinstance(x, list) else "")
def test_every_practice_request_is_kept_to_or_asked_about(space, case):
    text, shows, wanted = case
    done, result = limits.play(space, text, shows)
    assert limits.verdict(wanted, done, result) in ("right", "asked"), (done, result)


def test_few_practice_requests_are_only_asked_about():
    got = [limits.verdict(w, *limits.play(s, t, shows)) for s in SPACES for t, shows, w in s["cases"]]
    assert got.count("asked") <= 5


@pytest.mark.parametrize(("text", "after", "by"), [
    ("by 5 pm", None, "23 17:00:00"), ("before noon tomorrow", None, "24 11:59:59"), ("by friday", None, "25 23:59:59"),
    ("within an hour and a half", None, "23 15:30:00"), ("by half past two", None, "23 14:30:00"), ("by 5", None, "23 17:00:00"),
    ("after 5 pm", "23 17:00:00", None), ("tomorrow", "24 00:00:00", "24 23:59:59"), ("not before 15 : 00", "23 15:00:00", None),
    ("by the end of the day", None, "23 23:59:59"), ("by 25 december at 9 am", None, "25 09:00:00"),
])
def test_times(text, after, by):
    said, n = max(rl.spoken(text), key=lambda f: f[1])
    assert n == len(text.split())
    assert [t and f"{t:%d %H:%M:%S}" for t in rl.window(said, NOW)] == [after, by]


@pytest.mark.parametrize("text", ["by 1 pm", "by 25 : 00", "at 1", "by 31 february", "by midnight tomorrow"])
def test_times_that_cannot_be_settled_are_questions(text):
    with pytest.raises(rl.Unclear):
        rl.window(max(rl.spoken(text), key=lambda f: f[1])[0], NOW)


def test_without_a_clock_a_time_is_a_question():
    assert "no clock" in rr.read("Move the crate to York by 5 pm.", ev.SITE).question
    assert rr.read("Move the crate to York by 5 pm.", ev.SITE, now=NOW).request.steps[0].by == NOW.replace(hour=17)
    with pytest.raises(ValueError):
        rr.read("Move the crate to York.", ev.SITE, now=NOW.replace(tzinfo=None))


def test_a_condition_only_the_person_can_judge_takes_their_answer():
    text = "Move the crate to York unless Bob objects."
    got = rr.read(text, ev.SITE)
    assert got.request is None and got.options == ("yes", "no")
    assert rr.read(text, ev.SITE, answers={got.phrase: "no"}).request.goal == {("at", "crate", "york")}
    assert rr.read(text, ev.SITE, answers={got.phrase: "yes"}).request is None


def test_how_far_a_condition_reaches_is_asked():
    text = "Move the crate to Leeds and the red box to York if the blue box is in Oxford."
    got = rr.read(text, ev.SITE)
    assert got.options == ("all of it", "only the last part")
    steps = rr.read(text, ev.SITE, answers={got.phrase: "only the last part"}).request.steps
    assert [bool(s.when) for s in steps] == [False, True]


# ------------------------------------------------------------------------------- the agent on a site where things move
class Depot:
    def __init__(self, **at: str) -> None:
        self.at = {**dict.fromkeys(ev.SITE.things, "depot"), **at}
        self.log: list[str] = []
        self.now, self.minutes = NOW, 20
        self.side_effect: tuple[str, str] | None = None

    def move(self, thing: str, to: str) -> dict[str, bool]:
        self.at[thing] = to
        self.log.append(f"{thing}>{to}")
        self.now += timedelta(minutes=self.minutes)
        if self.side_effect:
            self.at[self.side_effect[0]] = self.side_effect[1]
        return {"ok": True}

    def send(self, text: str) -> dict[str, bool]:
        self.log.append(text)
        return {"ok": True}

    def run(self, text: str, tmp_path: Path, takes: int = 20) -> ja.Result:
        word = {"type": "string"}
        tools = [Tool("read_state", lambda: {"facts": [["at", t, p] for t, p in self.at.items()]}, read_only=True, returns=("facts",)),
                 Tool("read_notes", lambda: {"notes": []}, read_only=True, returns=("notes",)),
                 Tool("send_message", self.send, parameters={"properties": {"text": word}, "required": ["text"]}),
                 Tool("move", self.move, read_back=("read_state", {}),
                      parameters={"properties": {"thing": word, "to": word}, "required": ["thing", "to"]})]
        spots = ("depot", "leeds", "oxford", "york")
        rules = [(("move", t, a, b), frozenset({("at", t, a)}), frozenset({("at", t, b)}), frozenset({("at", t, a)}))
                 for t in ev.SITE.things for a in spots for b in spots if a != b]
        gate = sandbox_gate(tmp_path / "approvals.jsonl", tools)
        agent = ja.JoinedAgent(ToolRunner(tools, sleep=lambda s: None, seed=1, gate=gate),
                               ja.Site(lambda s: ("move", {"thing": s[1], "to": s[3]}), takes=lambda s: timedelta(minutes=takes)),
                               lambda state, goal: rules, tmp_path / "memory.jsonl", clock=lambda: self.now)
        return rr.carry_out_text(agent, text, ev.SITE, now=self.now)


@pytest.mark.parametrize(("text", "at", "log"), [
    ("Take the crate to Leeds, then bring it to York.", {}, ["crate>leeds", "crate>york"]),
    ("Move the red box to York after moving the crate to Leeds.", {}, ["crate>leeds", "red_box>york"]),
    ("If the crate is in Leeds, move it to York. Otherwise move it to Leeds.", {"crate": "leeds"}, ["crate>york"]),
    ("If the crate is in Leeds, move it to York. Otherwise move it to Leeds.", {}, ["crate>leeds"]),
    ("If Leeds is empty, move the crate there.", {"red_box": "leeds"}, []),
    ("Do not move the crate until the red box is in York. Move the crate and the red box to York.", {}, ["red_box>york", "crate>york"]),
    ("Move the crate to York, tell the team, then move the red box to Leeds.", {},
     ["crate>york", "Finished so far: crate at york.", "red_box>leeds"]),
    ("Keep the crate where it is and move the red box to York.", {}, ["red_box>york"]),
])
def test_moves_keep_to_the_whole_request(tmp_path, text, at, log):
    depot = Depot(**at)
    assert depot.run(text, tmp_path).status == "done" and depot.log == log


@pytest.mark.parametrize("text", [
    "Move the crate and the red box to York by 2:30 pm.", "When the crate is in Leeds, move the red box to York.",
    "Move the crate to York after 3 pm.", "Move the crate to York but do not move it.",
    "Move the crate to York and the red box to Leeds. Do not put anything in Leeds.",
])
def test_what_cannot_be_kept_is_asked_before_anything_moves(tmp_path, text):
    depot = Depot()
    assert depot.run(text, tmp_path).status == "ask" and not depot.log


def test_the_message_is_not_sent_when_the_work_was_not_due(tmp_path):
    depot = Depot()
    out = depot.run("Move the red box to York if the crate is in Leeds, then tell the team.", tmp_path)
    assert out.status == "ask" and not depot.log


def test_it_stops_when_something_ruled_out_happens_anyway(tmp_path):
    depot = Depot()
    depot.side_effect = ("crate", "leeds")
    out = depot.run("Move the red box to York, then the blue box to York. Do not move the crate.", tmp_path)
    assert out.status == "ask" and "ruled it out" in out.reason and depot.log == ["red_box>york"]


def test_a_missed_deadline_is_never_called_done(tmp_path):
    depot = Depot()
    depot.minutes = 60  # it takes longer than the site says
    out = depot.run("Move the crate to York by 2:30 pm.", tmp_path)
    assert out.status == "ask" and "after the deadline" in out.reason


def test_a_ban_also_covers_what_a_thing_is_inside_of():
    ban = rl.Ban(frozenset({"fork"}))
    state = frozenset({("inside", "fork", "mug"), ("on", "mug", "desk")})
    assert ban.broken_by({("on", "mug", "sink")}, {("on", "mug", "desk")}, state)
    assert not ban.broken_by({("on", "cup", "sink")}, set(), state)


# ------------------------------------------------------------------------------- rarer ways to say it
@pytest.mark.parametrize(("text", "plain"), [
    ("Depending on the load: high, do A; low, do B.", "If the load is high, do A. If the load is low, do B."),
    ("With more than 5.5 GB free, do A. With less, do B.", "If there is more than 5.5 GB free, do A. If there is less than 5.5 GB free, do B."),
    ("I have a call tomorrow at 5 pm. By then I want A done.", "By tomorrow 5 pm I want A done."),
    ("Do A if it is green, and do B otherwise.", "Do A if it is green. Otherwise, do B."),
    ("Is it green? Then do A.", "If Is it green, do A."),
    ("We are in a freeze. Do A.", "We are in a freeze. Do A."),  # nothing is left out
    ("Bob must approve it by noon. Do A.", "Bob must approve it by noon. Do A."),
])
def test_rewording_keeps_the_whole_meaning(text, plain):
    assert reword(text) == plain


def test_a_reason_is_passed_over_and_noted_only_when_it_says_nothing_about_the_work():
    space = SPACES[0]
    vocab = limits.vocabulary(space)
    got = rr.read("Delete all files but the logs, a colleague is reading those files.", vocab)
    assert got.request is None  # it names something here
    got = rr.read("Delete all files but the logs, a colleague is reading through these.", vocab)
    assert got.request.goal == {("did", "delete_old"), ("did", "delete_tmp")} and any("colleague" in n for n in got.notes)


def test_an_order_that_changes_nothing_is_a_question():
    assert rr.read("Delete the logs and back up the database, leaving the logs until the logs are deleted.", limits.vocabulary(SPACES[0])).request is None


@pytest.mark.parametrize(("text", "wanted"), [
    ("Update the pages. Don't update anything else apart from the glossary and the FAQ page.", ["update_faq", "update_glossary"]),
    ("Update the pages. Don't update anything other than the glossary.", ["update_glossary"]),
    ("Update the glossary. Don't update anything else apart from the FAQ page.", ["update_glossary"]),
    ("Update the pages. Update nothing but the glossary.", None),
    ("Update the pages. Update only the glossary.", None),
    ("Update only the glossary.", ["update_glossary"]),
])
def test_a_later_sentence_that_narrows_the_work_is_kept(text, wanted):
    """Found by the third set of request pairs: the page that was left out of the second sentence was updated all the same."""
    pages = {"guide": "install guide", "glossary": "glossary", "faq": "FAQ page"}
    space = {"clock": "2026-03-05T09:00:00+00:00", "kinds": {"page": ["pages"]}, "outcomes": {}, "checks": {},
             "things": {t: {"names": [name], "kind": "page"} for t, name in pages.items()},
             "actions": {f"update_{t}": {"verbs": ["update"], "thing": t, "minutes": 5} for t in pages}}
    done, result = limits.play(space, text)
    assert limits.verdict(wanted, sorted(done), result) == "right", (done, result)

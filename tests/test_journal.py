"""An agent that is killed at any moment and started again: nothing is lost, and nothing is done twice."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from solaceo_autonomous import joined_agent as ja
from solaceo_autonomous.journal import Journal, JournalError
from solaceo_autonomous.permissions import ApprovalBook, Gate, sandbox_gate
from solaceo_autonomous.request_limits import Check, Step, When
from solaceo_autonomous.tool_reliability import Tool, ToolRunner

WORD = {"type": "string"}
PLACES = ("depot", "leeds", "york")


def at(thing: str, place: str) -> frozenset[ja.Atom]:
    return frozenset({("at", thing, place)})


class Killed(BaseException):
    """Stands for the end of the process: nothing in the agent may catch it."""


class World:
    """Outlives the agent. ``kill_at`` counts the moments at which a process could die."""

    def __init__(self, folder: Path, *, outbox: bool = True) -> None:
        folder.mkdir(exist_ok=True)
        self.folder, self.at, self.log, self.outbox = folder, {"crate": "depot", "box": "depot"}, [], outbox
        self.moment, self.kill_at = 0, 0

    def tick(self) -> None:
        self.moment += 1
        if self.moment == self.kill_at:
            raise Killed

    def move(self, thing: str, frm: str, to: str) -> dict[str, bool]:
        self.tick()
        assert self.at[thing] == frm
        self.at[thing] = to
        self.log.append(f"{thing}>{to}")
        self.tick()
        return {"ok": True}

    def send(self, text: str) -> dict[str, bool]:
        self.tick()
        self.log.append(text)
        self.tick()
        return {"ok": True}

    def run(self, request: ja.Request) -> ja.Result:
        def sent(before: Any, after: Any, args: Any) -> bool:
            return after["sent"].count(args["text"]) > before["sent"].count(args["text"])

        tools = [Tool("read_state", lambda: {"facts": [["at", t, p] for t, p in self.at.items()]}, read_only=True),
                 Tool("read_notes", lambda: {"notes": []}, read_only=True),
                 Tool("outbox", lambda: {"sent": list(self.log)}, read_only=True),
                 Tool("send_message", self.send, parameters={"properties": {"text": WORD}, "required": ["text"]},
                      **({"read_back": ("outbox", {}), "applied": sent} if self.outbox else {})),
                 Tool("move", self.move, parameters={"properties": dict.fromkeys(("thing", "frm", "to"), WORD)})]
        rules = [(("move", t, a, b), at(t, a), at(t, b), at(t, a)) for t in self.at for a in PLACES for b in PLACES if a != b]
        book = self.folder / "approvals.jsonl"
        gate = Gate(book, "sandbox") if book.exists() else sandbox_gate(book, tools)
        with Journal(self.folder / "journal.jsonl") as journal:
            write = journal._write

            def watched(**event: Any) -> None:
                self.tick()
                write(**event)
                self.tick()
            journal._write = watched  # type: ignore[method-assign]
            runner = ToolRunner(tools, sleep=lambda s: None, seed=1, gate=gate, journal=journal)
            site = ja.Site(lambda s: ("move", {"thing": s[1], "frm": s[2], "to": s[3]}))
            return ja.JoinedAgent(runner, site, lambda state, goal: rules, self.folder / "memory.jsonl").run(request)


SIMPLE = ja.Request("Move both.", at("crate", "york") | at("box", "leeds"), message="finished")
THERE_AND_BACK = ja.Request("Out, tell, back, tell.", at("crate", "depot"), steps=(
    Step(at("crate", "leeds"), rank=0), Step(message="note", rank=1),
    Step(at("crate", "depot"), rank=2, ends=at("crate", "leeds")), Step(message="note", rank=3),
    Step(at("box", "york"), rank=4, when=(When((Check(("at", "crate", "depot")),), key=1),)),
    Step(at("box", "leeds"), rank=4, when=(When((Check(("at", "crate", "depot")),), holds=False, key=1),))))
EXPECTED = {SIMPLE.text: ["box>leeds", "crate>york", "finished"],
            THERE_AND_BACK.text: ["box>york", "crate>depot", "crate>leeds", "note", "note"]}


@pytest.mark.parametrize("request_", [SIMPLE, THERE_AND_BACK], ids=["simple", "steps"])
def test_killed_at_every_single_moment_and_resumed(tmp_path, request_):
    whole = World(tmp_path / "whole")
    assert whole.run(request_).status == "done" and sorted(whole.log) == EXPECTED[request_.text]
    assert whole.moment > 20
    for k in range(1, whole.moment + 1):
        world = World(tmp_path / str(k))
        world.kill_at = k
        with pytest.raises(Killed):
            world.run(request_)
        world.kill_at = 0
        out = world.run(request_)
        assert out.status == "done", (k, out)
        assert sorted(world.log) == EXPECTED[request_.text], k


def test_killed_twice(tmp_path):
    for first in range(2, 30, 3):
        for second in range(1, 12, 2):
            world = World(tmp_path / f"{first}-{second}")
            for gap in (first, second):
                world.kill_at = world.moment + gap
                with pytest.raises(Killed):
                    world.run(THERE_AND_BACK)
            world.kill_at = 0
            assert world.run(THERE_AND_BACK).status == "done"
            assert sorted(world.log) == EXPECTED[THERE_AND_BACK.text]


def test_a_message_that_cannot_be_looked_up_is_never_risked_twice(tmp_path):
    whole = World(tmp_path / "whole", outbox=False)
    whole.run(SIMPLE)
    asked = 0
    for k in range(1, whole.moment + 1):
        world = World(tmp_path / str(k), outbox=False)
        world.kill_at = k
        with pytest.raises(Killed):
            world.run(SIMPLE)
        world.kill_at = 0
        out = world.run(SIMPLE)
        assert Counter(world.log)["finished"] <= 1 and out.status in ("done", "ask")
        assert out.status == "ask" or "finished" in world.log
        asked += out.status == "ask"
    assert asked


def test_finished_work_is_not_done_again(tmp_path):
    world = World(tmp_path)
    assert world.run(THERE_AND_BACK).status == "done"
    before = list(world.log)
    assert world.run(THERE_AND_BACK).status == "done" and world.log == before


def test_a_change_nobody_explains_while_it_was_down_stops_it_until_a_person_resumes(tmp_path):
    world = World(tmp_path)
    world.kill_at = 14
    with pytest.raises(Killed):
        world.run(SIMPLE)
    world.kill_at, moves = 0, len(world.log)
    world.at["box"] = "york"
    out = world.run(SIMPLE)
    assert out.status == "ask" and "no step of mine explains" in out.reason and len(world.log) == moves
    assert world.run(SIMPLE).status == "ask"
    ApprovalBook(tmp_path / "approvals.jsonl").resume("ana")
    assert world.run(SIMPLE).status == "done" and world.at == {"crate": "york", "box": "leeds"}


def test_an_approval_revoked_while_it_was_down_counts(tmp_path):
    world = World(tmp_path)
    world.kill_at = 8
    with pytest.raises(Killed):
        world.run(SIMPLE)
    ApprovalBook(tmp_path / "approvals.jsonl").revoke("sandbox-move")
    world.kill_at, before = 0, list(world.log)
    assert world.run(SIMPLE).status == "ask" and world.log == before


def test_a_journal_is_for_one_request_and_one_process_and_must_be_readable(tmp_path):
    world = World(tmp_path)
    world.run(SIMPLE)
    out = world.run(THERE_AND_BACK)
    assert out.status == "ask" and "another request" in out.reason
    path = tmp_path / "journal.jsonl"
    with Journal(path), pytest.raises(JournalError, match="in use"):
        Journal(path)
    path.write_text("nonsense\n" + path.read_text())
    with pytest.raises(JournalError, match="cannot be read"):
        Journal(path)


def test_a_half_written_last_line_is_dropped(tmp_path):
    path = tmp_path / "j.jsonl"
    with Journal(path) as journal:
        journal.sending("a", None)
    with path.open("a") as out:
        out.write('{"event": "settl')
    with Journal(path) as journal:
        assert journal.open == {"a": None}
        journal.settled("a", "done")
    with Journal(path) as journal:
        assert not journal.open and journal.done["a"] == 1


@pytest.mark.parametrize("shown_later", [False, True])
def test_a_record_that_a_broken_list_hides_is_not_made_twice(tmp_path, shown_later):
    """The tool says it worked and the list does not show it. Neither the agent nor a new run may send it again."""
    made: list[str] = []
    shows = [False]

    def run() -> ja.Result:
        def facts() -> list[list[str]]:
            return [["there", "record"]] if made and shows[0] else []
        tools = [Tool("read_state", lambda: {"facts": facts()}, read_only=True), Tool("read_notes", lambda: {"notes": []}, read_only=True),
                 Tool("send_message", lambda text: {"ok": True}),
                 Tool("add", lambda: made.append("record") or {"ok": True}, read_back=("read_state", {}),
                      applied=lambda before, after, args: ["there", "record"] in after["facts"])]
        book = tmp_path / "approvals.jsonl"
        gate = Gate(book, "sandbox") if book.exists() else sandbox_gate(book, tools)
        with Journal(tmp_path / "journal.jsonl") as journal:
            agent = ja.JoinedAgent(ToolRunner(tools, sleep=lambda s: None, gate=gate, journal=journal), ja.Site(lambda s: ("add", {})),
                                   lambda state, goal: [(("add",), frozenset(), goal, frozenset())], tmp_path / "memory.jsonl")
            return agent.run(ja.Request("Add it.", frozenset({("there", "record")})))

    first = run()
    assert first.status == "ask" and "cannot tell whether it happened" in " ".join(first.trace) and made == ["record"]
    shows[0] = shown_later
    assert run().status == ("done" if shown_later else "ask") and made == ["record"]

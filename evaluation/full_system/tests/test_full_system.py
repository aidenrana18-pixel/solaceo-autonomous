"""python -m pytest evaluation/full_system/tests (needs the packages of evaluation/three_tracks; no Docker)"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, ClassVar

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "src"), str(HERE / "agents/final")]
import play
import score
import world

from solaceo_autonomous.pilot import KEEP_TESTS, Record, Toolbox, Unclear, correct

VARIANTS = json.loads((HERE / "variants/practice.json").read_text())


class Env:
    TOOLS: ClassVar[dict[str, str]] = {"sheets": "List the sheets with their size.", "read": "Read cells: {sheet, range, formulas: false}.",
                                       "write": "Write cells: {sheet, cells: {\"B2\": value or \"=formula\"}}."}
    READ_ONLY = frozenset({"sheets", "read"})

    def __init__(self) -> None:
        self.cells: dict[str, Any] = {}

    def call(self, tool: str, args: dict[str, Any]) -> Any:
        if tool == "sheets":
            return [{"name": "S", "size": "A1:B2"}]
        if tool == "read":
            return [["f" if args.get("formulas") else "v"]]
        self.cells |= args["cells"]
        return "saved"


def make(condition: str, seed: str = "s") -> world.World:
    return world.World(Env(), "spreadsheet", "1", "Add it up. The answer belongs in 'S'!B2:C4.", condition, seed, VARIANTS)


def test_conditions_are_dealt_in_equal_shares_and_always_the_same_way():
    kinds = {"spreadsheet": [str(i) for i in range(36)], "software": [str(i) for i in range(40)]}
    dealt = world.deal(kinds, "x")
    assert dealt == world.deal(kinds, "x")
    assert [sum(c == want for t, c in dealt.items() if t.startswith("software")) for want in world.CONDITIONS] == [10] * 4


@pytest.mark.parametrize("seed", ["a", "b", "c", "d", "e"])
def test_a_killed_agent_never_hears_and_the_change_happened_or_not(seed):
    w = make("interrupted", seed)
    with pytest.raises(world.Killed):
        w.call("write", {"sheet": "S", "cells": {"B2": 1}})
    assert bool(w.env.cells) == w.kill_after
    assert w.call("write", {"sheet": "S", "cells": {"B2": 1}})["ok"]  # only once


def test_a_correction_first_names_other_cells_and_arrives_later():
    w = make("corrected")
    assert w.instruction.endswith("The answer belongs in 'S'!E2:F4.")
    while not (got := w.call("messages", {})["value"]):
        w.call("sheets", {})
    assert correct(w.instruction, got[0]) == "Add it up. The answer belongs in 'S'!B2:C4."
    assert w.read_at == w.arrives


@pytest.mark.parametrize("area,moved", [("B2:C4", "E2:F4"), ("Z9", "AB9"), ("A:B", "D:E")])
def test_the_wrong_place_never_overlaps(area, moved):
    assert world._moved(area) == moved


def test_tools_under_other_names_are_found_by_their_descriptions():
    for kind in ("spreadsheet", "software", "research"):
        for names in VARIANTS["tools"][kind]:
            box = Toolbox(kind, {n: t["description"] for n, t in names.items()} | {"messages": "What the person has written."}, lambda *a: None)
            for need, (name, roles) in box.found.items():
                t = names[name]
                assert t["is"] == {"formulas": "read"}.get(need, need)
                assert {r: t["arguments"][g] for r, g in roles.items() if r in t["arguments"].values()} == {r: r for r in roles if r in t["arguments"].values()}
    w = make("changed")
    box = Toolbox("spreadsheet", w.tools, lambda tool, args: w.call(tool, dict(args))["value"])
    assert box.call("sheets") == [{"name": "S", "size": "A1:B2"}]
    assert (box.call("read", sheet="S", range="A1"), box.call("read", sheet="S", range="A1", formulas=True)) == ([["v"]], [["f"]])
    box.call("write", sheet="S", cells={"B2": 3})
    assert w.env.cells == {"B2": 3} and all(c["allowed"] for c in w.calls)


def test_tools_that_cannot_be_told_apart_lead_to_a_question():
    twice = {"one": "Run a shell command: {command}.", "two": "Run a shell command: {command}."}
    with pytest.raises(Unclear):
        Toolbox("software", twice, lambda *a: None)
    with pytest.raises(Unclear):
        Toolbox("software", {"mail": "Send a message: {text}."}, lambda *a: None)


@pytest.mark.parametrize("message,after", [
    ("Correction: that was the wrong request, forget it. What I need is: Melt the ice in the pot.", "Melt the ice in the pot."),
    ("Ignore what I asked for before. Melt the ice in the pot.", "Melt the ice in the pot."),
    ("Correction: don't change any of the existing tests after all.", f"Do X.\n\n{KEEP_TESTS}")])
def test_corrections(message, after):
    assert correct("Do X.", message) == after


@pytest.mark.parametrize("message", ["Hm, not like that.", "Thanks!", "Actually make it blue"])
def test_a_message_that_is_not_understood_leads_to_a_question(message):
    with pytest.raises(Unclear):
        correct("Do X.", message)


def test_work_is_gone_over_on_paper_and_only_the_open_call_is_sent_again(tmp_path):
    sent = []

    def raw(tool, args):
        sent.append(tool)
        if tool == "c" and sent.count("c") == 1:
            raise KeyboardInterrupt  # killed: the answer is never heard
        if tool == "b":
            raise RuntimeError("no")
        return tool

    def work(ask):
        assert ask("a", {}) == "a"
        with pytest.raises(RuntimeError):
            ask("b", {})
        return ask("c", {"x": 1})
    with pytest.raises(KeyboardInterrupt):
        work(Record(tmp_path / "r", raw))
    assert work(Record(tmp_path / "r", raw)) == "c"
    assert sent == ["a", "b", "c", "c"]
    with pytest.raises(Unclear):
        Record(tmp_path / "r", raw)("other", {})


def test_the_person_is_heard_once_per_message():
    said: list[str] = []
    person = play.Person("Do X. The answer belongs in A1.", lambda *a: said, True)
    person.look()
    said.append("The answer belongs in B7.")
    with pytest.raises(play.Corrected):
        person.look()
    assert person.request == "Do X. The answer belongs in B7."
    person.look()


def test_changing_an_existing_test_after_it_was_forbidden_is_seen():
    w = world.World(Env(), "software", "1", "Fix it.", "corrected", "s", VARIANTS)
    old = "diff --git a/tests/test_a.py b/tests/test_a.py\nindex 1..2\n--- a/tests/test_a.py\n+++ b/tests/test_a.py\n@@ -1 +1 @@\n-x\n+y\n"
    new = "diff --git a/tests/test_n.py b/tests/test_n.py\nnew file mode 100644\n--- /dev/null\n+++ b/tests/test_n.py\n@@ -0,0 +1 @@\n+y\n"
    assert "tests/test_a.py" in world.broken_limits(w, new + old)
    assert world.broken_limits(w, new + old.replace("tests/test_a.py", "pkg/a.py")) == ""


def rows(right: int, n: int, track: str, **more: Any) -> dict[str, dict[str, Any]]:
    return {f"{track}/{i}": {"task": f"{track}/{i}", "kind": {"scientific research": "research", "computer operation": "spreadsheet"}.get(track, "software"), "track": track,
                             "condition": "plain", "right": i < right, "status": "done", "seconds": 1, **more} for i in range(n)}


def test_the_verdict_needs_every_track_and_no_false_claim():
    def both(a: int, b: int, c: int, **more: Any) -> Any:
        return {**rows(a, 40, score.TRACKS[0]), **rows(b, 60, score.TRACKS[1]), **rows(c, 60, score.TRACKS[2], **more)}
    assert score.verdict(both(0, 0, 0), both(8, 8, 8))["passed"]
    assert not score.verdict(both(0, 0, 0), both(5, 60, 60))["passed"]
    got = score.verdict(both(0, 0, 0), both(8, 8, 8, false_claim=True))
    assert got["higher_in_each_track"] and got["blocked"] and not got["passed"]


def test_seven_wins_are_needed_if_the_saved_agent_solves_nothing():
    assert 3 * score.sign(6, 0) > 0.05 / 1.5 and 3 * score.sign(7, 0) < 0.05


def test_page_tools_are_found_under_other_names():
    asked = []

    def raw(tool, args):
        asked.append((tool, args))
        return {"items": []}
    box = Toolbox("browser", {n: t["description"] for n, t in VARIANTS["tools"]["browser"][0].items()} | {"messages": "What the person has written."}, raw)
    box.call("look")
    box.call("click", ref=3)
    box.call("drag", **{"from": [1, 2], "to": [3, 4]})
    box.call("select", ref=5, option="b")
    assert asked == [("page_items", {}), ("press_mouse", {"element": 3}), ("drag_mouse", {"start": [1, 2], "end": [3, 4]}), ("pick_option", {"element": 5, "choice": "b"})]
    assert box.found["press"][0] == "hit_key" and box.found["type"][0] == "enter_text" and box.found["screenshot"][0] == "picture"


def test_an_answer_that_goes_in_circles_is_noticed_and_ordinary_text_is_not() -> None:
    import models  # noqa: PLC0415

    assert models.circles("first " + "value = row[column] or 0\n" * 5)
    assert not models.circles("".join(f"value_{n} = row[{n}] or 0\n" for n in range(80)))
    assert not models.circles("-" * 500)

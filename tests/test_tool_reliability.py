"""One tool call: argument repair, spotting disguised errors, and never repeating a write that may have landed."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from solaceo_autonomous.permissions import sandbox_gate
from solaceo_autonomous.tool_reliability import (
    Tool,
    ToolRunner,
    check_call,
    describe,
    find_error,
    shortlist,
)

NOTE = {"type": "dict", "properties": {"text": {"type": "string"}}, "required": ["text"]}


def approved(tools):
    """Everything on these made-up sites is approved; what happens without that is in test_permissions.py."""
    return sandbox_gate(Path(tempfile.mkdtemp()) / "approvals.jsonl", tools)


class Box:
    """A list of notes whose write tool answers from a script: an exception, a value, or (applies, answer)."""

    def __init__(self, *script, read_fails=0):
        self.notes, self.script, self.sent, self.read_fails, self.waits = [], list(script), 0, read_fails, []

    def read(self):
        if self.read_fails:
            self.read_fails -= 1
            raise ConnectionError("reset")
        return {"notes": list(self.notes)}

    def write(self, text):
        self.sent += 1
        applies, answer = self.script.pop(0) if self.script else (True, {"ok": True})
        if applies:
            self.notes.append(text)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def runner(self, *, watched=True, **kw):
        read = Tool("read", self.read, read_only=True)
        write = Tool("write", self.write, parameters=NOTE, read_back=("read", {}) if watched else None, **kw)
        return ToolRunner([read, write], sleep=self.waits.append, seed=1, gate=approved([write]))


LOST = TimeoutError("timed out")


@pytest.mark.parametrize("script, sent, status", [
    ([], 1, "done"),
    ([(True, LOST)], 1, "done"),  # it landed: not repeated
    ([(False, LOST)], 2, "done"),  # it did not: repeated once
    ([(False, {"ok": True})], 1, "unknown"),  # said ok, yet the state does not show it: a second one could be a double
    ([(False, {"ok": True, "result": {"error": "busy, try again"}})], 2, "done"),
    ([(True, RuntimeError("503 unavailable"))], 1, "done"),  # "refused", yet the state shows it
    ([(False, ValueError("403 forbidden"))], 1, "failed"),
    ([(True, ValueError("receipt printer broke"))], 1, "unknown"),  # an error, but something changed
    ([(False, LOST)] * 9, 4, "failed"),
])
def test_a_watched_write_lands_exactly_once_or_says_so(script, sent, status):
    box = Box(*script)
    outcome = box.runner().run("write", {"text": "a"})
    assert (box.sent, outcome.status, outcome.attempts) == (sent, status, sent)
    assert len(box.notes) == (script != [(False, {"ok": True})] and status != "failed")


def test_a_write_that_the_state_does_not_show_is_not_repeated_unless_that_is_harmless():
    box = Box((False, {"ok": True}))
    runner = box.runner()
    assert runner.run("write", {"text": "a"}).disputed
    again = runner.run("write", {"text": "a"}, confirmed_undone=True)
    assert (again.status, again.disputed, box.sent) == ("unknown", True, 1)
    box = Box((False, {"ok": True}))
    assert box.runner(idempotent=True).run("write", {"text": "a"}).status == "done" and box.sent == 2


def test_an_unwatched_write_is_not_repeated_after_a_lost_answer():
    box = Box((True, LOST))
    runner = box.runner(watched=False)
    assert runner.run("write", {"text": "a"}).status == "unknown"
    again = runner.run("write", {"text": "a"})
    assert (again.status, again.attempts, box.sent) == ("unknown", 0, 1)
    assert runner.run("write", {"text": "a"}, confirmed_undone=True).status == "done"


def test_an_unwatched_write_is_repeated_when_it_was_refused_or_is_idempotent():
    box = Box((False, RuntimeError("429 too many requests")))
    assert box.runner(watched=False).run("write", {"text": "a"}).attempts == 2
    box = Box((False, LOST))
    assert box.runner(watched=False, idempotent=True).run("write", {"text": "a"}).status == "done"
    box = Box(*[(False, LOST)] * 4)
    assert box.runner(watched=False, idempotent=True).run("write", {"text": "a"}).status == "unknown"


def test_an_unreadable_state_leaves_a_lost_write_unknown():
    box = Box((True, LOST))
    runner = box.runner()
    write = runner.tools["write"].run
    object.__setattr__(runner.tools["write"], "run", lambda text: (setattr(box, "read_fails", 9), write(text=text))[1])
    assert runner.run("write", {"text": "a"}).status == "unknown"
    assert box.sent == 1


def test_setting_a_value_it_already_has_is_done():
    state = {"level": 5}
    tools = [Tool("get", lambda: dict(state), read_only=True),
             Tool("set", lambda level: state.update(level=level) or {"ok": True}, idempotent=True, read_back=("get", {}),
                  parameters={"properties": {"level": {"type": "integer"}}})]
    assert ToolRunner(tools, sleep=lambda s: None, gate=approved(tools)).run("set", {"level": "5"}).status == "done"


def test_applied_decides_when_other_things_change_too():
    ticks = iter(range(99))
    sent = []
    tools = [Tool("get", lambda: {"tick": next(ticks), "sent": list(sent)}, read_only=True),
             Tool("send", lambda to: {"ok": True}, parameters={"properties": {"to": {"type": "string"}}},
                  read_back=("get", {}), applied=lambda before, after, args: args["to"] in after["sent"])]
    outcome = ToolRunner(tools, sleep=lambda s: None, gate=approved(tools)).run("send", {"to": "ana"})
    assert (outcome.status, outcome.disputed) == ("unknown", True)


def test_a_permanent_failure_is_not_sent_again_until_something_changes():
    box = Box((False, ValueError("locked")))
    runner = box.runner()
    runner.run("write", {"text": "a"})
    assert "already failed" in runner.run("write", {"text": "a"}).reason
    assert box.sent == 1
    assert runner.run("write", {"text": "a"}).vague  # still no proof when the refusal is repeated from memory
    runner.run("write", {"text": "b"})
    assert runner.run("write", {"text": "a"}).status == "done"


def test_waits_follow_retry_after_and_stop_at_the_limit():
    box = Box((False, {"error": "rate limit", "retry_after": 7}))
    box.runner().run("write", {"text": "a"})
    assert box.waits == [7.0]
    calls = []
    slow = Tool("slow", lambda: calls.append(1) or {"error": "busy", "retry_after": 20}, read_only=True)
    outcome = ToolRunner([slow], sleep=lambda s: None).run("slow", {})
    assert (outcome.status, outcome.retryable, len(calls)) == ("failed", True, 2)


def test_tools_must_fit_together():
    write = Tool("write", print, read_back=("read", {}))
    with pytest.raises(ValueError, match="read_back"):
        ToolRunner([write])
    with pytest.raises(ValueError, match="unique"):
        ToolRunner([Tool("a", print), Tool("a", print)])
    with pytest.raises(ValueError, match="max_attempts"):
        ToolRunner([], max_attempts=0)


SCHEMA = {"type": "dict", "required": ["user_id"], "properties": {
    "user_id": {"type": "string"}, "count": {"type": "integer", "minimum": 1, "maximum": 9},
    "ratio": {"type": "float"}, "urgent": {"type": "boolean"}, "size": {"type": "string", "enum": ["extra-large", "small"]},
    "ids": {"type": "array", "items": {"type": "integer"}}, "other": {}}}
TOOLS = {"get_user": Tool("get_user", print, parameters=SCHEMA)}


def test_slips_with_one_meaning_are_repaired():
    name, args, repairs, problems = check_call("GetUser", {
        "userId": "7", "count": "3", "ratio": "1.5", "urgent": "True", "size": "Extra Large", "ids": ["1", 2.0],
        "other": None}, TOOLS)
    assert (name, problems) == ("get_user", [])
    assert args == {"user_id": "7", "count": 3, "ratio": 1.5, "urgent": True, "size": "extra-large", "ids": [1, 2]}
    assert len(repairs) == 7


@pytest.mark.parametrize("name, args, problem", [
    ("drop_user", {}, "no tool"), ("get_user", ["x"], "JSON object"), ("get_user", {}, "missing"),
    ("get_user", {"user_id": 7}, "should be string"), ("get_user", {"user_id": "7", "colour": 1}, "unknown"),
    ("get_user", {"user_id": "7", "count": 10}, "outside"), ("get_user", {"user_id": "7", "size": "big"}, "one of"),
    ("get_user", {"user_id": "7", "count": True}, "should be integer"),
    ("get_user", {"user_id": "7", "ids": ["x"]}, "should be array"),
])
def test_anything_less_certain_is_sent_back(name, args, problem):
    assert problem in check_call(name, args, TOOLS)[3][0]
    outcome = ToolRunner(list(TOOLS.values())).run(name, args)
    assert (outcome.status, outcome.attempts, outcome.retryable) == ("failed", 0, False)


READ, WRITE = Tool("r", print, read_only=True), Tool("w", print)


@pytest.mark.parametrize("result, tool, kind", [
    ({"error": {"code": 503, "message": "x"}}, READ, "refused"), ({"ok": False}, READ, "vague"),
    ({"status": 404, "message": "no"}, READ, "permanent"), ({"status_code": 504}, WRITE, "unsure"),
    ({"status": "error", "retryable": True}, READ, "refused"), ({"error": "busy", "retryable": False}, READ, "permanent"),
    ('{"error": "try again"}', READ, "refused"), ("Error: no such file", READ, "permanent"),
    ({"status": "failed", "id": 3}, WRITE, "vague"),
    ({"error": "An unknown error occurred"}, WRITE, "vague"), ({"status": 409, "message": "not found"}, WRITE, "vague"),
    ({"error": "it broke", "retryable": False}, WRITE, "permanent"), ("Error: permission denied", READ, "permanent"),
])
def test_errors_are_found_wherever_they_hide(result, tool, kind):
    assert find_error(result, tool)[0] == kind


@pytest.mark.parametrize("result", [
    {"id": 7, "status": "failed"}, {"log": "error: disk full"}, {"errors": []}, {"error": None, "rows": 0},
    {"code": 451, "book": "Fahrenheit"}, "Errors were common in 1999", "", None, 0, [], "{not json", {"data": {"n": 1}},
])
def test_ordinary_results_are_not_called_errors(result):
    assert find_error(result, READ) is None


def test_declared_result_keys_are_required():
    price = Tool("p", print, returns=("price",), read_only=True)
    assert find_error({"price": 0}, price) is None
    assert find_error({"data": {"price": 3}}, price) is None
    assert find_error({"cost": 3}, price)[0] == "refused"
    assert find_error(None, Tool("w", print, returns=("id",)))[0] == "unsure"


def test_shortlist_learns_words_from_past_requests():
    tools = {f"tool{i}": f"does thing {i}" for i in range(30)} | {"SkyFinder": "Aviation itinerary search"}
    assert "SkyFinder" not in shortlist("cheap flights to Rome", tools, limit=5)
    assert shortlist("cheap flights to Rome", tools, {"SkyFinder": ["book a flight home"]}, limit=5)[0] == "SkyFinder"
    assert shortlist("sky", tools)[0] == "SkyFinder"
    assert shortlist("x", {"b": "", "a": ""}) == ["b", "a"]


def test_the_verdict_comes_first():
    box = Box((True, LOST), (False, ValueError("no")))
    runner = box.runner()
    assert describe(runner.run("write", {"text": "a"})).startswith("DONE")
    assert describe(runner.run("write", {"text": "b"})).startswith("FAILED")
    assert json.loads(describe(runner.run("read", {}))[6:]) == {"notes": ["a"]}
    assert describe(Box((True, LOST)).runner(watched=False).run("write", {"text": "a"})).startswith("UNKNOWN")

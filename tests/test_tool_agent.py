"""The request loop, and the simulated-tool comparison run without a model."""
from __future__ import annotations

import importlib.util
import json
import tempfile
from pathlib import Path

import pytest

from solaceo_autonomous.permissions import sandbox_gate
from solaceo_autonomous.tool_agent import read_calls, run_request
from solaceo_autonomous.tool_reliability import Tool, ToolRunner

SPEC = importlib.util.spec_from_file_location("eval_tool_use", Path(__file__).parents[1] / "scripts" / "eval_tool_use.py")
evaluation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evaluation)


def approved(tools):
    """Everything on these made-up sites is approved; what happens without that is in test_permissions.py."""
    return sandbox_gate(Path(tempfile.mkdtemp()) / "approvals.jsonl", tools)


def model(*steps, completed=True):
    replies = iter(steps)

    def ask(prompt, schema, max_tokens):
        if "completed" in schema["properties"]:
            return completed if isinstance(completed, str) else json.dumps({"completed": completed})
        step = next(replies, [])
        return step if isinstance(step, str) else json.dumps(
            {"calls": [{"name": n, "arguments": json.dumps(a)} for n, a in step]})
    return ask


def shop():
    cart = []
    add = Tool("add", lambda item: cart.append(item) or {"ok": True},
               parameters={"properties": {"item": {"type": "string"}}, "required": ["item"]})
    return cart, [add]


ADD = ("add", {"item": "tea"})


def test_a_repeat_in_a_later_step_is_held_once():
    cart, tools = shop()
    assert run_request("tea", tools, model([ADD], [ADD]), gate=approved(tools)).completed
    assert cart == ["tea"]
    cart, tools = shop()
    run_request("two teas", tools, model([ADD], [ADD], [ADD]), gate=approved(tools))
    assert cart == ["tea", "tea"]
    cart, tools = shop()
    run_request("two teas", tools, model([ADD, ADD]), gate=approved(tools))
    assert cart == ["tea", "tea"]


def test_a_failure_overrules_a_model_that_says_completed():
    _, tools = shop()
    result = run_request("tea", tools, model("not json", [("add", {})]), gate=approved(tools))
    assert not result.completed
    assert "missing required" in result.unresolved[0]
    assert run_request("tea", tools, model([("add", {})], [ADD]), gate=approved(tools)).completed


def test_an_unreadable_report_is_not_completed():
    _, tools = shop()
    assert not run_request("tea", tools, model([ADD], completed="yes"), gate=approved(tools)).completed


@pytest.mark.parametrize("fault", evaluation.FAULTS)
def test_every_development_fault_is_handled(fault):
    for task in [t for t in evaluation.tasks("dev") if t["fault"] == fault]:
        world = evaluation.World(task["domain"], fault, task["wording"], task["on"])
        result = run_request(task["request"], world.tools, evaluation.Scripted(task),
                             runner=ToolRunner(world.tools, sleep=lambda s: None, gate=approved(world.tools)))
        if fault == "silent" and task["on"] == "add":  # it says it worked and nothing shows: a repeat could make a double
            assert not result.completed and not evaluation.judge(task, world.state, result.completed)["duplicate"]
        else:
            assert evaluation.judge(task, world.state, result.completed)["passed"], result.transcript


def test_the_current_loop_misses_a_silent_failure():
    task = next(t for t in evaluation.tasks("dev") if t["fault"] == "silent")
    world = evaluation.World(task["domain"], "silent", task["wording"], task["on"])
    completed, _ = evaluation.current(world, task["request"], evaluation.Scripted(task))
    assert evaluation.judge(task, world.state, completed)["false_done"]


def test_python_style_arguments_are_read_but_never_run():
    def reply(arguments):
        return json.dumps({"calls": [{"name": "add", "arguments": arguments}]})
    assert read_calls(reply("{'item': 'tea', 'hot': True}")) == [{"name": "add", "arguments": {"item": "tea", "hot": True}}]
    for bad in ("{'item': print('x')}", "{'item': ", "[1]"):
        assert read_calls(reply(bad)) == [{"name": "add", "arguments": None}]
    assert read_calls("[]") is None


def test_one_unreadable_call_does_not_cost_the_others():
    cart, tools = shop()
    bad = {"name": "add", "arguments": "{"}
    good = {"name": "add", "arguments": json.dumps({"item": "tea"})}
    result = run_request("tea", tools, model(json.dumps({"calls": [bad, good]})), gate=approved(tools))
    assert (result.completed, cart) == (True, ["tea"])
    assert "with a value for: item" in result.transcript


def test_looking_again_and_seeing_the_same_ends_the_request():
    looks = []
    look = Tool("look", lambda: looks.append(1) or {"n": 1}, read_only=True)
    run_request("look", [look], model(*[[("look", {})]] * 5))
    assert len(looks) == 2

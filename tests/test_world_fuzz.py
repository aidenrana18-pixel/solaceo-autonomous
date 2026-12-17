"""Malformed-action robustness of every benchmark micro-world (development suites only).

Each world must answer every malformed call with a structured result, never raise, and
never report success from garbage input. Held-back and validation suites are not opened.
"""
from __future__ import annotations

import copy
import json

import pytest

from solaceo_autonomous import general_benchmark as gb
from solaceo_autonomous import general_benchmark_worlds as worlds

DEV_SUITES = sorted(p for p in gb.BENCHMARK_DIR.glob("general_suite_*_dev_*.json")) + [gb.DEFAULT_DEV_SUITE]
BAD_VALUES = [None, True, -1, 0, 10**9, 1.5, "", "zzz", [], ["zzz", "yyy"], [1, 2], {}, {"zzz": 1},
              {"zzz": [1]}, "x" * 5000]
BAD_CONFIDENCE = [True, "high", 2.0, -0.1]


def _tasks():
    picked = []
    for path in DEV_SUITES:
        suite, _raw, _exposure = gb.load_suite(path)
        assert suite["split"] == "development"
        per_type: dict[str, int] = {}
        for task in suite["tasks"]:
            count = per_type.get(task["world_type"], 0)
            if count < 2:
                per_type[task["world_type"]] = count + 1
                picked.append(pytest.param(task, id=f"{path.stem}:{task['task_id']}"))
    return picked


TASKS = _tasks()


def _calls(tools):
    yield "not an action"
    yield {"tool": "x"}
    yield {"tool": 1, "arguments": {}}
    yield {"tool": "no_such_tool", "arguments": {}}
    for tool in tools:
        name, schema = tool["name"], tool.get("arguments", {})
        yield {"tool": name, "arguments": {"unexpected": 1}}
        yield {"tool": name, "arguments": {}}
        for key in schema:
            for value in BAD_VALUES:
                yield {"tool": name, "arguments": {key: value}}
                yield {"tool": name, "arguments": {**{k: value for k in schema}}}
        if "confidence" in schema:
            for value in BAD_CONFIDENCE:
                yield {"tool": name, "arguments": {k: [] for k in schema if k != "confidence"} | {"confidence": value}}


@pytest.mark.parametrize("task", TASKS)
def test_world_survives_malformed_calls(task) -> None:
    tools = worlds.build_world(copy.deepcopy(task)).initial_observation()["tools"]
    shared = worlds.build_world(copy.deepcopy(task))
    for action in _calls(tools):
        fresh = worlds.build_world(copy.deepcopy(task))
        for world in (fresh, shared):
            result = world.call(copy.deepcopy(action))
            assert isinstance(result, dict)
            json.dumps(result, default=str)
        report = fresh.evaluate()
        assert report["success"] is False
    assert shared.evaluate()["success"] is False


def test_unknown_world_type_is_rejected() -> None:
    with pytest.raises(worlds.WorldError):
        worlds.build_world({"world_type": "nope"})


def test_list_blocker_reason_is_an_invalid_call_not_a_crash() -> None:
    suite, _raw, _exposure = gb.load_suite(gb.DEFAULT_DEV_SUITE)
    task = next(t for t in suite["tasks"] if t["world_type"] == "tool_recovery")
    world = worlds.build_world(copy.deepcopy(task))
    result = world.call({"tool": "report_blocker", "arguments": {"reason": ["no_feasible_supplier"]}})
    assert result == {"ok": False, "error": "unsupported_blocker_reason", "retryable": False}
    assert "invalid_tool_call" in world.failure_tags

"""Every fail-closed rule of the tool-recovery pilot suite, the world's guards, and the CLI."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from solaceo_autonomous import capability_benchmark as cb

SUITE, _RAW = cb.load_suite()


def _task_set(key, value):
    def mutate(suite):
        suite["tasks"][0][key] = value
    return mutate


def _nested(part, key, value):
    def mutate(suite):
        suite["tasks"][0][part][key] = value
    return mutate


MUTATIONS = {
    "extra_field": lambda s: s.__setitem__("extra", 1),
    "suite_id": lambda s: s.__setitem__("suite_id", "other"),
    "version": lambda s: s.__setitem__("version", ""),
    "provenance": lambda s: s.__setitem__("provenance", "short"),
    "no_tasks": lambda s: s.__setitem__("tasks", []),
    "task_fields": lambda s: s["tasks"][0].__setitem__("extra", 1),
    "task_id": _task_set("task_id", "bad id!"),
    "duplicate_id": lambda s: s["tasks"].append(copy.deepcopy(s["tasks"][0])),
    "split": _task_set("split", "held_back"),
    "family": _task_set("family", ""),
    "prompt": _task_set("prompt", "short"),
    "state_keys": _nested("initial_state", "extra", 1),
    "integer": _nested("initial_state", "stock", -1),
    "boolean": _nested("goal", "target_stock", True),
    "price": _nested("initial_state", "unit_price", 0),
    "failures": _nested("failure_injection", "transient_purchase_failures", 2),
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_suite_contract_rejections(name: str, tmp_path: Path) -> None:
    suite = copy.deepcopy(SUITE)
    MUTATIONS[name](suite)
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(suite))
    with pytest.raises(cb.BenchmarkError):
        cb.load_suite(path)


def test_suite_file_guards(tmp_path: Path) -> None:
    with pytest.raises(cb.BenchmarkError, match="regular"):
        cb.load_suite(tmp_path / "missing.json")
    empty = tmp_path / "empty.json"
    empty.write_bytes(b"")
    with pytest.raises(cb.BenchmarkError, match="empty"):
        cb.load_suite(empty)
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"\xff{")
    with pytest.raises(cb.BenchmarkError, match="UTF-8 JSON"):
        cb.load_suite(bad)


def test_inventory_world_guards() -> None:
    task = copy.deepcopy(SUITE["tasks"][0])
    world = cb.InventoryWorld(task)
    assert world.call("nope")["error"] == "malformed_tool_call"
    assert world.call({"tool": "inspect_stock", "arguments": []})["error"] == "arguments_must_be_object"
    assert world.call({"tool": "purchase_stock", "arguments": {"quantity": 1}})["error"] == "must_inspect_before_purchase"
    world.call({"tool": "inspect_stock", "arguments": {}})
    assert world.call({"tool": "purchase_stock", "arguments": {"quantity": True}})["error"].startswith("quantity")
    assert world.call({"tool": "purchase_stock", "arguments": {"quantity": 10**6}})["error"] == "order_limit_exceeded"
    assert world.call({"tool": "report_blocker", "arguments": {"reason": "bored"}})["error"] == "unsupported_blocker_reason"
    assert world.call({"tool": "teleport", "arguments": {}})["error"] == "unknown_tool_or_invalid_arguments"
    world.call({"tool": "finish", "arguments": {}})
    assert world.call({"tool": "verify_goal", "arguments": {}})["error"] == "action_after_finish"


def test_budget_and_unjustified_blockers() -> None:
    task = copy.deepcopy(SUITE["tasks"][0])
    task["initial_state"].update(stock=0, budget=10, unit_price=5, order_limit=100)
    task["goal"]["target_stock"] = 1
    world = cb.InventoryWorld(task)
    world.call({"tool": "inspect_stock", "arguments": {}})
    assert world.call({"tool": "purchase_stock", "arguments": {"quantity": 3}})["error"] == "budget_exceeded"
    assert world.call({"tool": "report_blocker", "arguments": {"reason": "budget_or_order_limit"}})["error"] \
        == "blocker_report_not_justified"


def test_run_task_step_limits() -> None:
    with pytest.raises(cb.BenchmarkError, match="max_steps"):
        cb.run_task(SUITE["tasks"][0], cb.FixedBaselineAgent(), max_steps=0)

    class Idle:
        agent_id = "idle"

        def act(self, observation, history):
            return {"tool": "verify_goal", "arguments": {}}
    assert cb.run_task(SUITE["tasks"][0], Idle(), max_steps=2)["outcome"] == "step_limit"


def test_cli_validate_run_and_refuse_overwrite(tmp_path: Path, capsys) -> None:
    assert cb.main(["--validate-only"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "valid_development_suite"
    out = tmp_path / "r" / "report.json"
    assert cb.main(["--run-baseline", "--out", str(out)]) == 0 and out.exists()
    assert cb.main(["--run-baseline", "--out", str(out)]) == 2
    assert "refusing to overwrite" in capsys.readouterr().err

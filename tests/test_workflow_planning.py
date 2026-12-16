"""Visible-tool regression cases for the composed workflow planner."""
from __future__ import annotations

import pytest

from solaceo_autonomous.workflow_planning import next_workflow_action


OBS = {"tools": [{"name": name} for name in (
    "read_next_memo", "inspect_workflow", "run_stage", "verify_workflow",
    "report_blocked_workflow", "finish",
)]}


def receipt(tool, **result):
    return {"action": {"tool": tool}, "result": {"ok": True, **result}}


def inspect(**changes):
    plan = {
        "steps": {
            "draft": {"cost": 2, "prereqs": []},
            "review": {"cost": 3, "prereqs": ["draft"]},
            "publish": {"cost": 1, "prereqs": ["draft", "review"]},
            "unused": {"cost": 1, "prereqs": ["unused"]},
        },
        "goal_steps": ["review", "publish"],
        "remaining_budget": 6,
        "completed": [],
    }
    return receipt("inspect_workflow", **{**plan, **changes})


def test_unrelated_protocol_and_full_memo_stream():
    assert next_workflow_action({"tools": OBS["tools"][:-1]}, []) is None
    history = []
    for index, (kind, value) in enumerate([
        ("budget_update", 1), ("ban_step", "unused"), ("budget_update", 6),
    ]):
        assert next_workflow_action(OBS, history) == {"tool": "read_next_memo", "arguments": {}}
        history.append(receipt("read_next_memo", memo={"kind": kind, "value": value}, remaining=2 - index))
    assert next_workflow_action(OBS, history)["tool"] == "inspect_workflow"
    history.append(inspect())
    done = []
    for stage, budget in [("draft", 4), ("review", 1), ("publish", 0)]:
        assert next_workflow_action(OBS, history) == {"tool": "run_stage", "arguments": {"stage_id": stage}}
        done.append(stage)
        history.append(receipt("run_stage", completed=list(done), remaining_budget=budget))
    assert next_workflow_action(OBS, history)["tool"] == "verify_workflow"
    failed = receipt("verify_workflow", completed=done, goal_met=False)
    assert next_workflow_action(OBS, history + [failed])["tool"] == "inspect_workflow"
    history.append(receipt("verify_workflow", completed=done, goal_met=True))
    assert next_workflow_action(OBS, history)["tool"] == "finish"
    assert next_workflow_action(OBS, history + [inspect(completed=done)])["tool"] == "verify_workflow"


@pytest.mark.parametrize(("memo", "snapshot"), [
    ({"kind": "ban_step", "value": "draft"}, inspect()),
    ({"kind": "budget_update", "value": 5}, inspect()),
    ({}, inspect(remaining_budget=5)),
    ({}, inspect(goal_steps=["unused"])),
    ({}, inspect(goal_steps=["absent"])),
])
def test_blocked_workflows_never_spend_a_stage(memo, snapshot):
    history = [receipt("read_next_memo", memo=memo, remaining=0), snapshot]
    decision = next_workflow_action(OBS, history)
    assert decision["tool"] == "report_blocked_workflow"
    assert decision["arguments"]["reason"] == "cycle_or_budget_insufficient"


def test_replan_from_latest_receipt_after_partial_work_and_updated_limits():
    history = [receipt("read_next_memo", end_of_stream=True), inspect()]
    uncertain = receipt("run_stage", ok=False, error="unknown")
    assert next_workflow_action(OBS, history + [uncertain])["tool"] == "inspect_workflow"
    history.append(receipt("run_stage", completed=["draft"], remaining_budget=3))
    assert next_workflow_action(OBS, history)["tool"] == "report_blocked_workflow"
    history.append(inspect(completed=["draft", "review"], remaining_budget=1))
    assert next_workflow_action(OBS, history)["arguments"] == {"stage_id": "publish"}

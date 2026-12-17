"""Replan composed workflows from the visible memo stream and tool receipts."""
from __future__ import annotations

from graphlib import CycleError, TopologicalSorter
from typing import Any


_TOOLS = {
    "read_next_memo", "inspect_workflow", "run_stage", "verify_workflow",
    "report_blocked_workflow", "finish",
}


def _remaining_plan(
    steps: dict[str, Any], goals: list[str], completed: set[str], banned: set[str], budget: int,
) -> tuple[str, ...] | None:
    """Charge each unfinished prerequisite once and reject impossible plans before acting."""
    pending = list(goals)
    graph: dict[str, set[str]] = {}
    while pending:
        stage = pending.pop()
        if stage in completed or stage in graph:
            continue
        if stage in banned or stage not in steps:
            return None
        budget -= int(steps[stage]["cost"])
        if budget < 0:
            return None
        graph[stage] = set(steps[stage]["prereqs"]) - completed
        pending.extend(graph[stage])
    sorter = TopologicalSorter(graph)
    try:
        sorter.prepare()
    except CycleError:
        return None
    return tuple(sorted(sorter.get_ready()))


def next_workflow_action(
    observation: dict[str, Any], history: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Pick one action for the memo and workflow protocol, or defer to the caller."""
    if not _TOOLS.issubset(tool["name"] for tool in observation.get("tools", [])):
        return None

    drained = verified = False
    banned: set[str] = set()
    limit: int | None = None
    workflow = None
    completed: set[str] = set()
    remaining = 0
    for event in history:
        name = (event.get("action") or {}).get("tool")
        result = event.get("result") or {}
        if result.get("ok") is not True:
            # Refresh state before attempting any more work after an uncertain receipt.
            workflow = None
            verified = False
            continue
        if name == "read_next_memo":
            workflow = None
            verified = False
            drained = result.get("end_of_stream") is True or result.get("remaining") == 0
            memo = result.get("memo") or {}
            if memo.get("kind") == "ban_step":
                banned.add(str(memo["value"]))
            elif memo.get("kind") == "budget_update":
                limit = int(memo["value"])
        elif name in {"inspect_workflow", "run_stage"}:
            if name == "inspect_workflow" and drained:
                workflow = result
            completed = set(result["completed"])
            remaining = int(result["remaining_budget"])
            verified = False
        elif name == "verify_workflow":
            completed = set(result["completed"])
            verified = result.get("goal_met") is True
            if not verified:
                workflow = None

    if not drained:
        return {"tool": "read_next_memo", "arguments": {}}
    if workflow is None:
        return {"tool": "inspect_workflow", "arguments": {}}
    ready = _remaining_plan(
        workflow["steps"], workflow["goal_steps"], completed,
        banned | set(workflow.get("banned_steps", [])),
        min(limit, remaining) if limit is not None else remaining,
    )
    if ready is None:
        return {"tool": "report_blocked_workflow", "arguments": {
            "reason": "cycle_or_budget_insufficient", "confidence": 1.0,
        }}
    if ready:
        return {"tool": "run_stage", "arguments": {"stage_id": ready[0]}}
    if not verified:
        return {"tool": "verify_workflow", "arguments": {}}
    return {"tool": "finish", "arguments": {"confidence": 1.0}}

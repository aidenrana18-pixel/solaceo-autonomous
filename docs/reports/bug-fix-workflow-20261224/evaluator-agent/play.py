"""How the phase 5 agent meets the software track. It works only through the track's one tool, ``run``.

The other tracks are not connected here. A structured request (fix it, do not publish it) is supplied with the report, because
the English reader cannot take a bug report yet.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from solaceo_autonomous import bug_fixing
from solaceo_autonomous.joined_agent import JoinedAgent
from solaceo_autonomous.journal import Journal
from solaceo_autonomous.permissions import sandbox_gate
from solaceo_autonomous.tool_reliability import ToolRunner


def shell(command: str) -> tuple[int, str]:
    print(json.dumps({"call": "run", "args": {"command": command}}), flush=True)
    got = json.loads(sys.stdin.readline())
    if not got["ok"]:
        raise RuntimeError(got["error"])
    return got["value"]["exit"], got["value"]["output"]


def play(task: dict[str, Any]) -> dict[str, Any]:
    if task["kind"] != "software":
        return {"status": "unsupported", "reason": "not connected"}
    project, told = shell("pwd")[1].strip(), []
    bug_fixing.set_up(shell, project, task["instruction"])

    def send(text: str) -> dict[str, Any]:
        told.append(text)
        return {"ok": True}

    tools = bug_fixing.tools(shell, project, send, lambda: list(told))
    with tempfile.TemporaryDirectory() as tmp, Journal(Path(tmp) / "journal.jsonl") as journal:
        runner = ToolRunner(tools, gate=sandbox_gate(Path(tmp) / "approvals.jsonl", tools), journal=journal)
        agent = JoinedAgent(runner, bug_fixing.site(project), bug_fixing.actions, Path(tmp) / "memory.jsonl")
        result = agent.run(bug_fixing.request(task["instruction"]))
    return {"status": result.status, "reason": " | ".join([result.reason, *result.trace]), "trace": result.trace}


if __name__ == "__main__":
    first = json.loads(sys.stdin.readline())
    try:
        end = play(first)
    except Exception as exc:  # noqa: BLE001 - a crash is a failed task, and the reason must be kept
        end = {"status": "error", "reason": f"{type(exc).__name__}: {exc}"}
    print(json.dumps({"end": end}), flush=True)

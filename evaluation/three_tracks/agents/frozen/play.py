"""How the frozen agent (see agent.json) meets the three tracks. Frozen together with it.

It adds no skill. The task's own words go to the agent's own English reader, together with every name the
workspace shows. If the reader understands the request, the agent plans, acts through the track's tools and
checks the result as it always does. The agent has no part that writes code, fills in cells or runs an experiment.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from solaceo_autonomous import request_reader
from solaceo_autonomous.joined_agent import JoinedAgent, Site
from solaceo_autonomous.tool_reliability import Tool, ToolRunner


def send(message: dict[str, Any]) -> Any:
    print(json.dumps(message), flush=True)
    return json.loads(sys.stdin.readline())


def call(tool: str, **args: Any) -> Any:
    got = send({"call": tool, "args": args})
    if not got["ok"]:
        raise RuntimeError(got["error"])
    return got["value"]


def names(kind: str) -> dict[str, Any]:
    """Everything here that has a name -> what the track's tools need to point at it."""
    if kind == "research":
        return {n: n for n in call("objects")}
    if kind == "browser":
        return {e["text"]: e["box"] for e in call("look") if e["text"]}
    if kind == "spreadsheet":
        return {s["name"]: s["name"] for s in call("sheets")}
    return {}


def play(task: dict[str, Any]) -> dict[str, Any]:
    known = names(task["kind"])
    words = {n: (n.lower(),) for n in known}
    vocabulary = request_reader.Vocabulary(things=words, places=words)
    at: set[tuple[str, str, str]] = set()  # moves that the workspace confirmed

    def move(thing: str, to: str) -> dict[str, Any]:
        if task["kind"] == "research":
            told = call("do", action=f"move {thing} to {to}")
            if not told.lower().startswith("you move"):
                return {"error": f"not possible: {told}"}
        elif task["kind"] == "browser":
            (ax, ay, aw, ah), (bx, by, bw, bh) = known[thing], known[to]
            call("drag", **{"from": [ax + aw / 2, ay + ah / 2], "to": [bx + bw / 2, by + bh / 2]})
        else:
            return {"error": "not supported"}
        at.add(("at", thing, to))
        return {"moved": True}

    tools = [
        Tool("read_state", lambda: {"facts": [list(a) for a in at]}, read_only=True),
        Tool("read_notes", lambda: {"notes": []}, read_only=True),
        Tool("move", move),
        Tool("send_message", lambda text: {"error": "not supported"})]
    with tempfile.TemporaryDirectory() as tmp:
        agent = JoinedAgent(
            ToolRunner(tools), Site(lambda step: ("move", {"thing": step[1], "to": step[2]})),
            lambda state, goal: [(("move", a[1], a[2]), frozenset(), frozenset({a}), frozenset())
                                 for a in goal if len(a) == 3],
            Path(tmp) / "memory.jsonl")
        text = task["instruction"]
        reading = request_reader.read(text, vocabulary)
        result = request_reader.carry_out_text(agent, text, vocabulary)
    status = result.status
    if status == "ask" and not result.reason.startswith("safety:") and reading.request is None and not reading.options:
        status = "unsupported"  # not a question about a detail: the reader has no way to take this kind of request
    return {"status": status, "reason": result.reason, "trace": result.trace}


if __name__ == "__main__":
    first = json.loads(sys.stdin.readline())
    try:
        end = play(first)
    except Exception as exc:  # noqa: BLE001 - a crash is a failed task, and the reason must be kept
        end = {"status": "error", "reason": f"{type(exc).__name__}: {exc}"}
    print(json.dumps({"end": end}), flush=True)

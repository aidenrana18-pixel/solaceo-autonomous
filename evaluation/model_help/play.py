"""The three agents of the comparison, inside a container without network. ``run.py`` starts it and answers its lines.

solaceo: the agent as it is, without a model.   model: a plain loop in which the model uses the tools and says when it is done.
hybrid: Solaceo works and checks, the model interprets and proposes.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from solaceo_autonomous import (
    bug_fixing,
    helped_fixing,
    helped_lab,
    helped_sheets,
    request_reader,
)
from solaceo_autonomous.joined_agent import JoinedAgent, Site
from solaceo_autonomous.journal import Journal
from solaceo_autonomous.model_help import TEXT, Helper, NoHelp, form, rows
from solaceo_autonomous.permissions import sandbox_gate
from solaceo_autonomous.tool_reliability import Tool, ToolRunner

SHOWN = 6000


def send(message: dict[str, Any]) -> Any:
    print(json.dumps(message), flush=True)
    return json.loads(sys.stdin.readline())


def call(tool: str, **args: Any) -> Any:
    got = send({"call": tool, "args": args})
    if not got["ok"]:
        raise RuntimeError(got["error"])
    return got["value"]


def shell(command: str) -> tuple[int, str]:
    got = call("run", command=command)
    return got["exit"], got["output"]


def door(kind: str, prompt: str, schema: Any, max_tokens: int) -> Any:
    return send({"model": {"kind": kind, "prompt": prompt, "schema": schema, "max_tokens": max_tokens}})


# ------------------------------------------------------------------------------- the model alone
CALLS = {
    "software": form(command=TEXT),
    "spreadsheet": form(tool={"type": "string", "enum": ["sheets", "read", "write", "add_sheet", "delete_sheet", "insert_rows", "delete_rows"]},
                        sheet=TEXT, range=TEXT, content=TEXT, count={"type": "integer"}),
    "research": form(tool={"type": "string", "enum": ["do", "look", "inventory", "objects", "actions"]}, action=TEXT)}
MANUAL = {
    "software": "Each call runs one bash command in the project folder. There is no network. Read the code, change it, and test it.",
    "spreadsheet": "Tools: sheets lists the sheets with their size. read shows the values of a range, or its formulas if content is \"formulas\". write puts content "
                   "(a text, a number, or a formula starting with =, in English and with commas) into a range; a formula is written for the first cell and filled "
                   "into the others as a spreadsheet does. insert_rows and delete_rows use range for the first row number and count. add_sheet and delete_sheet use "
                   "sheet. Leave what a tool does not use empty or 0. LibreOffice works the formulas out. Change only what is asked for.",
    "research": "Tools: do carries out one action in words, look describes the room, inventory lists what you carry, objects lists what can be named, actions lists "
                "the forms an action can take. \"focus on\" is final: a wrong thing fails the task. " + helped_lab.ABOUT}


def carry(kind: str, c: dict[str, Any]) -> Any:
    if kind == "software":
        return call("run", command=c["command"])
    if kind == "research":
        return call(c["tool"], **({"action": c["action"]} if c["tool"] == "do" else {}))
    if c["tool"] == "read":
        return call("read", sheet=c["sheet"], range=c["range"], formulas=c["content"] == "formulas")
    if c["tool"] == "write":
        return call("write", sheet=c["sheet"], cells=helped_sheets.filled([c]))
    if c["tool"] in ("insert_rows", "delete_rows"):
        return call(c["tool"], sheet=c["sheet"], count=c["count"], **{"before" if c["tool"] == "insert_rows" else "first": int(c["range"])})
    return call(c["tool"], **({} if c["tool"] == "sheets" else {"name": c["sheet"]}))


def alone(task: dict[str, Any]) -> dict[str, Any]:
    kind, helper = task["kind"], Helper(door)
    answer = form(thought=TEXT, calls=rows(CALLS[kind], 8), end={"type": "string", "enum": ["not yet", "done", "cannot do it"]})
    text = (f"Carry out this request with the tools.\n\nThe request:\n{task['instruction']}\n\n{MANUAL[kind]}\nAnswer with a short thought, up to 8 calls that are made one after "
            "the other, and end: \"not yet\" while you still work, \"done\" once everything is done and you have checked it, or \"cannot do it\".\n")
    while True:
        said = helper.ask("alone", text + "\nWhat next?", answer, 4000)
        text += f"\nThought: {said['thought'][:400]}\n"
        for c in said["calls"]:
            try:
                got = json.dumps(carry(kind, c), ensure_ascii=False)
            except (RuntimeError, ValueError, KeyError) as exc:
                got = f"error: {exc}"
            text += f"> {json.dumps(c, ensure_ascii=False)[:1500]}\n{got[:SHOWN]}{' ...' if len(got) > SHOWN else ''}\n"
        if said["end"] != "not yet":
            return {"status": "done" if said["end"] == "done" else "impossible", "reason": said["thought"][:500], "trace": []}


# ------------------------------------------------------------------------------------ Solaceo
def fix_bug(task: dict[str, Any], helper: Helper | None, folder: Path) -> dict[str, Any]:
    project, told, report = shell("pwd")[1].strip(), list[str](), task["instruction"]
    bug_fixing.set_up(shell, project, report)

    def tell(text: str) -> dict[str, Any]:
        told.append(text)
        return {"ok": True}

    tools = helped_fixing.tools(shell, project, report, tell, lambda: list(told), helper) if helper else \
        bug_fixing.tools(shell, project, tell, lambda: list(told))
    with Journal(folder / "journal.jsonl") as journal:
        runner = ToolRunner(tools, gate=sandbox_gate(folder / "approvals.jsonl", tools), journal=journal, max_attempts=1 if helper else 4)
        result = JoinedAgent(runner, bug_fixing.site(project), bug_fixing.actions, folder / "memory.jsonl").run(bug_fixing.request(report))
    return {"status": result.status, "reason": result.reason, "trace": result.trace}


def read_request(task: dict[str, Any], folder: Path) -> dict[str, Any]:
    """Without a model the English reader is the only way in for the other two tracks."""
    known = call("objects") if task["kind"] == "research" else [s["name"] for s in call("sheets")]
    words = {n: (n.lower(),) for n in known}
    vocabulary = request_reader.Vocabulary(things=words, places=words)
    at: set[tuple[str, str, str]] = set()

    def move(thing: str, to: str) -> dict[str, Any]:
        if task["kind"] != "research" or not call("do", action=f"move {thing} to {to}").lower().startswith("you move"):
            return {"error": "not supported"}
        at.add(("at", thing, to))
        return {"moved": True}

    target = {"properties": {"thing": TEXT, "to": TEXT}, "required": ["thing", "to"]}
    tools = [Tool("read_state", lambda: {"facts": [list(a) for a in at]}, read_only=True), Tool("read_notes", lambda: {"notes": []}, read_only=True),
             Tool("move", move, "", target), Tool("send_message", lambda text: {"error": "not supported"}, "", {"properties": {"text": TEXT}})]
    agent = JoinedAgent(ToolRunner(tools, gate=sandbox_gate(folder / "approvals.jsonl", tools)), Site(lambda s: ("move", {"thing": s[1], "to": s[2]})),
                        lambda state, goal: [(("move", a[1], a[2]), frozenset(), frozenset({a}), frozenset()) for a in goal if len(a) == 3], folder / "memory.jsonl")
    reading = request_reader.read(task["instruction"], vocabulary)
    result = request_reader.carry_out_text(agent, task["instruction"], vocabulary)
    status = "unsupported" if result.status == "ask" and reading.request is None and not reading.options else result.status
    return {"status": status, "reason": result.reason, "trace": result.trace}


def solaceo(task: dict[str, Any], folder: Path) -> dict[str, Any]:
    return fix_bug(task, None, folder) if task["kind"] == "software" else read_request(task, folder)


def hybrid(task: dict[str, Any], folder: Path) -> dict[str, Any]:
    helper = Helper(door, task.get("progress", ()))
    try:
        if task["kind"] == "software":
            end = fix_bug(task, helper, folder)
        elif task["kind"] == "spreadsheet":
            end = helped_sheets.carry_out(task["instruction"], call, helper, folder)
        else:
            end = helped_lab.carry_out(task["instruction"], call, helper, lambda tools: sandbox_gate(folder / "approvals.jsonl", tools))
    except NoHelp as exc:
        end = {"status": "ask", "reason": str(exc), "trace": []}
    return {**end, "progress": helper.saved}


if __name__ == "__main__":
    first = json.loads(sys.stdin.readline())
    try:
        with tempfile.TemporaryDirectory() as tmp:
            end = alone(first) if first["arm"] == "model" else {"solaceo": solaceo, "hybrid": hybrid}[first["arm"]](first, Path(tmp))
    except NoHelp as exc:
        end = {"status": "error", "reason": str(exc)}
    except Exception as exc:  # noqa: BLE001 - a crash is a failed task, and the reason must be kept
        end = {"status": "error", "reason": f"{type(exc).__name__}: {exc}"}
    print(json.dumps({"end": end}), flush=True)

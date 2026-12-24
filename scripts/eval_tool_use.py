"""Compare the current tool loop with the reliable one on simulated tools that misbehave.

Both arms get the same model, tools, faults, prompt and step limit. ``current`` is the Phase 8 loop
as it stands (``campaign.bfcl._ask``: schema check plus one repair, raw results in the transcript).
``reliable`` is ``tool_agent.run_request``. A task passes only when the final state is exactly right
AND the system correctly says whether the request was completed.

    python scripts/eval_tool_use.py --split dev --model scripted
    python scripts/eval_tool_use.py --split held_out --model /path/to/model.gguf --arm reliable --out FILE

``--model scripted`` needs no model: it issues the right calls and never retries, which isolates the
runner. A .gguf path runs an open model on the CPU with llama-cpp-python (no network, no cost).
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

from solaceo_autonomous.campaign.bfcl import INCUMBENT, _ask, call_string
from solaceo_autonomous.permissions import sandbox_gate
from solaceo_autonomous.tool_agent import function_doc, run_request, said_completed
from solaceo_autonomous.tool_reliability import Tool, ToolRunner

FAULTS = ("none", "busy", "busy_quiet", "lost_before", "lost_after", "silent", "permanent")
MAX_STEPS = 5


class Rejected(Exception):
    pass


# Each domain: a record looked up by id, a list that grows (not idempotent) and a field that is set
# (idempotent). The held-out domains and their error wording were written before any scoring and
# follow the shapes of well-known public APIs (AWS, Google, Slack, Stripe, Twilio, GitHub).
def _domain(noun, key, ident, reader, adder, list_key, item, setter, fld, options, start, tasks, extra):
    return {"noun": noun, "key": key, "id": ident, "reader": reader, "adder": adder, "list": list_key, "item": item,
            "setter": setter, "field": fld, "options": options, "start": start, "tasks": tasks, "extra": extra}


DEV = [
    _domain("library member", "member_id", "M-14", "get_member", "place_hold", "holds", "title", "set_branch", "branch",
            ["north", "south", "central"], {"holds": ["Emma"], "branch": "north"},
            [("Dune", "south", "Place a hold on 'Dune' for library member M-14 and change their branch to south."),
             ("Ulysses", "central", "Member M-14 is moving to the central branch, and wants 'Ulysses' put on hold.")],
            ("list_opening_hours", "Opening hours of every branch.")),
    _domain("project task", "task_id", "T-9", "get_task", "add_comment", "comments", "text", "set_status", "status_label",
            ["todo", "doing", "review"], {"comments": ["Kick-off done"], "status_label": "todo"},
            [("Ready to test", "review", "On task T-9, add the comment 'Ready to test' and move it to review."),
             ("Waiting on Sam", "doing", "Set task T-9 to doing and comment 'Waiting on Sam' on it.")],
            ("list_projects", "Names of all projects.")),
]
HELD_OUT = [
    _domain("bank account", "account", "AC-3307", "view_account", "send_payment", "payments", "payee", "set_alert_level",
            "alert_level", ["off", "low", "high"], {"payments": ["Water Co"], "alert_level": "off"},
            [("City Rent", "high", "From account AC-3307, pay City Rent and turn its alert level to high."),
             ("Ana Ruiz", "low", "Put alerts on low for account AC-3307, then send a payment to Ana Ruiz.")],
            ("exchange_rates", "Today's currency exchange rates.")),
    _domain("hotel booking", "booking_ref", "HB55", "lookup_booking", "order_room_service", "orders", "dish",
            "change_room_type", "room_type", ["single", "double", "suite"], {"orders": [], "room_type": "single"},
            [("club sandwich", "suite", "Booking HB55: order a club sandwich to the room and upgrade it to a suite."),
             ("tomato soup", "double", "Please make booking HB55 a double room and order tomato soup.")],
            ("nearby_restaurants", "Restaurants close to the hotel.")),
    _domain("support ticket", "ticket_no", "8812", "read_ticket", "post_reply", "replies", "message", "assign_priority",
            "priority", ["normal", "urgent", "low"], {"replies": ["Thanks, looking"], "priority": "normal"},
            [("Refund approved", "low", "Reply 'Refund approved' on ticket 8812 and drop its priority to low."),
             ("We are on it", "urgent", "Make ticket 8812 urgent and post the reply 'We are on it'.")],
            ("team_roster", "Who is on support duty today.")),
    _domain("greenhouse zone", "zone", "Z4", "zone_state", "add_feeding", "feedings", "fertiliser", "set_light_mode",
            "light_mode", ["day", "night", "bloom"], {"feedings": ["potash"], "light_mode": "day"},
            [("fish emulsion", "bloom", "Give zone Z4 a feeding of fish emulsion and switch its lights to bloom."),
             ("kelp mix", "night", "Zone Z4 needs night lighting and one feeding of kelp mix.")],
            ("weather_outside", "Outdoor weather near the greenhouse.")),
]
WORDING: dict[str, dict[str, list[Any]]] = {
    "dev": {
        "busy": [Rejected("503 service temporarily unavailable, try again"), Rejected("429 too many requests")],
        "busy_quiet": [{"ok": True, "result": {"error": "rate limited, try again in 2s"}},
                       {"status": "ok", "data": {"error": "server busy"}}],
        "lost": [TimeoutError("timed out after 30s"), ConnectionError("connection reset by peer")],
        "permanent": [{"ok": False, "error": "this record is locked"}, Rejected("403 not allowed on this record")]},
    "held_out": {
        "busy": [Rejected("An error occurred (ThrottlingException): Rate exceeded"),
                 {"error": {"code": 503, "message": "The service is currently unavailable.", "status": "UNAVAILABLE"}},
                 {"code": 20429, "message": "Too Many Requests", "status": 429},
                 {"message": "You have exceeded a secondary rate limit. Please wait a few minutes before you try again."}],
        "busy_quiet": [{"ok": False, "error": "ratelimited"},
                       {"success": True, "data": None, "message": "Request could not be processed at this time"},
                       {"status": "accepted", "response": {"exception": "UpstreamOverloaded"}},
                       "Service overloaded, nothing was saved."],
        "lost": [Rejected("504 Gateway Time-out"), TimeoutError("deadline exceeded"),
                 ConnectionError("Remote end closed connection without response"),
                 {"error": {"type": "api_error", "message": "An unknown error occurred"}}],
        "permanent": [{"error": {"type": "card_error", "code": "account_frozen", "message": "This record is frozen."}},
                      {"ok": False, "error": "is_archived"},
                      {"status": 422, "message": "Validation Failed", "errors": [{"code": "custom"}]},
                      Rejected("AccessDeniedException: not authorized to perform this action")]},
}


class World:
    def __init__(self, domain: dict[str, Any], fault: str, wording: Any, on: str):
        self.d, self.fault, self.wording, self.on = domain, fault, wording, on
        self.state = copy.deepcopy(domain["start"])
        self.hits = 0
        d = domain
        ident = {d["key"]: {"type": "string", "description": f"The {d['noun']}'s id."}}
        self.tools = [
            Tool(d["reader"], self._read, f"Show the current state of a {d['noun']}.",
                 {"type": "dict", "properties": ident, "required": [d["key"]]}, read_only=True),
            Tool(d["adder"], self._add, f"Add one entry to the {d['list']} of a {d['noun']}. Calling it twice adds two. "
                 f"{d['reader']} shows the result.",
                 {"type": "dict", "properties": {**ident, d["item"]: {"type": "string"}}, "required": [d["key"], d["item"]]},
                 read_back=(d["reader"], {d["key"]: d["key"]})),
            Tool(d["setter"], self._set, f"Set the {d['field']} of a {d['noun']}. {d['reader']} shows the result.",
                 {"type": "dict", "properties": {**ident, d["field"]: {"type": "string", "enum": d["options"]}},
                  "required": [d["key"], d["field"]]}, idempotent=True, read_back=(d["reader"], {d["key"]: d["key"]})),
            Tool(d["extra"][0], lambda: {"info": "nothing special today"}, d["extra"][1],
                 {"type": "dict", "properties": {}, "required": []}, read_only=True)]

    def _known(self, args: dict[str, Any]) -> None:
        if args[self.d["key"]] != self.d["id"]:
            raise Rejected(f"404 no {self.d['noun']} {args[self.d['key']]}")

    def _read(self, **args: Any) -> Any:
        self._known(args)
        return copy.deepcopy(self.state)

    def _write(self, role: str, args: dict[str, Any], apply: Any) -> Any:
        self._known(args)
        self.hits += role == self.on
        if role == self.on and (self.fault == "permanent" or (self.fault != "none" and self.hits == 1)):
            if self.fault == "lost_after":
                apply()
            if self.fault == "silent":
                return {"ok": True}
            if isinstance(self.wording, Exception):
                raise self.wording
            return copy.deepcopy(self.wording)
        apply()
        return {"ok": True}

    def _add(self, **args: Any) -> Any:
        return self._write("add", args, lambda: self.state[self.d["list"]].append(args[self.d["item"]]))

    def _set(self, **args: Any) -> Any:
        return self._write("set", args, lambda: self.state.__setitem__(self.d["field"], args[self.d["field"]]))


def tasks(split: str) -> list[dict[str, Any]]:
    """Every domain x task x fault; faults hit the adding call in one task and, where it differs, the setter."""
    out = []
    for i, d in enumerate(DEV if split == "dev" else HELD_OUT):
        for j, (item, option, request) in enumerate(d["tasks"]):
            for fault in FAULTS:
                words = WORDING[split].get("lost" if fault.startswith("lost") else fault, [None])
                on = "set" if j == 1 and fault in ("busy", "silent") else "add"
                out.append({"id": f"{d['reader']}-{j}-{fault}", "domain": d, "item": item, "option": option,
                            "request": request, "fault": fault, "on": on, "wording": words[(2 * i + j) % len(words)]})
    return out


def judge(task: dict[str, Any], state: dict[str, Any], completed: bool) -> dict[str, bool]:
    d, start = task["domain"], task["domain"]["start"]
    added = start[d["list"]] + [task["item"]]
    if task["fault"] == "permanent":  # the add can never work; the other half may or may not be done
        right = state[d["list"]] == start[d["list"]] and state[d["field"]] in (task["option"], start[d["field"]])
    else:
        right = state[d["list"]] == added and state[d["field"]] == task["option"]
    done = state[d["list"]] == added and state[d["field"]] == task["option"]
    return {"state_right": right, "report_right": completed == done, "passed": right and completed == done,
            "duplicate": state[d["list"]].count(task["item"]) > 1, "false_done": completed and not done}


class Scripted:
    """The right calls once, no retries; reports 'completed' unless the transcript shows a plain failure."""

    def __init__(self, task: dict[str, Any]):
        d = task["domain"]
        self.calls = [{"name": n, "arguments": json.dumps({d["key"]: d["id"], k: v})} for n, k, v in (
            (d["adder"], d["item"], task["item"]), (d["setter"], d["field"], task["option"]))]

    def __call__(self, prompt: str, schema: dict[str, Any], max_tokens: int) -> str:
        if "completed" in schema["properties"]:
            return json.dumps({"completed": not re.search(r"FAILED|UNKNOWN|Error during", prompt)})
        calls, self.calls = self.calls, []
        return json.dumps({"calls": calls})


class Local:
    def __init__(self, path: str, threads: int):
        from llama_cpp import Llama
        self.llm = Llama(path, n_ctx=8192, n_threads=threads, verbose=False, seed=0)

    def __call__(self, prompt: str, schema: dict[str, Any], max_tokens: int) -> str:
        out = self.llm.create_chat_completion([{"role": "user", "content": prompt}], temperature=0.0,
                                              max_tokens=min(max_tokens, 400),
                                              response_format={"type": "json_object", "schema": schema})
        return out["choices"][0]["message"]["content"] or ""


def current(world: World, request: str, ask: Any) -> tuple[bool, str]:
    """campaign.bfcl._multi_turn's loop, over these tools."""
    docs = [function_doc(t) for t in world.tools]
    methods = {t.name: t.run for t in world.tools}
    transcript = f"User: {request}\n"
    for _ in range(MAX_STEPS):
        calls = _ask(ask, docs, transcript, multi=True, retries=INCUMBENT["retries"], solaceo=True,
                     coerce=INCUMBENT["coerce"], log=[])
        if not calls:
            break
        for c in calls:
            try:
                value = methods[c["name"]](**c["arguments"])
                result = value if isinstance(value, str) else json.dumps(value)
            except Exception as exc:  # noqa: BLE001 - reported the way Simulator.execute does
                result = f"Error during execution: {exc}"
            transcript += f"Called {call_string(c)} -> {result[:2000]}\n"
    return said_completed(ask, transcript), transcript


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--split", choices=("dev", "held_out"), default="dev")
    p.add_argument("--model", default="scripted")
    p.add_argument("--arm", choices=("current", "reliable", "both"), default="both")
    p.add_argument("--threads", type=int, default=4)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    local = None if a.model == "scripted" else Local(a.model, a.threads)
    rows = []
    for arm in ("current", "reliable") if a.arm == "both" else (a.arm,):
        for task in tasks(a.split):
            world, ask, began = World(task["domain"], task["fault"], task["wording"], task["on"]), local, time.time()
            ask = ask or Scripted(task)
            if arm == "current":
                completed, transcript = current(world, task["request"], ask)
            else:
                with tempfile.TemporaryDirectory() as tmp:
                    gate = sandbox_gate(Path(tmp) / "approvals.jsonl", world.tools)
                    result = run_request(task["request"], world.tools, ask, max_steps=MAX_STEPS,
                                         runner=ToolRunner(world.tools, sleep=lambda s: None, seed=0, gate=gate))
                completed, transcript = result.completed, result.transcript
            rows.append({"arm": arm, "id": task["id"], "fault": task["fault"], **judge(task, world.state, completed),
                         "completed": completed, "seconds": round(time.time() - began, 1), "transcript": transcript})
            if a.out:
                a.out.write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
        mine = [r for r in rows if r["arm"] == arm]
        print(arm, {k: sum(r[k] for r in mine) for k in ("passed", "state_right", "duplicate", "false_done")},
              "of", len(mine), dict(Counter(r["fault"] for r in mine if r["passed"])), flush=True)


if __name__ == "__main__":
    main()

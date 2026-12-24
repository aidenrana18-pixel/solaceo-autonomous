"""Carry out one request with tools: a model picks the calls, ``tool_reliability`` does the rest.

``ask(prompt, schema, max_tokens)`` is any model that returns JSON text, as in the campaign runner.
The call format is the Phase 8 track's. The prompt differs: it asks for every part of the request at once,
because a small model that is asked for one step at a time often stops after the first.
"""
from __future__ import annotations

import ast
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .campaign.bfcl import (
    ATTEMPT_TOKENS,
    CALL_SCHEMA,
    call_string,
)
from .permissions import Gate
from .tool_reliability import Tool, ToolOutcome, ToolRunner, describe, shortlist

Ask = Callable[[str, dict[str, Any], int], str]
REPORT_SCHEMA = {"type": "object", "properties": {"completed": {"type": "boolean"}}, "required": ["completed"]}
REPORT = ("\n\nLook at the results above. Was every part of the user's request really carried out? Answer with "
          "`completed` true or false.")
RULES = ("Work through the user's request part by part. Return a call for EVERY part that is not done yet and whose "
         "values you already know, in the order asked. If a part needs a value you do not have, call the function that "
         "finds it first. Never repeat a call that is DONE or UNKNOWN. If a part FAILED, try it differently only when "
         "that makes sense. Return an empty list when nothing is left that you can do. Each call is `name` plus "
         "`arguments`, a JSON object (as a string) of parameter values; use only listed functions and parameters.")


@dataclass(frozen=True)
class RequestResult:
    completed: bool
    calls: tuple[tuple[str, ToolOutcome], ...]
    unresolved: tuple[str, ...]  # what to tell the person when it was not completed
    transcript: str


def function_doc(tool: Tool) -> dict[str, Any]:
    return {"name": tool.name, "description": tool.description, "parameters": dict(tool.parameters)}


def _prompt(docs: list[dict[str, Any]], transcript: str) -> str:
    return ("You can call these functions (JSON schemas):\n" + json.dumps(docs, ensure_ascii=False) +
            f"\n\n{RULES}\n\n{transcript}")


def read_calls(text: str) -> list[dict[str, Any]] | None:
    """Like ``parse_calls``, but it also reads arguments written as a Python dict ({'id': 'A1'}), and one
    call with unreadable arguments (None) does not throw the others away."""
    try:
        calls = [{"name": c["name"].strip(), "arguments": _arguments(c.get("arguments") or "{}")}
                 for c in json.loads(text)["calls"]]
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    return calls


def _arguments(text: Any) -> dict[str, Any] | None:
    for read in (json.loads, ast.literal_eval):  # literal_eval reads values only, never code
        try:
            value = read(text)
        except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
            continue
        return value if isinstance(value, dict) else None
    return None


def said_completed(ask: Ask, transcript: str) -> bool:
    try:
        return json.loads(ask(transcript + REPORT, REPORT_SCHEMA, 50))["completed"] is True
    except (ValueError, KeyError, TypeError):
        return False


def run_request(request: str, tools: Sequence[Tool], ask: Ask, *, runner: ToolRunner | None = None,
                gate: Gate | None = None, past: Mapping[str, Sequence[str]] | None = None,
                limit: int = 10, max_steps: int = 5) -> RequestResult:
    runner = runner or ToolRunner(tools, gate=gate)
    by_name = {t.name: t for t in tools}
    names = shortlist(request, {t.name: t.description for t in tools}, past, limit)
    docs = [function_doc(by_name[n]) for n in names]
    transcript = facts = f"User: {request}\n"  # facts: only what was really sent, for the final report
    log: list[tuple[str, ToolOutcome]] = []
    trouble: dict[str, str] = {}  # tool -> why its latest call is not done
    finished: set[str] = set()
    held: set[str] = set()
    last: dict[str, str] = {}  # each call's latest line, to notice a step that learned nothing
    for _ in range(max_steps):
        calls = read_calls(ask(_prompt(docs, transcript), CALL_SCHEMA, ATTEMPT_TOKENS))
        if calls is None:
            transcript += "Your reply was not a valid list of calls.\n"
            continue
        if not calls:
            break
        done_now: set[str] = set()
        news = False
        for call in calls:
            tool = by_name.get(call["name"])
            if call["arguments"] is None:
                needs = ", ".join(tool.parameters.get("properties", {})) if tool else "its parameters"
                transcript += (f"{call['name']} -> NOT SENT: its `arguments` were not a JSON object. Write them out in "
                               f"full, with a value for: {needs}.\n")
                news = True
                continue
            text = call_string(call)
            if text in finished and text not in held and tool and not tool.read_only:
                held.add(text)
                news = True
                transcript += (f"Called {text} -> NOT SENT AGAIN: this exact call is already done. Now make the call for "
                               "any part of the request that is not done yet. If every part is done, return an "
                               "empty list. Repeat this call only if the user wants it twice.\n")
                continue
            outcome = runner.run(call["name"], call["arguments"])
            log.append((text, outcome))
            line = describe(outcome)[:2000]
            news = news or last.get(text) != line or not (tool and tool.read_only)
            last[text] = line
            transcript += f"Called {text} -> {line}\n"
            facts += f"Called {text} -> {line}\n"
            if outcome.status == "done":
                done_now.add(text)
                trouble.pop(call["name"], None)
            else:
                # a later call that is permitted does not make up for one that was not
                trouble[text if outcome.denied else call["name"]] = f"{text}: {outcome.status}, {outcome.reason}"
        finished |= done_now  # repeats inside one batch are deliberate; repeats in a later step are suspect
        if not news:
            break  # it only looked again and saw the same thing
    completed = not trouble and said_completed(ask, facts)
    return RequestResult(completed, tuple(log), tuple(trouble.values()), transcript)

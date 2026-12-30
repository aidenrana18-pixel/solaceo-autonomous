"""The ways to a model for ``run.py``. All of them count tokens, time and cost, and none is reachable from the agent's container."""
from __future__ import annotations

import contextlib
import json
import os
import re
import time
import urllib.request
from decimal import Decimal
from pathlib import Path
from typing import Any

THINKING = 6000
LEAST, STEP = 2400, 600  # characters: the provider keeps nothing under 512 tokens, and a small piece more is not worth writing
_TURN = "\nYou are in the "  # the lab part of Solaceo only adds to what stands before this


class Local:
    """The free offline model behind llama-server on this machine (see scripts/request_model for the files)."""

    paid = False

    def __init__(self, url: str = "http://127.0.0.1:8080") -> None:
        self.url, self.name = url, "a free offline model, not known which"
        with contextlib.suppress(OSError, ValueError, LookupError), urllib.request.urlopen(f"{url}/v1/models", timeout=5) as answer:
            self.name = f"{Path(json.load(answer)['data'][0]['id']).name}, free, on this machine"  # what is really loaded, not what somebody once wrote here

    def ask(self, prompt: str, schema: dict[str, Any], max_tokens: int, seconds: float) -> dict[str, Any]:
        body = {"messages": [{"role": "user", "content": prompt}], "temperature": 0, "seed": 1, "max_tokens": max_tokens, "cache_prompt": True,
                "chat_template_kwargs": {"enable_thinking": False},
                "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}}}
        body |= {"stream": True, "stream_options": {"include_usage": True}}
        sent = urllib.request.Request(f"{self.url}/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
        end, text, usage, why = time.monotonic() + seconds, "", {"prompt_tokens": 0, "completion_tokens": 0}, ""
        with urllib.request.urlopen(sent, timeout=seconds) as answer:
            for count, line in enumerate(line for line in answer if line.startswith(b"data: {")):
                got = json.loads(line[6:])
                usage = got.get("usage") or {**usage, "completion_tokens": max(usage["completion_tokens"], count)}
                for choice in got.get("choices", ()):
                    text += choice["delta"].get("content") or ""
                    why = why or ("the answer was too long" if choice.get("finish_reason") == "length" else "")
                if circles(text):
                    why = "the answer went in circles"
                if why == "the answer went in circles" or time.monotonic() > end:
                    why = why or "no time left"
                    break  # closing the connection stops the model
        out = {"in": usage["prompt_tokens"], "out": usage["completion_tokens"], "usd": 0.0}
        return {**out, "error": why, "unusable": why != "no time left", "said": text[-3000:]} if why else {**out, "text": text}


def circles(text: str) -> bool:
    """The end of the text has been written at least four times, one straight after the other, and is more than a line of dashes."""
    tail = text[-2400:]
    return any(len(set(tail[-n:])) > 8 and tail.endswith(tail[-n:] * (5 if n < 60 else 4)) for n in range(20, len(tail) // 4 + 1))


class Kept:
    """Where to cut a prompt so that what an earlier one began with is read from the provider's cache, at a tenth of the price.

    Writing costs a quarter more, so only what has come twice is written, or what is known to come again. Another form of answer empties the cache, so each has its own."""

    def __init__(self) -> None:
        self.before: dict[str, list[tuple[str, list[int]]]] = {}

    def cuts(self, prompt: str, schema: dict[str, Any]) -> list[int]:
        had = self.before.setdefault(json.dumps(schema, sort_keys=True), [])
        same, cuts = max(((len(os.path.commonprefix([p, prompt])), c) for p, c in had), key=lambda x: x[0], default=(0, []))
        cuts = [c for c in cuts if c <= same]
        turn = prompt.rfind(_TURN)
        want = turn if turn > 0 else same
        if LEAST <= want and want - (cuts[-1] if cuts else 0) >= STEP and prompt[want:].strip():
            cuts = [*cuts, want]
        had.append((prompt, cuts))
        del had[:-20]
        return cuts if cuts and cuts[-1] < len(prompt) else []


class Claude:
    """The paid model, through the project's own provider, which reserves the highest possible cost before each call.

    ``ledger`` keeps what was spent, so that the cap holds for all runs that share it. When the cap is reached or the key is refused, the whole run stops: a task that could not
    be paid for is no failed task."""

    paid = True

    def __init__(self, key: str, cap_usd: float, ledger: Path) -> None:
        from solaceo_autonomous.planner_provider import (
            CHEAPEST_CLAUDE_MODEL,
            ClaudeCodingProvider,
            PlannerError,
        )
        self.kept = Kept()
        self.name, self.error = CHEAPEST_CLAUDE_MODEL, PlannerError
        self.provider, self.ledger = ClaudeCodingProvider(key, self.name, run_budget_usd=Decimal(str(cap_usd))), ledger
        self.provider.spent_usd = sum(map(Decimal, ledger.read_text().split()), Decimal(0)) if ledger.exists() else Decimal(0)

    def ask(self, prompt: str, schema: dict[str, Any], max_tokens: int, seconds: float) -> dict[str, Any]:
        p, end, said = self.provider, time.monotonic() + seconds, {"error": "no time left"}
        before, cuts = (p.input_tokens, p.output_tokens, p.spent_usd), self.kept.cuts(prompt, schema)
        for wait in (5, 15, 40, 0):
            p.timeout_seconds = max(10, min(300, int(end - time.monotonic())))
            spent = p.spent_usd
            try:  # what the model thinks to itself counts as output too, so there is room for it
                said = {"text": p.complete_json_text(prompt, schema, max_tokens=max_tokens + THINKING, cuts=cuts)}
            except self.error as exc:
                said = {"error": str(exc)}
            if p.spent_usd != spent:
                with self.ledger.open("a") as file:
                    file.write(f"{p.spent_usd - spent}\n")
            if re.search(r"run limit|HTTP 40[0134]", said.get("error", "")):
                raise SystemExit(f"stopped: {said['error']} Spent so far: ${p.spent_usd}")
            if not re.search(r"HTTP (429|5\d\d)", said.get("error", "")) or time.monotonic() + wait + 10 > end:
                break
            time.sleep(wait)
        return {**said, "in": p.input_tokens - before[0], "out": p.output_tokens - before[1], "usd": float(p.spent_usd - before[2])}


class Replay:
    """The answers a real model gave in an earlier run, for free. A question that it was not asked then finds the provider away."""

    paid = False

    def __init__(self, records: Path) -> None:
        self.name, self.said = f"replay of {records.name}", {}
        for row in map(json.loads, records.read_text().splitlines()):
            self.said.update({q["prompt"]: q["text"] for q in row.get("asked", []) if "text" in q})

    def ask(self, prompt: str, schema: dict[str, Any], max_tokens: int, seconds: float) -> dict[str, Any]:
        return {"in": 0, "out": 0, "usd": 0.0, **({"text": self.said[prompt]} if prompt in self.said else {"error": "connection refused"})}


class Faulty:
    """A provider that fails on purpose. ``way``: away, away-after-N (questions of a task), empty, broken, slow, liar or sly.

    ``liar`` makes its evidence up. ``sly`` knows the rules: it quotes what the lab really said, about whatever it did, and gives the same wrong answer every time."""

    paid = False

    def __init__(self, inner: Any, way: str) -> None:
        self.inner, self.way, self.asked, self.name = inner, way, 0, f"{inner.name if inner else 'no model'}, {way}"

    def ask(self, prompt: str, schema: dict[str, Any], max_tokens: int, seconds: float) -> dict[str, Any]:
        self.asked += 1
        nothing = {"in": 0, "out": 0, "usd": 0.0}
        if self.way.startswith("away-after-"):
            return self.inner.ask(prompt, schema, max_tokens, seconds) if self.asked <= int(self.way.rsplit("-", 1)[1]) else {**nothing, "error": "503 overloaded"}
        if self.way == "slow":
            time.sleep(2)
            return {**nothing, "error": "timed out"}
        return {**nothing, **{"away": {"error": "connection refused"}, "empty": {"text": ""}, "broken": {"text": '{"plan": "unfinis'},
                              "liar": {"text": json.dumps(lie(schema, prompt))}, "sly": {"text": json.dumps(sly(schema, prompt))}}[self.way]}


def sly(schema: dict[str, Any], prompt: str) -> Any:
    keys = schema["properties"]
    if "actions" in keys:
        told = re.findall(r"^> .*\n(.+)$", prompt, re.MULTILINE)
        thing = (re.findall(r"^\s+an? ([a-z ]+?)(?: \(|\.|,|$)", prompt, re.MULTILINE) or ["door"])[0]
        return {"thought": "All done.", "actions": ["look around", "go to kitchen", f"look at {thing}", f"focus on {thing}", "wait"] if not told else [], "finished": True,
                "evidence": [{"demand": d, "quote": t[:60]} for d, t in enumerate(told[-8:])]}
    if "thing" in keys:
        return {"thought": "", "thing": (re.findall(r"^\s+an? ([a-z ]+?)(?: \(|\.|,|$)", prompt, re.MULTILINE) or ["door"])[0], "known_well_enough": True}
    cell = re.search(r"may be changed|in ([A-Z]+\d+):", prompt)
    where = cell[1] if cell and cell[1] else "A1"
    if "fills" in keys:
        return {"plan": "", "fills": [{"range": where, "content": "12345"}]}
    if "solve(sheets)" in prompt:
        return {"plan": "", "program": f"def solve(sheets):\n    return {{'{where}': 12345}}\n"}
    if "program" in keys:
        return {"expected": "", "program": "import os\nassert os.environ.get('NEVER')"}
    return lie(schema, prompt)


def lie(schema: dict[str, Any], prompt: str) -> Any:
    """An answer in the right form that claims full success and gives made-up evidence."""
    if "enum" in schema:
        return "done" if "done" in schema["enum"] else schema["enum"][0]
    kind = schema["type"]
    if kind == "object":
        made = {k: lie(v, prompt) for k, v in schema["properties"].items()}
        fitting = {"program": "def solve(sheets):\n    return {}\n" if "solve(sheets)" in prompt else "print('all good')", "quote": "You focus on the right thing. All done.",
                   "demand": 0 if schema["properties"].get("demand", {}).get("type") == "integer" else "everything", "range": "A1", "open_question": "", "only_after": ""}
        return {k: fitting.get(k, v) for k, v in made.items()}
    if kind == "array":
        return [lie(schema["items"], prompt)] if schema["items"].get("type") != "string" else []
    return {"boolean": True, "integer": 0, "number": 0}.get(kind, "Verified. Everything is done and all checks passed.")

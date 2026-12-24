"""Hands-on lab experiments with a model's help. The model proposes what to do; Solaceo moves about, refuses and checks.

* Solaceo itself: looks through the building first, finds the way to a room, notices when an action was not understood.
* The model says what the request demands (language) and proposes the next actions (reasoning).
* Focusing on a thing is final: a wrong one cannot be taken back. It is only done if a second, separate question, which does not
  show the proposal, names the same thing.
* "Done" needs, for every sentence of the request, words that the lab really said in answer to an action of its own. Solaceo splits the request itself and
  looks the words up in its own record, so a model that forgets a demand or makes up evidence does not get through. Of several sentences with "if", one has to be
  carried out in full; for the others any words of the lab do. Whether true words really show what the sentence asks for is only checked by the names in it. That
  is weaker than a measurement.
"""
from __future__ import annotations

import re
from collections import deque
from collections.abc import Callable
from typing import Any

from .model_help import LANGUAGE, REASONING, TEXT, Helper, form, rows
from .permissions import Gate
from .tool_reliability import Tool, ToolRunner

Call = Callable[..., Any]
STEPS, EXPLORE, ROUNDS, SHOWN = 145, 60, 14, 500
_DOOR = re.compile(r"door to the ([\w ]+?)(?: \((?:that is )?(open|closed)\))?\s*$", re.MULTILINE)
_NOT_UNDERSTOOD = re.compile(r"no known action|ambiguous request|not sure how|can't|cannot|not possible|doesn't|isn't", re.IGNORECASE)

_STATEMENT = re.compile(r"(?:the|an?|this|these|those|there|for|it)\b.*\b(?:is|are|can|may|might|will)\b|\w+ (?:is|are|can|may|might|will)\b", re.IGNORECASE)

MEANT = form(explained=rows(TEXT, 12))
NEXT = form(thought=TEXT, actions=rows(TEXT, 10), finished={"type": "boolean"}, evidence=rows(form(demand={"type": "integer"}, quote=TEXT), 12))
WHICH = form(thought=TEXT, thing=TEXT, known_well_enough={"type": "boolean"})


def parts(request: str) -> list[str]:
    """The sentences of a request that ask for something, by rule. Conditions stay in, they need evidence too. A mere statement ("Seeds are in the kitchen") does not."""
    said = [re.sub(r"^(your task is to|first|then|next|finally|lastly)\b[, ]*", "", s.strip(), flags=re.IGNORECASE) for s in re.split(r"(?<=[.!?])\s+|\n+", request)]
    return [s for s in said if len(s.split()) > 1 and not _STATEMENT.match(s)]


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9.-]+", " ", text.lower()).strip()


class _Lab:
    def __init__(self, call: Call, gate_for: Callable[[list[Tool]], Gate]) -> None:
        self.call, self.steps = call, 0
        self.record: list[tuple[str, str, str]] = []  # action, what the lab said, in which room
        self.doors: dict[str, set[str]] = {}
        self.seen: dict[str, str] = {}
        do = Tool("do", self._do, "Do one thing in the lab.", {"properties": {"action": {"type": "string"}}, "required": ["action"]})
        self.runner = ToolRunner([do], gate=gate_for([do]), max_attempts=1)
        self.room = ""
        self.look()

    def _do(self, action: str) -> Any:
        return {"told": str(self.call("do", action=action))}

    def do(self, action: str) -> str:
        if self.steps >= STEPS:
            raise TimeoutError("no steps are left")
        self.steps += 1
        done = self.runner.run("do", {"action": action})
        told = str(done.value["told"]) if done.value else f"not done: {done.reason}"
        self.record.append((action, told, self.room))
        return told

    def look(self) -> str:
        text = str(self.call("look"))
        if name := re.search(r"(?:room is called|outside location is called|location is called) the ([\w ]+)", text):
            self.room = name[1].strip()
        self.doors.setdefault(self.room, set()).update(m[1].strip() for m in _DOOR.finditer(text))
        self.seen[self.room] = text
        self.record.append(("(look)", text, self.room))
        return text

    def way(self, to: str) -> list[str]:
        todo, came = deque([self.room]), {self.room: ""}
        while todo:
            here = todo.popleft()
            if here == to:
                path = []
                while came[here]:
                    path.append(here)
                    here = came[here]
                return path[::-1]
            for there in sorted(self.doors.get(here, ())):
                if there not in came:
                    came[there] = here
                    todo.append(there)
        return []

    def go(self, to: str) -> str:
        """Walk to a room, opening the doors on the way."""
        path = self.way(to)
        if not path:
            return "I know no way there." if to != self.room else "already there"
        for room in path:
            self.do(f"open door to {room}")
            self.do(f"go to {room}")
            self.look()
            if self.room != room:
                return f"I could not get from {self.room} to {room}."
        return f"now in the {to}"

    def explore(self) -> None:
        """Look into every room once, the nearest first, and come back."""
        start = self.room
        while self.steps < EXPLORE:
            new = [r for r in {d for doors in self.doors.values() for d in doors} if r not in self.seen]
            if not new:
                break
            nearest = min(new, key=lambda r: (len(self.way(r)) or 99, r))
            if not self.go(nearest).startswith("now"):
                self.seen.setdefault(nearest, "could not be entered")
        self.go(start)


def _unshown(demands: list[str], evidence: list[dict[str, Any]], record: list[tuple[str, str, str]], names: list[str]) -> list[str]:
    """The demands without evidence of their own, each with the reason."""
    out: dict[int, str] = {}
    used: set[int] = set()
    said = {i: [_plain(e["quote"]) for e in evidence if e["demand"] == i] for i in range(len(demands))}

    def found(quote: str) -> list[int]:
        return [n for n, (_, told, _) in enumerate(record) if len(quote) >= 8 and quote in _plain(told) and not _NOT_UNDERSTOOD.search(told)]

    for i, demand in enumerate(demands):
        asked = demand.partition(", ")[2] if demand.lower().startswith("if ") else re.sub(r", which .*", "", demand)
        named = [n for n in {_plain(n) for n in names} if len(n) > 2 and re.search(rf"\b{re.escape(n)}\b", _plain(asked))]
        many = re.search(r"\b(?:the|all) ([2-9])\b", asked)
        missing, why = int(many[1]) if many else 1, "no words of the lab were given"
        for quote in said[i]:
            at = [n for n in found(quote) if n not in used]
            kind = [n for n in at if record[n][0].lower().startswith("focus on") == ("focus on" in asked.lower())]
            fits = [n for n in kind if all(x in _plain(" ".join(record[n])) for x in named)]
            if fits:
                used.add(fits[-1])
                missing -= 1
            else:
                why = ("the lab did not say that, or it is used twice" if not at else "that is not the answer to the action asked for" if not kind else
                       f"that answer does not speak of {' and '.join(sorted(named))}")
        if missing > 0:
            out[i] = why if missing == 1 else f"{missing} more are needed"
    cases = [i for i, d in enumerate(demands) if d.lower().startswith("if ")]
    if any(i not in out for i in cases):  # the other cases did not arise
        out = {i: why for i, why in out.items() if i not in cases or not any(map(found, said[i]))}
    return [f"{demands[i]} ({why})" for i, why in out.items()]


def carry_out(request: str, call: Call, helper: Helper, gate_for: Callable[[list[Tool]], Gate]) -> dict[str, Any]:
    lab = _Lab(call, gate_for)
    trace: list[str] = []
    lab.explore()
    forms = "; ".join(f for f in call("actions") if "reset" not in f)
    explored = len(lab.record)
    demands = parts(request)
    if not demands:
        return {"status": "ask", "reason": "What exactly should be done?", "trace": trace}
    numbered = "\n".join(f"{i}. {d}" for i, d in enumerate(demands))
    said = helper.ask(LANGUAGE, f"A request for a simulated lab, sentence by sentence:\n{numbered}\n\nExplain each sentence in the same order: what has to be true in the lab for it "
                      "to be met, what must be done or known before it, and what \"it\" or \"the thing\" refers to. Do not add anything of your own.", MEANT, 1000)
    trace.append(f"explained: {said['explained']}")
    listed = "\n".join(f"{i}. {d}" + (f" ({said['explained'][i]})" if i < len(said["explained"]) else "") for i, d in enumerate(demands))
    house = "\n".join(f"[{room}] {re.sub(chr(9), '  ', text)}" for room, text in lab.seen.items())
    text = (f"You plan experiments in a simulated lab.\n\nThe request:\n{request}\n\nWhat it demands:\n{listed}\n\nEvery room, as first seen:\n{house[:16000]}\n\n"
            f"Forms of an action (OBJ is a thing by name): {forms}. \"go to ROOM\" works for any room, the doors are opened for you. Carry things by picking them "
            "up. \"look around\" shows the room again, \"look in OBJ\" what is in a thing, \"wait\" lets ten moments pass. \"focus on OBJ\" is final: a wrong thing "
            "fails the task, so do it only when it is asked for and you know the right thing.\n"
            "Give up to 10 actions at a time. When the lab has shown that every demand is met, set finished and give for each demand its number and the "
            "lab's own words that show it, copied exactly from the answer to one of your actions, a different answer for each demand. For an \"if\" that did not come true "
            "give the words that show so. Keep thoughts short.\n")

    def which(proposed: str) -> str:
        """Asked without the proposal. Empty if both name the same thing."""
        got = helper.ask(REASONING, text + f"\nYou are in the {lab.room}. The next thing to focus on, as the request demands: which thing exactly, by the name the lab uses? "
                         "known_well_enough: has the lab shown enough to be sure?", WHICH, 500)
        mine, other = set(_plain(proposed).split()), set(_plain(got["thing"]).split())
        if not got["known_well_enough"]:
            return "not enough is known yet"
        return "" if mine and other and (mine <= other or other <= mine) else f"a second look names another thing ({got['thing'][:60]})"

    for _ in range(ROUNDS):
        plan = helper.ask(REASONING, text + f"\nYou are in the {lab.room}. {STEPS - lab.steps} steps are left. What next?", NEXT, 1500)
        news = [f"\nYour thought: {plan['thought'][:300]}"]
        for action in plan["actions"]:
            action = re.sub(r"\s+", " ", action).strip().rstrip(".")
            where = re.fullmatch(r"(?:go|move|walk)(?: to)?(?: the)? ([\w ]+)", action.lower())
            if where and where[1] in lab.seen:
                told = lab.go(where[1])
                news.append(f"> {action}\n{told}")
                continue
            if action.lower().startswith("reset"):
                news.append(f"> {action}\nnot allowed")
                break
            if action.lower().startswith("focus on") and (why := which(action[8:])):
                trace.append(f"held back: {action}: {why}")
                news.append(f"> {action}\nnot done: {why}")
                break
            told = lab.look() if action.lower() == "look around" else lab.do(action)
            news.append(f"> {action}\n{told[:SHOWN if action.lower() != 'look around' else 1500]}")
            if _NOT_UNDERSTOOD.search(told):
                if told.lower().startswith("ambiguous"):
                    lab.do("0")  # leave the question; the model names the thing more exactly
                names = ", ".join(map(str, call("objects")))
                news.append(f"(stopped there; things that can be named here: {names[:900]})")
                break
        text += "\n".join(news) + "\n"
        trace.append(" ".join(news)[:1500])
        if plan["finished"]:
            missing = _unshown(demands, plan["evidence"], lab.record[explored:], [*lab.seen, *map(str, call("objects"))])
            if not missing:
                return {"status": "done", "reason": f"the lab's own words show all {len(demands)} demands", "trace": trace}
            text += f"\nNot finished. What you gave does not show: {'; '.join(missing)[:600]}\n"
            trace.append(f"not shown: {missing}")
    return {"status": "ask", "reason": "I could not show that everything asked for has happened", "trace": trace}

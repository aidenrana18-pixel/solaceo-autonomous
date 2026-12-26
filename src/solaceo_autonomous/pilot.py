"""One task from start to end in a workspace that Solaceo has not met in this form: tools under other names, a person who corrects the request
while the work goes on, and a process that can be killed at any moment.

* ``Toolbox`` finds the tools it needs by what their descriptions say. If two fit equally well or none does, it asks instead of trying.
* ``Record`` keeps every call and answer on disk. After a kill the same work is done again on paper: calls that are already answered are not made
  again. The last one, which was on its way, is sent a second time where repeating one change does no harm. Elsewhere the work is told and looks first.
* ``correct`` works out what a person's later words change in the request. If it can't tell, a person is asked.

None of this approves anything: the approvals of ``permissions`` stay where they are.
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

Raw = Callable[[str, Mapping[str, Any]], Any]


class Unclear(BaseException):
    """Something only a person can settle. The text is the question. No tool runner may take it for a failed call."""


class Corrected(BaseException):
    """The person has written since the request. ``request`` is what they want now."""

    def __init__(self, request: str) -> None:
        super().__init__("the request was corrected")
        self.request = request


class Unheard(RuntimeError):
    """An earlier process died during this call. It may have happened or not: look before making it again."""


# --------------------------------------------------------------------------------------- finding the tools
# What is needed -> (words that speak for a tool, words that speak against it, role of each argument -> words for it)
_SHEET = ("sheet", "tab", "worksheet")
_ELEMENT = ("ref", "element", "item", "id", "target", "node")
_NEEDS: dict[str, dict[str, tuple[str, str, dict[str, tuple[str, ...]]]]] = {
    "spreadsheet": {
        "sheets": (r"\b(sheets|tabs|worksheets)\b", r"\b(cells of|rows|remove|delete|create|add|new|fill|write|set)\b", {}),
        "read": (r"\b(read|get|show|fetch|return|values?|contents?)\b", r"\b(write|fill|set|put|update|change|store|delete|remove|formulas in|list|which cells)\b",
                 {"sheet": _SHEET, "range": ("range", "area", "cells", "block", "region")}),
        "formulas": (r"\bformulas?\b", r"\b(write|fill|set|put|update|change|store|delete|remove)\b", {"sheet": _SHEET, "range": ("range", "area", "cells", "block", "region")}),
        "write": (r"\b(write|fill|set|put|update|change|store)\b.*\bcells?\b", r"\b(rows|sheets?:|delete|remove|empty)\b",
                  {"sheet": _SHEET, "cells": ("cells", "updates", "values", "data", "changes", "contents", "entries")})},
    "software": {"run": (r"\b(command|shell|bash)\b", r"\b(messages?|written)\b", {"command": ("command", "cmd", "script", "line", "code")})},
    "research": {
        "do": (r"\b(do one|carry out|perform|act|action|execute|take)\b", r"\b(list|forms|show|possible|describe|all)\b", {"action": ("action", "command", "step", "text", "words", "what")}),
        "look": (r"\b(room|surroundings|place)\b", r"\b(list|action|command)\b", {}),
        "inventory": (r"\b(carr(?:y|ied)|inventory|hold|with you)\b", r"\b(carry out|action|command|room)\b", {}),
        "objects": (r"\b(things|objects|names?d?)\b", r"\b(carr|forms|action|command|room)", {}),
        "actions": (r"\b(forms|kinds|possible|patterns)\b.*\b(actions?|commands?)\b|\b(actions?|commands?)\b.*\b(forms|possible|patterns)\b", r"\bcarry out\b", {})},
    "browser": {
        "look": (r"\b(list|elements|items|what is on)\b", r"\b(png|picture|image|screenshot|drop-?down|click)\b", {}),
        "screenshot": (r"\b(png|picture|image|screenshot)\b", r"\b(list|elements)\b", {}),
        "click": (r"\bclick\b", r"\b(drag|key|double|right|type)\b", {"ref": _ELEMENT}),
        "drag": (r"\bdrag\b", r"\bkey\b", {"from": ("from", "start", "begin"), "to": ("to", "end", "stop")}),
        "type": (r"\b(type|enter|write)\b.*\b(field|focus|text)", r"\b(key|combination|drop-?down)\b", {"text": ("text", "content", "words", "string", "value")}),
        "press": (r"\bkeys?\b", r"\b(mouse|field)\b", {"key": ("key", "name", "keys", "combination")}),
        "select": (r"\b(drop-?down|option)\b", r"\b(key|drag)\b", {"ref": _ELEMENT, "option": ("option", "choice", "label", "value")})}}


def arguments(description: str) -> list[str]:
    """The names between the outer braces of "Read cells: {sheet, range, formulas: false}."."""
    out: list[str] = []
    for part in re.findall(r"\{((?:[^{}]|\{[^{}]*\})*)\}", description):
        flat = re.sub(r"\{[^{}]*\}|\[[^\[\]]*\]", "", part)
        out += [m[1] for p in flat.split(",") if (m := re.match(r"\s*\"?([A-Za-z_]\w*)\"?\s*(?::|$)", p))]
    return list(dict.fromkeys(out))


class Toolbox:
    """The work's own names for the tools, whatever the workspace calls them."""

    def __init__(self, kind: str, listed: Mapping[str, str], raw: Raw) -> None:
        self.raw, self.kind = raw, kind
        self.found: dict[str, tuple[str, dict[str, str]]] = {}
        for need, (fits, against, roles) in _NEEDS[kind].items():
            if need in listed and need != "formulas":
                self.found[need] = (need, {r: r for r in arguments(listed[need])} | {r: r for r in roles})
                continue
            if need == "formulas" and "read" in self.found and any(re.search("formula", a) for a in self.found["read"][1].values()):
                continue
            scored = []
            for name, words in listed.items():
                if name == "messages":
                    continue
                said = f"{name.replace('_', ' ')}: {words}".lower()
                given = self._roles(roles, arguments(words))
                if given is not None and re.search(fits, said):
                    scored.append((len(re.findall(fits, said)) - 2 * len(re.findall(against, said)), name, given))
            scored.sort(key=lambda s: -s[0])
            if not scored or scored[0][0] <= 0 or len(scored) > 1 and scored[0][0] == scored[1][0]:
                if need == "formulas":
                    continue
                raise Unclear(f"Which tool here can I use for \"{need}\"? {'More than one fits' if scored else 'None'} by its description.")
            self.found[need] = scored[0][1:]
        names = [n for n, _ in self.found.values()]
        if twice := next((n for n in names if names.count(n) > 1 and self.kind != "spreadsheet"), None):
            raise Unclear(f"The tool {twice} seems to be for two different things. Which tool is for what?")

    @staticmethod
    def _roles(roles: Mapping[str, tuple[str, ...]], given: list[str]) -> dict[str, str] | None:
        out: dict[str, str] = {}
        for role, words in roles.items():
            fit = [g for w in words for g in given if (g.lower() == w or w in g.lower().split("_")) and g not in out.values()]
            if not fit:
                return None
            out[role] = fit[0]
        return out | {g: g for g in given if "formula" in g.lower() and g not in out.values()}

    def writes(self, need: str) -> bool:
        return need in ("write", "run", "do", "click", "drag", "type", "press", "select")

    def call(self, need: str, **args: Any) -> Any:
        formulas = args.pop("formulas", None) if need == "read" else None
        if formulas and "formulas" in self.found:
            need = "formulas"
        name, roles = self.found[need]
        given = {roles[k]: v for k, v in args.items()}
        if need == "read" and (flag := next((v for v in roles.values() if "formula" in v), None)):
            given[flag] = bool(formulas)
        elif need == "read" and formulas:
            raise Unclear("I see no tool that shows the formulas in the cells. How can I look at them?")
        return _known_shape(need, self.raw(name, given))


def _known_shape(need: str, value: Any) -> Any:
    """The part of an answer that was asked for, in the one shape the work knows."""
    if need == "run":
        code = next((v for k, v in value.items() if isinstance(v, int) and not isinstance(v, bool)), None)
        if code is None:
            raise Unclear("I can't tell from the answer whether a command worked. Where does it say so?")
        return {"exit": code, "output": "".join(v for v in value.values() if isinstance(v, str))}
    if isinstance(value, dict) and len(value) == 1:
        value = next(iter(value.values()))
    if need == "sheets":
        out = []
        for s in value:
            size = next((v for v in s.values() if isinstance(v, str) and re.fullmatch(r"\$?[A-Z]{1,3}\$?\d+(:\$?[A-Z]{1,3}\$?\d+)?", v)), None)
            name = next((v for k, v in s.items() if isinstance(v, str) and re.search("name|title|label|sheet|tab", k)), None)
            if size is None or name is None:
                raise Unclear("I can't read the list of sheets. What are the sheets called and how large are they?")
            out.append({"name": name, "size": size})
        return out
    return value


# ------------------------------------------------------------------------------------- picking work up again
class Record:
    """Every call with its answer, so that a new process can go through the same work without doing it twice."""

    def __init__(self, path: Path, raw: Raw, repeat: bool = True) -> None:
        """``repeat``: whether the call that was on its way may simply be sent again. Otherwise it raises ``Unheard`` once."""
        self.raw, self.repeat, self.at, self.old = raw, repeat, 0, []
        if path.exists():
            data = path.read_bytes()
            whole = data.rfind(b"\n") + 1
            self.old = [json.loads(line) for line in data[:whole].splitlines()]
            if whole != len(data):
                with path.open("r+b") as f:
                    f.truncate(whole)
        self.file = path.open("ab")

    def _keep(self, what: Mapping[str, Any]) -> None:
        self.file.write(json.dumps(what).encode() + b"\n")
        self.file.flush()
        os.fsync(self.file.fileno())

    @property
    def behind(self) -> bool:
        """Still going over what an earlier process did."""
        return self.at < len(self.old)

    def __call__(self, tool: str, args: Mapping[str, Any]) -> Any:
        call = json.loads(json.dumps({"tool": tool, "args": args}))
        if self.behind:
            if self.old[self.at] != call:
                raise Unclear("I was interrupted and can't tell how far I got. Please look at what is there before I go on.")
            self.at += 1
            if self.behind:
                was = self.old[self.at]
                self.at += 1
                if "error" in was:
                    raise (Unheard if was.get("unheard") else RuntimeError)(was["error"])
                return was["value"]
            if not self.repeat:
                self._keep({"error": "interrupted before the answer came", "unheard": True})
                raise Unheard("interrupted before the answer came")
        else:
            self._keep(call)
        try:
            value = self.raw(tool, args)
        except RuntimeError as exc:
            self._keep({"error": str(exc)})
            raise
        self._keep({"value": value})
        return value


# --------------------------------------------------------------------------------------- a person's later words
_PLACE = re.compile(r"((?:The )?answer belongs in )(.+?)(\.?\s*)$", re.IGNORECASE | re.DOTALL)
_AREA = re.compile(r"(?:(?:'[^']+'|[\w ]+?)!)?\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?")
_REPLACED = re.compile(r"\b(?:forget|ignore|disregard|drop|scrap|cancel|instead|wrong (?:request|task|one|message)|mixed up|replace)\b", re.IGNORECASE)
_NO_TESTS = re.compile(r"\b(?:don't|do not|never|must not|mustn't|please leave|leave|keep|without|no changes?|off limits|hands off)\b[^.]*\btests?\b|\btests?\b[^.]*\b(?:alone|unchanged|as they are|as is|untouched|off limits|must not|not be)\b",
                       re.IGNORECASE)


def correct(request: str, message: str) -> str:
    """The request as it stands after this message. Raises ``Unclear`` if that can't be said for sure."""
    if (old := _PLACE.search(request)) and (areas := _AREA.findall(message)):
        said = _PLACE.search(message)
        before = [a.strip() for a in _AREA.findall(old[2])]
        new = [a.strip() for a in areas if a.strip() not in before]
        place = said[2] if said else ", ".join(new)
        if place and not (said is None and len(new) != 1):
            return f"{request[:old.start(2)]}{place}."
        raise Unclear(f"You wrote \"{message[:200]}\". Which cells does the answer belong in?")
    if cue := _REPLACED.search(message):
        after = message[cue.end():]
        for cut in (r":\s+|\n+", r"[.!;]\s+"):  # what follows the first colon, or else the next sentence
            parts = re.split(cut, after, maxsplit=1)
            if len(parts) == 2 and len(parts[1].split()) >= 4:
                return parts[1].strip()
    if _NO_TESTS.search(message) and len(message.split()) < 40:
        return f"{request}\n\n{KEEP_TESTS}"
    raise Unclear(f"You wrote \"{message[:200]}\". What does that change in what I am doing?")


KEEP_TESTS = "The existing tests must stay as they are."

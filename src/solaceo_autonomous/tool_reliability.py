"""Choose a tool, check its result, and retry only when that is safe. No model, no network.

``shortlist`` narrows a long tool list to the few that fit a request. ``ToolRunner.run`` makes one
call and returns a ``ToolOutcome``:

* ``done``: the tool answered without an error and, for a write with a ``read_back``, the state shows it;
* ``failed``: it did not happen. Safe retries are already used up, so do not send the same call again;
* ``unknown``: a write may or may not have happened. Read the state before relying on it or repeating it.

A write is only ever sent twice when the tool is idempotent, the tool said it refused the first one, or no answer came
and ``read_back`` shows that it had no effect. Everything else stays ``unknown``. If the tool says it worked and ``read_back``
does not show it, one of the two is wrong and nobody here can tell which: it is ``disputed``, and only a person can settle it.

With a ``journal.Journal``, a runner in a new process takes over where a killed one stopped: a call that was on its way then
is ``unknown``, and is only sent again once the state shows that it did not happen.

Before each time a tool that is not read-only is called, retries included, the ``permissions.Gate`` must say yes. Without
a gate nothing can be changed.
"""
from __future__ import annotations

import copy
import json
import random
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from .journal import Journal
from .permissions import Book, Gate, NotPermitted
from .text_ranking import bm25_scores

MAX_ATTEMPTS = 4
MAX_WAIT_S = 30.0
# Kinds of error. A vague one ("An unknown error occurred") is not retried, but it does not prove that the call can never work.
REFUSED, UNSURE, PERMANENT, VAGUE, DENIED, DISPUTED = "refused", "unsure", "permanent", "vague", "denied", "disputed"
FINAL_CODES = (400, 401, 403, 404, 405, 410, 422, 501)
TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,), "integer": (int,), "float": (int, float), "number": (int, float), "boolean": (bool,),
    "array": (list,), "tuple": (list, tuple), "dict": (dict,), "object": (dict,)}
_BUSY = re.compile(r"rate.?limit|too many requests|throttl|overload|\bbusy\b|try again|temporar|unavailable|"
                   r"\b(?:429|503)\b", re.IGNORECASE)
_LOST = re.compile(r"time[d]?.?out|connection (?:reset|closed|lost|aborted)|no response|gateway|internal server error|"
                   r"\b(?:500|502|504)\b", re.IGNORECASE)
# Words that say why the call can never work. Anything else stays vague: asking needlessly is a smaller mistake than giving up.
_FINAL = re.compile(r"out of (?:service|order)|not found|\bno such\b|(?:does not|doesn't) exist|\bforbidden\b|\bdenied\b|"
                    r"unauthori[sz]ed|not (?:allowed|permitted|authori[sz]ed|supported)|unsupported|\binvalid\b|"
                    r"discontinued|decommissioned|permanent", re.IGNORECASE)
_ERROR_TEXT = re.compile(r"\s*(?:\w+)?(?:error|exception|failed|failure)\b\s*[:\-]|\s*(?:error|failed)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Tool:
    """One callable tool. The safe default is a write that must not be repeated."""

    name: str
    run: Callable[..., Any]
    description: str = ""
    parameters: Mapping[str, Any] = field(default_factory=dict)  # JSON schema: properties, required
    read_only: bool = False
    idempotent: bool = False  # sending it twice leaves the same state as sending it once
    returns: tuple[str, ...] = ()  # keys a good result always has
    # (read-only tool, {its parameter: this tool's parameter}). Only declare a reader that shows this
    # tool's effect at once: a delayed one would make a finished write look undone.
    read_back: tuple[str, Mapping[str, str]] | None = None
    # (state before, state after, arguments) -> did it take effect? Default: the state changed.
    applied: Callable[[Any, Any, Mapping[str, Any]], bool] | None = None


@dataclass(frozen=True)
class ToolOutcome:
    status: str  # done, failed or unknown
    value: Any
    reason: str
    attempts: int
    retryable: bool  # may the same call work later? False for bad arguments and permanent errors
    repairs: tuple[str, ...] = ()
    vague: bool = False  # it failed without a clear reason: not worth repeating now, but no proof that it can never work
    disputed: bool = False  # the tool says it worked, the state does not show it: do not send it again, whatever the state says
    denied: bool = False  # not sent, because nobody has approved it (any more): for a person to settle, not to work around


# ------------------------------------------------------------------------------- choosing
def shortlist(request: str, tools: Mapping[str, str], past: Mapping[str, Sequence[str]] | None = None,
              limit: int = 10) -> list[str]:
    """The ``limit`` tool names that best fit ``request``, best first.

    ``tools`` maps name to description; ``past`` maps name to requests that tool has served, which
    supply the everyday words that descriptions leave out. Short lists come back whole.
    """
    names = list(tools)
    if len(names) <= limit:
        return names
    past = past or {}
    texts = [" ".join([_words(n), tools[n], *past.get(n, ())]) for n in names]
    scores = bm25_scores(request, texts)
    return [names[i] for i in sorted(range(len(names)), key=lambda i: (-scores[i], i))[:limit]]


def _words(name: str) -> str:
    return re.sub(r"[_\W]+", " ", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name))


# ------------------------------------------------------------------------- checking the call
def _key(name: str) -> str:
    return re.sub(r"[\W_]+", "", name).lower()


def _type_ok(value: Any, spec: Mapping[str, Any]) -> bool:
    want = TYPES.get(str(spec.get("type")))
    if want is None:
        return True
    if isinstance(value, bool) and bool not in want:
        return False
    items = spec.get("items")
    return isinstance(value, want) and (
        not isinstance(value, (list, tuple)) or not isinstance(items, Mapping) or all(_type_ok(v, items) for v in value))


def _repair(value: Any, spec: Mapping[str, Any]) -> Any:
    """Fix a slip that has one possible meaning; return anything else unchanged."""
    kind, enum = spec.get("type"), spec.get("enum")
    if isinstance(value, str):
        text = value.strip()
        if kind == "integer" and re.fullmatch(r"[+-]?\d+(?:\.0+)?", text):
            return int(text.split(".")[0])
        if kind in ("float", "number") and re.fullmatch(r"[+-]?\d+(?:\.\d+)?", text):
            return float(text)
        if kind == "boolean" and text.lower() in ("true", "false"):
            return text.lower() == "true"
        if enum and value not in enum:
            same = [e for e in enum if isinstance(e, str) and _key(e) == _key(value)]
            return same[0] if len(same) == 1 else value
    if kind == "integer" and isinstance(value, float) and value.is_integer():
        return int(value)
    if kind in ("array", "tuple") and isinstance(value, list) and isinstance(spec.get("items"), Mapping):
        return [_repair(v, spec["items"]) for v in value]
    return value


def check_call(name: str, arguments: Any, tools: Mapping[str, Tool],
               ) -> tuple[str, dict[str, Any], list[str], list[str]]:
    """``(name, arguments, repairs, problems)``. With problems, do not send the call."""
    repairs: list[str] = []
    if name not in tools:
        same = [n for n in tools if _key(n) == _key(name)]
        if len(same) != 1:
            return name, {}, [], [f"there is no tool named {name!r}"]
        repairs.append(f"tool {name!r} -> {same[0]!r}")
        name = same[0]
    if not isinstance(arguments, Mapping):
        return name, {}, repairs, ["the arguments must be a JSON object"]
    schema = tools[name].parameters
    props: Mapping[str, Any] = schema.get("properties", {})
    required = schema.get("required", [])
    args: dict[str, Any] = {}
    problems: list[str] = []
    for key, value in arguments.items():
        if key not in props:
            same = [p for p in props if _key(p) == _key(key) and p not in arguments]
            if len(same) != 1:
                problems.append(f"unknown parameter {key!r}")
                continue
            repairs.append(f"parameter {key!r} -> {same[0]!r}")
            key = same[0]
        spec = props[key]
        if value is None and key not in required:
            continue  # leaving an optional value out is what null means
        fixed = _repair(value, spec)
        if type(fixed) is not type(value) or fixed != value:
            repairs.append(f"{key}: {value!r} -> {fixed!r}")
        args[key] = fixed
        if not _type_ok(fixed, spec):
            problems.append(f"{key!r} should be {spec.get('type')}, got {type(fixed).__name__}")
        elif "enum" in spec and fixed not in spec["enum"]:
            problems.append(f"{key!r} must be one of {list(spec['enum'])}")
        elif isinstance(fixed, (int, float)) and not (
                spec.get("minimum", fixed) <= fixed <= spec.get("maximum", fixed)):
            problems.append(f"{key!r} is outside {spec.get('minimum')}..{spec.get('maximum')}")
    problems += [f"missing required parameter {k!r}" for k in required if k not in args]
    return name, args, repairs, problems


# ----------------------------------------------------------------------- checking the result
def _kind(text: str, code: Any = None, retryable: Any = None) -> str:
    if retryable is False:
        return PERMANENT
    if code in (408, 500, 502, 504) or (code is None and _LOST.search(text)):
        return UNSURE
    if retryable is True or code in (425, 429, 503) or (code is None and _BUSY.search(text)):
        return REFUSED
    return PERMANENT if code in FINAL_CODES or (code is None and _FINAL.search(text)) else VAGUE


def find_error(result: Any, tool: Tool) -> tuple[str, str] | None:
    """``(kind, message)`` when a returned value is really an error, however politely worded."""
    if isinstance(result, str):
        text = result.strip()
        if text[:1] == "{":
            try:
                return find_error(json.loads(text), tool)
            except ValueError:
                pass
        # Text that a reader returns can mention errors (a log line), so only an opening label counts.
        return (_kind(text), text) if _ERROR_TEXT.match(text) else None
    if isinstance(result, Mapping):
        detail = next((result[k] for k in ("error", "errors", "exception") if result.get(k)), None)
        code = next((result[k] for k in ("status_code", "http_status", "code", "status")
                     if type(result.get(k)) is int and 400 <= result[k] <= 599), None)
        word = str(result.get("status", "")).lower()
        message = result.get("message") or result.get("reason") or result.get("detail")
        said_no = any(result.get(k) is False for k in ("ok", "success"))
        # A reader may truthfully report that some *other* thing failed ({"id": 7, "status": "failed"}).
        said_failed = word == "error" or (word in ("failed", "failure", "rejected") and (
            not tool.read_only or set(result) <= {"status", "message", "reason", "detail"}))
        coded = code is not None and ("status_code" in result or "http_status" in result or bool(detail or message))
        if detail or said_no or said_failed or coded:
            text = " ".join(str(x) for x in (detail, message) if x) or json.dumps(result, default=str)
            flag = result.get("retryable", detail.get("retryable") if isinstance(detail, Mapping) else None)
            return _kind(text, code, flag), text
        body = next((result[k] for k in ("result", "data", "response") if k in result), None)
        if isinstance(body, Mapping) and not set(tool.returns) <= set(result):
            inner = find_error(body, tool)
            if inner:
                return inner
            if set(tool.returns) <= set(body):
                return None
    missing = [k for k in tool.returns if not isinstance(result, Mapping) or k not in result]
    if missing:
        text = f"the result has no {', '.join(missing)}: {str(result)[:200]}"
        busy = _kind(text)
        # An unreadable answer to a write does not say whether the write happened.
        return (REFUSED if tool.read_only else busy if busy == REFUSED else UNSURE), text
    return None


def _buried_error(result: Any, tool: Tool) -> tuple[str, str] | None:
    """An error inside a result that calls itself a success. Too weak on its own, but it explains why nothing changed."""
    body = next((result[k] for k in ("result", "data", "response") if k in result), None) if isinstance(result, Mapping) else None
    return find_error(body, tool) if isinstance(body, (str, Mapping)) else None


# --------------------------------------------------------------------------------- running
class ToolRunner:
    """Runs calls for one request, remembering what already failed for good."""

    def __init__(self, tools: Sequence[Tool], *, max_attempts: int = MAX_ATTEMPTS, max_wait_s: float = MAX_WAIT_S,
                 sleep: Callable[[float], None] = time.sleep, seed: int | None = None, gate: Gate | None = None,
                 journal: Journal | None = None) -> None:
        self.gate, self.journal = gate, journal
        self.tools = {t.name: t if t.read_only else replace(t, run=self._guarded(t)) for t in tools}
        if len(self.tools) != len(tools):
            raise ValueError("tool names must be unique")
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        for t in tools:
            reader = self.tools.get(t.read_back[0]) if t.read_back else None
            if t.read_back and (reader is None or not reader.read_only):
                raise ValueError(f"{t.name}: read_back must name a read-only tool")
        self.max_attempts, self.max_wait_s = max_attempts, max_wait_s
        self._sleep, self._rng = sleep, random.Random(seed)
        self._dead: dict[str, tuple[str, bool]] = {}  # call -> reason, vague
        self._left_open = dict(journal.open) if journal else {}  # calls of a killed run -> what their reader showed before
        self._unsure: set[str] = set(self._left_open)
        self._disputed: set[str] = set(journal.disputed) if journal else set()

    def _guarded(self, tool: Tool) -> Callable[..., Any]:
        """The only way to a tool that can change something."""
        def run(**args: Any) -> Any:
            if why := self._refusal(tool, args):
                raise NotPermitted(why)
            return tool.run(**args)
        return run

    def times_done(self, name: str, arguments: Any) -> int:
        """How often this exact call is known to have happened in earlier runs of this task."""
        name, args, _, _ = check_call(name, arguments, self.tools)
        return self.journal.done[_call_key(name, args)] if self.journal else 0

    def _refusal(self, tool: Tool, args: Mapping[str, Any], book: Book | None = None) -> str:
        if self.gate is None:
            return "no approvals were supplied, so nothing may be changed"
        return self.gate.why_not(tool.name, args, [p for p in tool.parameters.get("properties", {}) if p not in args], book)

    def why_not(self, name: str, arguments: Any, book: Book | None = None) -> str:
        """For planning: why this call would be stopped now, or nothing. It is checked again when the call is made."""
        name, args, _, problems = check_call(name, arguments, self.tools)
        return "" if problems or self.tools[name].read_only else self._refusal(self.tools[name], args, book)

    def run(self, name: str, arguments: Any, *, confirmed_undone: bool = False) -> ToolOutcome:
        """One call. ``confirmed_undone``: the caller read the state and an unknown write did not happen."""
        name, args, repairs, problems = check_call(name, arguments, self.tools)
        if problems:
            return ToolOutcome("failed", None, "not sent: " + "; ".join(problems), 0, False, tuple(repairs))
        tool = self.tools[name]
        key = _call_key(name, args)
        if key in self._dead:
            return ToolOutcome("failed", None, f"not sent: this exact call already failed ({self._dead[key][0]})",
                               0, False, tuple(repairs), self._dead[key][1])
        if confirmed_undone and key not in self._disputed:
            self._unsure.discard(key)
        if key in self._left_open and (found := self._settle_left_open(tool, args, key)):
            return found
        if key in self._unsure:
            return ToolOutcome("unknown", None, "not sent: an earlier identical call may have worked; check the state",
                               0, False, tuple(repairs), disputed=key in self._disputed)
        status, value, reason, attempts, retryable, kind = self._attempt(tool, args, key)
        if self.journal and not tool.read_only:
            self.journal.settled(key, DISPUTED if kind == DISPUTED else status)
        vague, denied = kind == VAGUE, kind == DENIED
        if status == "done" and not tool.read_only:
            self._dead.clear()  # the state moved, so an earlier refusal may no longer hold
        elif status == "failed" and not retryable and not denied:  # an approval may still come
            self._dead[key] = reason, vague
        elif status == "unknown":
            self._unsure.add(key)
            if kind == DISPUTED:
                self._disputed.add(key)
        return ToolOutcome(status, value, reason, attempts, retryable, tuple(repairs), vague, kind == DISPUTED, denied)

    def _settle_left_open(self, tool: Tool, args: dict[str, Any], key: str) -> ToolOutcome | None:
        """Did a call that a killed run had sent take effect? Without ``applied``, any later change could be mistaken for it."""
        before = self._left_open.pop(key)
        if key not in self._unsure or tool.applied is None or not isinstance(before, Mapping) or "seen" not in before:
            return None
        changed, after = self._settle(tool, args, before["seen"], lost=True)
        if changed is None or (not changed and key in self._disputed):
            self._left_open[key] = before
            return None
        self._unsure.discard(key)
        self._disputed.discard(key)
        if self.journal:
            self.journal.settled(key, "done" if changed else "failed")
        return ToolOutcome("done", after, "the state shows that it worked before the interruption", 0, False) if changed else None

    def _attempt(self, tool: Tool, args: dict[str, Any], key: str) -> tuple[str, Any, str, int, bool, str]:
        watched, before = self._look(tool, args)
        if self.journal and not tool.read_only and not self._refusal(tool, args):
            self.journal.sending(key, {"seen": before} if watched else None)
        waited, reason, unsettled = 0.0, "", False
        for attempt in range(1, self.max_attempts + 1):
            value, error, wait = self._send(tool, args)
            if error and error[0] == DENIED:
                return "unknown" if unsettled else "failed", None, f"not permitted: {error[1]}", attempt - 1, False, DENIED
            if error is None and not watched:
                return "done", value, "ok", attempt, False, ""
            kind, reason = error or (UNSURE, "the tool reported success but the state did not change")
            if tool.read_only:
                if kind in (PERMANENT, VAGUE):
                    return "failed", None, reason, attempt, False, kind
            else:
                changed, after = self._settle(tool, args, before, lost=kind == UNSURE) \
                    if watched else (None, None)
                if changed and error is None:
                    return "done", value, "ok", attempt, False, ""
                if changed and kind in (PERMANENT, VAGUE):
                    return "unknown", after, f"it reported an error, yet the state changed: {reason}", attempt, False, ""
                if changed:
                    return "done", after, f"the state shows it worked, despite: {reason}", attempt, False, ""
                if kind in (PERMANENT, VAGUE):
                    return "failed", None, reason, attempt, False, kind
                if error is None and tool.idempotent and tool.applied is None and attempt > 1:
                    # Setting a value to what it already was changes nothing, and that is fine.
                    return "done", value, "ok; the state already matched", attempt, False, ""
                if error is None and (inner := _buried_error(value, tool)) and inner[0] == REFUSED:
                    error, (kind, reason) = inner, inner  # nothing changed, and that is why
                if error is None and not tool.idempotent and changed is False:
                    return "unknown", value, f"{reason}, so I cannot tell whether it happened", attempt, False, DISPUTED
                unsettled = kind == UNSURE and changed is None
                if unsettled and not tool.idempotent:
                    return "unknown", value, reason, attempt, False, ""
            pause = min(wait if wait is not None else 0.5 * 2 ** (attempt - 1) * (1 + self._rng.random() / 4),
                        self.max_wait_s)
            if attempt == self.max_attempts or waited + pause > self.max_wait_s:
                break
            waited += pause
            self._sleep(pause)
        reason = f"gave up after {attempt} attempts: {reason}"
        return ("unknown", None, reason, attempt, False, "") if unsettled else \
            ("failed", None, reason, attempt, True, "")

    def _settle(self, tool: Tool, args: dict[str, Any], before: Any, *, lost: bool) -> tuple[bool | None, Any]:
        """Did the write take effect? None when the state cannot be read."""
        for look in range(2 if lost else 1):  # a lost request may still be on its way: look twice
            if look:
                self._sleep(1.0)
            seen, after = self._look(tool, args)
            if not seen:
                return None, None
            if tool.applied(before, after, args) if tool.applied else before != after:
                return True, after
        return False, after

    def _send(self, tool: Tool, args: dict[str, Any]) -> tuple[Any, tuple[str, str] | None, float | None]:
        try:
            value = tool.run(**copy.deepcopy(args))
        except NotPermitted as exc:
            return None, (DENIED, str(exc)), None
        except Exception as exc:  # noqa: BLE001 - whatever a tool raises is its error report
            text = f"{type(exc).__name__}: {exc}"
            kind = UNSURE if isinstance(exc, (TimeoutError, ConnectionError)) else _kind(text)
            return None, (kind, text), _wait(getattr(exc, "retry_after", None))
        return value, find_error(value, tool), _wait(value.get("retry_after")) if isinstance(value, Mapping) else None

    def _look(self, tool: Tool, args: dict[str, Any]) -> tuple[bool, Any]:
        if tool.read_only or tool.read_back is None:
            return False, None
        reader = self.tools[tool.read_back[0]]
        wanted = {mine: args[theirs] for mine, theirs in tool.read_back[1].items() if theirs in args}
        for pause in (0.5, 1.0, None):
            value, error, _ = self._send(reader, wanted)
            if error is None:
                return True, copy.deepcopy(value)
            if error[0] in (PERMANENT, VAGUE):
                return True, {"error": error[1]}  # "no such booking" is itself a state worth comparing
            if pause is not None:
                self._sleep(pause)
        return False, None


def _call_key(name: str, args: Mapping[str, Any]) -> str:
    return json.dumps([name, args], sort_keys=True, default=str)


def _wait(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


# -------------------------------------------------------------------------------- reporting
def describe(outcome: ToolOutcome) -> str:
    """One line for a model's transcript: the verdict first, so an error cannot pass for a result."""
    if outcome.status == "done":
        # Not the reason: a small model that reads "timed out" beside DONE reports the request as failed.
        return f"DONE: {json.dumps(outcome.value, default=str)}"
    if outcome.status == "unknown":
        return f"UNKNOWN: it may or may not have happened. Do not repeat it. {outcome.reason}"
    return f"FAILED: it did not happen. {outcome.reason}"

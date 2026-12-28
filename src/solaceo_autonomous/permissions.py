"""Who may do what, to what, and until when: looked up at every single change, never taken from a plan.

A person writes approvals into a file, the ``ApprovalBook``: one user, one tool, the exact targets and an end time. The
agent is only given a ``Gate``: it can ask, and it can stop everything, but it has no way to approve. ``ToolRunner`` asks
the gate right before each time a tool that can change something is called, retries included, so an approval that runs out
or is revoked halfway counts from that moment.

No answer means no: no gate, no file, a line that cannot be read, an argument that the approval does not mention.

Keep one book per workspace, where the agent's own tools cannot write: nothing here can tell who wrote a line.
"""
from __future__ import annotations

import fcntl
import json
import os
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ANY = "*"  # in place of a list of values: every value of this argument is approved


class ApprovalError(ValueError):
    """An approval that must not be written, or a book that cannot be read."""


class NotPermitted(Exception):
    """Raised in place of a call that nobody has approved."""


@dataclass(frozen=True)
class Approval:
    id: str
    user: str
    tool: str
    arguments: Mapping[str, frozenset[str] | None]  # every argument of the call -> its approved values as JSON; None: any
    starts: datetime
    expires: datetime
    approved_by: str

    def covers(self, args: Mapping[str, Any], left_out: Collection[str]) -> bool:
        """An argument that is left out takes a value nobody sees here, so only ``ANY`` covers it."""
        if any(self.arguments.get(k, frozenset()) is not None for k in left_out):
            return False
        return set(args) <= set(self.arguments) and all(
            values is None or (k in args and _json(args[k]) in values) for k, values in self.arguments.items())


@dataclass(frozen=True)
class Book:
    """What the file says at one moment."""

    approvals: tuple[Approval, ...] = ()
    revoked: frozenset[str] = frozenset()
    halted: str = ""  # why everything is stopped until a person has looked


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True)  # unlike ==, this tells 1 from True


def _time(text: Any) -> datetime:
    time = datetime.fromisoformat(text)
    if time.tzinfo is None:
        raise ValueError(f"{text} has no time zone")
    return time


def _text(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("a name or reason is missing")
    return value


def _approval(e: Mapping[str, Any]) -> Approval:
    arguments = {}
    for name, values in e["arguments"].items():
        if values != ANY and not isinstance(values, list):
            raise ValueError(f"{name}: give a list of values, or ANY")
        arguments[name] = None if values == ANY else frozenset(map(_json, values))
    out = Approval(_text(e["id"]), _text(e["user"]), _text(e["tool"]), arguments, _time(e["starts"]), _time(e["expires"]),
                   _text(e["approved_by"]))
    if out.expires <= out.starts:
        raise ValueError("it ends before it starts")
    return out


def read_book(path: Path) -> Book:
    approvals: dict[str, Approval] = {}
    revoked: set[str] = set()
    halted = ""
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            e = json.loads(line)
            if e["event"] == "approve":
                if e["id"] in approvals:
                    raise ValueError(f"{e['id']} is there twice")
                approvals[e["id"]] = _approval(e)
            elif e["event"] == "revoke":
                revoked.add(_text(e["id"]))
            elif e["event"] == "halt":
                halted = halted or _text(e["reason"])
            elif e["event"] == "resume":
                _text(e["by"])
                halted = ""
            else:
                raise ValueError(f"unknown event {e['event']!r}")
    except FileNotFoundError:
        return Book()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ApprovalError(f"the approvals cannot be read: {exc}") from None
    return Book(tuple(approvals.values()), frozenset(revoked), halted)


def _append(path: Path, event: Mapping[str, Any]) -> None:
    line = json.dumps(event, sort_keys=True) + "\n"
    with open(path, "a", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.write(line)
        stream.flush()
        os.fsync(stream.fileno())


class ApprovalBook:
    """The person's side. Nothing in the agent gets one of these."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def approve(self, id: str, *, user: str, tool: str, arguments: Mapping[str, Collection[Any] | str], expires: datetime,
                approved_by: str, starts: datetime | None = None) -> None:
        """``arguments`` names every argument of the call, with the approved values or ``ANY``."""
        event = {"event": "approve", "id": id, "user": user, "tool": tool, "approved_by": approved_by,
                 "arguments": {k: v if isinstance(v, str) else list(v) for k, v in arguments.items()},
                 "starts": (starts or datetime.now(UTC)).isoformat(), "expires": expires.isoformat()}
        try:
            _approval(event)
        except ValueError as exc:
            raise ApprovalError(f"{id}: {exc}") from None
        if id in {a.id for a in read_book(self.path).approvals}:
            raise ApprovalError(f"{id}: this name was used before")
        _append(self.path, event)

    def revoke(self, id: str) -> None:
        """For good: approve again under a new name."""
        if id not in {a.id for a in read_book(self.path).approvals}:
            raise ApprovalError(f"{id}: there is no such approval")
        _append(self.path, {"event": "revoke", "id": id, "at": datetime.now(UTC).isoformat()})

    def resume(self, by: str) -> None:
        """After a halt: ``by`` has looked at what happened."""
        if not by.strip():
            raise ApprovalError("say who has looked at it")
        _append(self.path, {"event": "resume", "by": by, "at": datetime.now(UTC).isoformat()})


class Gate:
    """The agent's side, for one signed-in user. ``user`` comes from the caller, never from the request or a model."""

    def __init__(self, path: Path, user: str, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.path, self.user, self.clock = path, user, clock

    def why_not(self, tool: str, args: Mapping[str, Any], left_out: Collection[str] = (), book: Book | None = None) -> str:
        """Why this call must not be made now; empty when it may. ``book``: an earlier look, good enough for planning only."""
        try:
            book = book or read_book(self.path)
            now = self.clock()
            if book.halted:
                return f"everything is stopped until a person has looked at this: {book.halted}"
            mine = [a for a in book.approvals if a.user == self.user and a.tool == tool]
            if not mine:
                return f"nobody has approved {tool} for {self.user or 'an unknown user'}"
            fits = [a for a in mine if a.covers(args, left_out)]
            if not fits:
                return f"no approval of {tool} for {self.user} covers this target"
            reasons = [f"approval {a.id} was revoked" if a.id in book.revoked else
                       f"approval {a.id} starts only at {a.starts.isoformat()}" if now < a.starts else
                       f"approval {a.id} ended at {a.expires.isoformat()}" if now >= a.expires else "" for a in fits]
            return "" if "" in reasons else reasons[-1]
        except (ApprovalError, TypeError, ValueError) as exc:
            return f"it could not be checked: {exc}"

    def look(self) -> Book:
        """For planning many steps at once. If it cannot be read, that is a halt."""
        try:
            return read_book(self.path)
        except ApprovalError as exc:
            return Book(halted=str(exc))

    def halt(self, reason: str) -> None:
        """Stop every further change in this workspace, in later sessions too, until a person resumes it."""
        _append(self.path, {"event": "halt", "reason": reason, "at": self.clock().isoformat()})


def sandbox_gate(path: Path, tools: Iterable[Any], *, user: str = "sandbox", hours: float = 24,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> Gate:
    """Approve everything these tools can do, for a disposable copy only. Never use it for anything real."""
    book, now = ApprovalBook(path), clock()
    known = {a.id for a in read_book(path).approvals}  # after a restart in the middle of the work the approvals stand as they were, also a revoked one
    for t in tools:
        if not t.read_only and f"sandbox-{t.name}" not in known:
            book.approve(f"sandbox-{t.name}", user=user, tool=t.name, arguments=dict.fromkeys(t.parameters.get("properties", {}), ANY),
                         starts=now, expires=now + timedelta(hours=hours), approved_by="sandbox setup")
    return Gate(path, user, clock)

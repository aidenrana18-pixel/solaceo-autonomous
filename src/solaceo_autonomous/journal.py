"""What one task was doing, on disk, so that it can be picked up after the process was killed at any moment.

The ``ToolRunner`` writes a line before a call that can change something goes out and another when its outcome is known.
After a crash, a call with only the first line may or may not have happened: it is ``unknown``, and is settled by looking
at the real state before it is ever sent again. The agent adds what it last saw, what its own step may change, and which
steps of a request are finished.

The journal says what happened. It approves nothing: every call after a restart needs a current approval again
(``permissions``). Keep it, like the approvals, where the agent's own tools cannot write.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import fields, is_dataclass
from pathlib import Path
from types import TracebackType
from typing import Any, Self


class JournalError(ValueError):
    """A journal that cannot be read, is in use, or belongs to another request."""


def plain(value: Any) -> Any:
    """The same JSON value in every process: sets are sorted, and dataclasses become objects."""
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted((plain(v) for v in value), key=lambda v: json.dumps(v, sort_keys=True))
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return value if value is None or isinstance(value, (str, int, float, bool)) else str(value)


def _atoms(rows: Iterable[Iterable[str]]) -> frozenset[tuple[str, ...]]:
    return frozenset(tuple(r) for r in rows)


class Journal:
    """One file for one request. Only one process at a time can have it open."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.resumed = False  # an earlier run got as far as looking at the state
        self.open: dict[str, Any] = {}  # call -> what its reader showed before it, for calls whose outcome is not known
        self.disputed: set[str] = set()  # open calls that the tool called done and the state did not show: not to be sent again
        self.done: Counter[str] = Counter()  # call -> how often it is known to have happened
        self.known: frozenset[tuple[str, ...]] | None = None  # the facts as last read
        self.due: frozenset[tuple[str, ...]] = frozenset()  # what may have changed since then through the agent's own steps
        self.taken: list[tuple[str, ...]] = []  # planned steps that were carried out
        self.finished: list[dict[str, Any]] = []  # steps of the request that are dealt with, in order
        self._request = ""
        path.parent.mkdir(parents=True, exist_ok=True)
        self._stream = open(path, "a+b")  # noqa: SIM115 - it stays open, and locked, as long as the task runs
        try:
            fcntl.flock(self._stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._stream.close()
            raise JournalError(f"{path} is in use: another run is working on this task") from None
        try:
            self._load()
        except BaseException:
            self._stream.close()
            raise

    def _load(self) -> None:
        self._stream.seek(0)
        data = self._stream.read()
        whole = data.rfind(b"\n") + 1
        if whole != len(data):  # killed while writing this line, so before the call it announces
            self._stream.truncate(whole)
        try:
            for line in data[:whole].splitlines():
                self._apply(json.loads(line))
        except (ValueError, KeyError, TypeError) as exc:
            raise JournalError(f"{self.path} cannot be read, so it is not clear what was already done: {exc!r}") from None

    def _apply(self, e: Mapping[str, Any]) -> None:
        kind = e["event"]
        if kind == "request":
            self._request = e["digest"]
        elif kind == "sending":
            self.open.setdefault(e["call"], e["before"])  # a repeat: what counts is how it was before the first one
        elif kind == "settled":
            if e["status"] == "disputed":
                self.disputed.add(e["call"])
            elif e["status"] != "unknown":
                self.open.pop(e["call"], None)
                self.disputed.discard(e["call"])
            if e["status"] == "done":
                self.done[e["call"]] += 1
        elif kind == "saw":
            self.known, self.due, self.resumed = _atoms(e["facts"]), frozenset(), True
        elif kind == "may_change":
            self.due |= _atoms(e["facts"])
        elif kind == "took":
            self.taken.append(tuple(e["step"]))
        elif kind == "finished":
            self.finished.append(dict(e))
        else:
            raise ValueError(f"unknown event {kind!r}")

    def _write(self, **event: Any) -> None:
        self._stream.write(json.dumps(plain(event), sort_keys=True).encode() + b"\n")
        self._stream.flush()
        os.fsync(self._stream.fileno())

    # -- by the agent
    def begin(self, request: Any) -> None:
        """Say which request this is. A journal of another one must not be picked up."""
        digest = hashlib.sha256(json.dumps(plain(request), sort_keys=True).encode()).hexdigest()
        if self._request and self._request != digest:
            raise JournalError(f"{self.path} belongs to another request")
        if not self._request:
            self._request = digest
            self._write(event="request", digest=digest)

    def saw(self, facts: Iterable[tuple[str, ...]], may_still_change: Iterable[tuple[str, ...]]) -> None:
        self._write(event="saw", facts=set(facts))
        if still := set(may_still_change):
            self._write(event="may_change", facts=still)

    def may_change(self, facts: Iterable[tuple[str, ...]]) -> None:
        self._write(event="may_change", facts=set(facts))

    def took(self, step: tuple[str, ...]) -> None:
        self._write(event="took", step=step)

    def finish(self, step: int, **what: Any) -> None:
        self._write(event="finished", step=step, **what)

    # -- by the tool runner
    def sending(self, call: str, before: Any) -> None:
        self._write(event="sending", call=call, before=before)

    def settled(self, call: str, status: str) -> None:
        self._write(event="settled", call=call, status=status)

    def close(self) -> None:
        self._stream.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None) -> None:
        self.close()

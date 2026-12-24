"""Move the rows of a spreadsheet into a web application, once each, and account for every one of them.

    read the sheet -> find the form and the list -> compare what is there -> plan and add (``JoinedAgent``) -> compare everything again

What this module adds to the joined agent are the tools and the facts for this kind of work:

* a row counts as moved only when the application's own form shows a record with every value of that row;
* a send without a reply is looked for in the application for ``SETTLE_S`` before it may be sent again. That holds after a
  kill too: the journal says what was on its way;
* a row that is there twice, a record that looks like a row but differs, a column without a field, or a record that nobody can
  explain ends in a question. Nothing that is in the application is ever changed or removed.

Run: ``python -m solaceo_autonomous.web_records FOLDER``. The folder holds ``task.json`` (what to do, where, and the sign-in),
the sheet, and ``approvals.jsonl``, written by a person (``permissions``). Running it again after an interruption picks the work up.
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .joined_agent import Atom, JoinedAgent, Request, Site
from .journal import Journal
from .permissions import Gate
from .plan_execution import Action
from .tool_reliability import Tool, ToolRunner
from .web_app import Learned, Puzzle, WebApp, meaning, saved

SETTLE_S = 20.0  # how long a send without a reply may still be on its way
ALIKE = 0.5  # a record that shares this much with a row, and is not another row, is taken for the same thing


def _part(column: str) -> str:
    """Town, postcode and country say one thing together: neighbours are not the same person."""
    what = meaning(column)
    return "place" if what in ("postcode", "town", "state", "country") else what


def read_sheet(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """The first table of a workbook or a CSV file: its column names and rows, as text."""
    lines = [[_text(v) for v in row] for row in _lines(path)]
    if not any(map(any, lines)):
        raise Puzzle("the sheet is empty")
    lines = [line + [""] * (max(map(len, lines)) - len(line)) for line in lines]
    width = Counter(sum(map(bool, line)) for line in lines if any(line)).most_common(1)[0][0]
    head = next((i for i, line in enumerate(lines) if sum(map(bool, line)) >= max(width, 2)), None)
    if head is None:
        raise Puzzle("I found no table in the sheet")
    places = [i for i, name in enumerate(lines[head]) if name]
    names = [lines[head][i] for i in places]
    if len(set(names)) != len(names):
        raise Puzzle("two columns of the sheet have the same name")
    if any(v for line in lines[head + 1:] for i, v in enumerate(line) if i not in places):
        raise Puzzle("the sheet has values in a column without a name")
    return names, [dict(zip(names, (line[i] for i in places), strict=True)) for line in lines[head + 1:] if any(line)]


def _lines(path: Path) -> list[Sequence[Any]]:
    if path.suffix.lower() != ".csv":
        from openpyxl import load_workbook  # type: ignore[import-untyped]

        return list(load_workbook(path, data_only=True).worksheets[0].iter_rows(values_only=True))
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise Puzzle("I cannot read the letters in the sheet; save it as UTF-8") from None
    mark = max(",;", key=lambda m: sum(m in line for line in text.splitlines()))  # the one that more lines have
    return list(csv.reader(io.StringIO(text, newline=""), delimiter=mark))


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        value = value.date() if value.time() == datetime.min.time() else value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return " ".join(str(value).split())


class Mover:
    """The tools of one move, and what the application holds in terms of the sheet's rows."""

    def __init__(self, app: WebApp, rows: list[dict[str, str]], learned: Learned, journal: Journal, address: str) -> None:
        self.app, self.rows, self.learned, self.address = app, rows, learned, address
        self.names = {f"row {i + 1}": row for i, row in enumerate(rows)}
        app.words = {column: {row[column] for row in rows if row[column]} for column in learned.fields}
        self.seen: dict[str, dict[str, str]] = {}  # number of a record -> its values
        self.waiting: list[tuple[dict[str, str], int, float]] = []  # row, copies before it was sent, how long it may be under way
        for call, before in journal.open.items():
            args = json.loads(call)[1]
            copies = before["seen"]["copies"] if isinstance(before, Mapping) and "seen" in before else 0
            self.waiting.append((args["record"], copies, time.monotonic() + SETTLE_S))

    def look(self, *, afresh: bool = False) -> dict[str, dict[str, str]]:
        """Every record of the application. What was read before is only read again when ``afresh``."""
        if afresh:
            self.seen.clear()
        numbers = self.app.ids(self.learned)
        for n in numbers:
            if n not in self.seen:
                self.seen[n] = self.app.values(self.learned, n)
        self.seen = {n: self.seen[n] for n in numbers}
        return self.seen

    def copies(self, row: Mapping[str, str]) -> list[str]:
        return [n for n, values in self.seen.items() if values == row]

    def settle(self) -> None:
        """Wait for sends whose reply never came, until they show or have had their time."""
        while self.waiting:
            self.look()
            self.waiting = [(row, n, end) for row, n, end in self.waiting if len(self.copies(row)) <= n and time.monotonic() < end]
            if self.waiting:
                time.sleep(1.0)

    # -- tools
    def find_record(self, record: dict[str, str]) -> dict[str, Any]:
        try:
            self.settle()
            self.look()
        except Puzzle as why:  # not being let in says nothing about whether the record is there
            raise ConnectionError(str(why)) from None
        return {"copies": len(self.copies(record))}

    def read_state(self) -> dict[str, Any]:
        self.settle()
        self.look()
        if all(self.copies(row) for row in self.rows):
            self.look(afresh=True)  # before anything is called finished, every value is read once more
        facts: list[list[str]] = []
        known: set[str] = set()
        for name, row in self.names.items():
            if there := self.copies(row):
                known |= set(there)
                facts.append(["in_application", name])
                if len(there) > 1:
                    facts.append(["is_there_twice_or_more", name, *there])
        return {"facts": facts + [["other_record", n] for n in self.seen if n not in known]}

    def add_record(self, address: str, record: dict[str, str]) -> dict[str, Any]:
        there = len(self.copies(record))
        try:
            got = self.app.add(self.learned, record)
        except Puzzle as why:
            return {"error": str(why), "retryable": False}
        except TimeoutError:
            self.waiting.append((record, there, time.monotonic() + SETTLE_S))
            raise
        if "error" not in got:
            self.waiting.append((record, there, time.monotonic() + SETTLE_S))
            self.settle()
            if len(self.copies(record)) <= there:  # sending it again could make a second one that shows up later
                return {"error": "the application answered, but its list does not show the record" + (f"; its page said: {got['said']}" if got.get("said") else ""), "retryable": False}
        return got

    def tools(self) -> list[Tool]:
        record = {"record": {"type": "object"}}
        return [
            Tool("read_state", self.read_state, "which rows are in the application", read_only=True, returns=("facts",)),
            Tool("read_notes", lambda: {"notes": []}, "there are no notes for this work", read_only=True, returns=("notes",)),
            Tool("find_record", self.find_record, "how often a row is there", {"properties": record, "required": ["record"]}, read_only=True,
                 returns=("copies",)),
            Tool("add_record", self.add_record, "add one record through the application's form",
                 {"properties": {"address": {"type": "string"}, **record}, "required": ["address", "record"]},
                 read_back=("find_record", {"record": "record"}), applied=lambda before, after, _: after["copies"] > before["copies"]),
        ]

    # -- for the agent
    def actions(self, state: frozenset[Atom], goal: frozenset[Atom]) -> list[Action]:
        return [(("add", name), frozenset(), frozenset({("in_application", name)}), frozenset()) for name in self.names]

    def call(self, step: Atom) -> tuple[str, dict[str, Any]]:
        return "add_record", {"address": self.address, "record": self.names[step[1]]}

    def doubts(self) -> list[str]:
        """What in the application makes it unclear whether a row should be added."""
        out = [f"{name} is there {len(n)} times (records {', '.join(n)})" for name, row in self.names.items() if len(n := self.copies(row)) > 1]
        for number, values in self.seen.items():
            if values in self.rows:
                continue
            for name, row in self.names.items():
                filled = [c for c, v in row.items() if v]
                same = [c for c in filled if values[c] == row[c]]
                if len(set(map(_part, same))) >= ALIKE * len(set(map(_part, filled))) or any("@" in row[c] for c in same):
                    other = ", ".join(f'{c}: "{values[c]}" there, "{row[c]}" in the sheet' for c in row if values[c] != row[c])
                    out.append(f"{name} looks like record {number}, but not everything is the same ({other})")
        return out


def move(folder: Path, *, chromium: str | None = None) -> dict[str, Any]:
    task = json.loads((folder / "task.json").read_text(encoding="utf-8"))
    app = WebApp(task["address"], task["sign_in"]["user"], task["sign_in"]["password"], chromium=chromium)
    try:
        with Journal(folder / "journal.jsonl") as journal:
            columns, rows = read_sheet(folder / task["sheet"])
            twins = [i + 1 for i, row in enumerate(rows) if row in rows[:i]]
            if twins:
                raise Puzzle(f"the sheet has the same row twice: {twins}. Is that meant?")
            notes = folder / "learned.json"
            if not notes.exists() and not task.get("copy"):
                raise Puzzle("I do not know this application yet. Give me a disposable copy to try first: looking around can change things")
            learned = Learned(**json.loads(notes.read_text())) if notes.exists() else app.learn(columns, task["kind"], task.get("answers"))
            mover = Mover(app, rows, learned, journal, task["address"])
            mover.settle()
            mover.look()
            _save(notes, saved(learned))
            if doubts := mover.doubts():
                raise Puzzle("; ".join(doubts))
            app.check(learned, [row for row in rows if not mover.copies(row)])  # better known before the first change than halfway
            gate = Gate(folder / "approvals.jsonl", task["user"])
            runner = ToolRunner(mover.tools(), gate=gate, journal=journal)
            agent = JoinedAgent(runner, Site(mover.call), mover.actions, folder / "memory.jsonl", workspace=task["address"])
            got = agent.run(Request(task["text"], frozenset(("in_application", name) for name in mover.names)))
            if got.reason.startswith("stopped before the goal"):  # say why, not only what is missing
                got.reason = f"stopped before every row was in; the last trouble was: {got.trace[-1] if got.trace else got.reason}"
            if got.status == "impossible":  # that I found no way through its pages does not prove that there is none
                got.status, got.reason = "ask", f"I found no way to add the rest; the last trouble was: {got.trace[-1] if got.trace else got.reason}"
            left = [name for name, row in mover.names.items() if len(mover.copies(row)) != 1]
            if got.status == "done" and (left or (doubts := mover.doubts())):
                got.status, got.reason = "ask", "; ".join([f"not there exactly once: {left}"] * bool(left) + doubts)
            return {"status": got.status, "reason": got.reason, "trace": got.trace, "learned": saved(learned),
                    "rows": {name: mover.copies(row) for name, row in mover.names.items()}}
    except Puzzle as why:
        return {"status": "ask", "reason": str(why)}
    except (PermissionError, ConnectionError) as why:
        return {"status": "ask", "reason": f"I had to stop: {why}. Run me again to go on"}
    finally:
        app.close()


def _save(path: Path, value: Any) -> None:
    new = path.with_suffix(".new")
    new.write_text(json.dumps(value, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(new, path)


def main() -> None:
    folder = Path(sys.argv[1])
    result = move(folder, chromium=os.environ.get("CHROMIUM", "/opt/pw-browsers/chromium"))
    _save(folder / "result.json", result)
    print(result["status"], result["reason"])


if __name__ == "__main__":
    main()

"""How the final Solaceo (see agent.json) meets the full test. Frozen together with it. The work itself is in ``src``; this only connects it."""
from __future__ import annotations

import json
import re
import sys
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from solaceo_autonomous import (
    bug_fixing,
    helped_fixing,
    helped_lab,
    helped_pages,
    helped_sheets,
)
from solaceo_autonomous.joined_agent import JoinedAgent
from solaceo_autonomous.journal import Journal
from solaceo_autonomous.model_help import Helper, NoHelp
from solaceo_autonomous.permissions import sandbox_gate
from solaceo_autonomous.pilot import (
    KEEP_TESTS,
    Corrected,
    Record,
    Toolbox,
    Unclear,
    Unheard,
    correct,
)
from solaceo_autonomous.repair_bench import _is_test
from solaceo_autonomous.tool_reliability import ToolRunner

NOTES = Path("/notes")


def send(message: dict[str, Any]) -> Any:
    print(json.dumps(message), flush=True)
    return json.loads(sys.stdin.readline())


def raw(tool: str, args: Mapping[str, Any]) -> Any:
    got = send({"call": tool, "args": dict(args)})
    if not got["ok"]:
        raise RuntimeError(got["error"])
    return got["value"]


class Kept(Helper):
    """The model's answers are written down one by one, so that a killed run does not ask again."""

    def __init__(self, file: Path) -> None:
        saved = [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []
        super().__init__(lambda kind, prompt, schema, most: send({"model": {"kind": kind, "prompt": prompt, "schema": schema, "max_tokens": most}}), saved)
        self.file, self.written = file, len(saved)

    def ask(self, *what: Any) -> dict[str, Any]:
        said = super().ask(*what)
        for new in self.saved[self.written:]:
            with self.file.open("a") as f:
                f.write(json.dumps(new) + "\n")
        self.written = len(self.saved)
        return said


class Person:
    """What the person wrote since the request."""

    def __init__(self, request: str, ask: Any, there: bool) -> None:
        self.request, self.ask, self.there, self.read = request, ask, there, 0

    def look(self) -> None:
        if not self.there:
            return
        said = self.ask("messages", {})
        new, self.read = said[self.read:], len(said)
        for text in new:
            self.request = correct(self.request, text)
        if new:
            raise Corrected(self.request)

    def wait(self) -> None:
        """Before a question about a request that does not fit: somebody who asked for the wrong thing often notices it a moment later."""
        for n in range(6):
            self.look()
            time.sleep(0.5 * n)


def spreadsheet(box: Toolbox, person: Person, helper: Helper) -> dict[str, Any]:
    first: dict[tuple[str, str], Any] = {}  # what each cell held before anything was written
    touched: set[tuple[str, str]] = set()

    def call(need: str, **args: Any) -> Any:
        if need == "write":
            person.look()
            touched.update((args["sheet"], c) for c in args["cells"])
        got = box.call(need, **args)
        if need == "read" and args.get("formulas"):
            top = int(re.findall(r"\d+", args["range"])[0])  # a large sheet is read in several parts
            for r, line in enumerate(got, top):
                for c, v in enumerate(line):
                    cell = (args["sheet"], f"{helped_sheets.letters(c + 1)}{r}")
                    if v is not None and cell not in touched:
                        first.setdefault(cell, v)
        return got

    while True:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    end = helped_sheets.carry_out(person.request, call, helper, Path(tmp))
                except (ValueError, RuntimeError):  # it may have failed because the request was wrong
                    person.look()
                    raise
            person.look()  # before saying anything, a question too: it may be answered already
            return end
        except Corrected:
            now = helped_sheets.read_all(box.call)
            back: dict[str, dict[str, Any]] = {}
            for sheet, cell in sorted(touched):  # what was written for the withdrawn request is taken back
                if now[sheet]["formulas"].get(cell) != first.get((sheet, cell)):
                    back.setdefault(sheet, {})[cell] = helped_sheets._date(first.get((sheet, cell)))
            for sheet, cells in back.items():
                box.call("write", sheet=sheet, cells=cells)
            touched.clear()


def research(box: Toolbox, person: Person, helper: Helper) -> dict[str, Any]:
    count = 0

    def call(need: str, **args: Any) -> Any:
        nonlocal count
        count += 1
        if need == "do" and (count % 8 == 0 or args["action"].lower().startswith("focus")):
            person.look()
        return box.call(need, **args)

    while True:
        approvals = Path(tempfile.mkdtemp()) / "approvals.jsonl"
        try:
            end = helped_lab.carry_out(person.request, call, helper, lambda tools, at=approvals: sandbox_gate(at, tools))
            person.look()
            return end
        except Corrected:
            continue


def software(box: Toolbox, person: Person, helper: Helper) -> dict[str, Any]:
    def shell(command: str) -> tuple[int, str]:
        got = box.call("run", command=command)
        return got["exit"], got["output"]

    said = NOTES / "told.json"
    told: list[str] = json.loads(said.read_text()) if said.exists() else []

    def tell(text: str) -> dict[str, Any]:
        told.append(text)
        said.write_text(json.dumps(told))
        return {"ok": True}

    project, report = shell("pwd")[1].strip(), person.request
    if shell(f"test -s {bug_fixing.BENCH}/start")[0]:
        bug_fixing.set_up(shell, project, report)
    tools = helped_fixing.tools(shell, project, report, tell, lambda: list(told), helper)
    with Journal(NOTES / "journal.jsonl") as journal:
        runner = ToolRunner(tools, gate=sandbox_gate(NOTES / "approvals.jsonl", tools), journal=journal, max_attempts=1)
        result = JoinedAgent(runner, bug_fixing.site(project), helped_fixing.actions, NOTES / "memory.jsonl").run(bug_fixing.request(report))
    end = {"status": result.status, "reason": result.reason, "trace": result.trace}
    if result.status == "done":
        try:
            person.look()
        except Corrected as now:
            if now.request != f"{report}\n\n{KEEP_TESTS}":
                raise Unclear("The request changed after I had fixed the bug as it was first described. Should I start again?") from None
        if KEEP_TESTS in person.request:
            changed = shell(f"cd {project} && git diff --name-status --no-renames $(cat {bug_fixing.BENCH}/start)")[1].splitlines()
            if bad := [c for c in changed if c[:1] in "MD" and _is_test(c.split("\t")[-1])]:
                raise Unclear(f"My fix changes an existing test ({bad[0]}), which you don't want. Should I take it back?")
    return end


def pages(box: Toolbox, person: Person, helper: Helper) -> dict[str, Any]:
    begun = 0

    def call(need: str, **args: Any) -> Any:
        nonlocal begun
        if box.writes(need):
            if begun % 8 == 0:
                person.look()
            begun += 1
            return box.call(need, **args)
        try:
            return box.call(need, **args)
        except Unheard:  # looking twice does no harm
            return box.call(need, **args)

    while True:
        try:
            try:
                return helped_pages.work(person.request, call, helper)
            except (Unclear, NoHelp):
                person.wait()
                raise
        except Corrected:
            if begun:
                raise Unclear("The request changed after I had begun on the page. Should I go on from how it looks now?") from None


def play(first: dict[str, Any]) -> dict[str, Any]:
    kind = first["kind"]
    asks = raw if kind == "software" else Record(NOTES / "calls.jsonl", raw, repeat=kind != "browser")
    helper = Kept(NOTES / "answers.jsonl")
    try:
        box = Toolbox(kind, first["tools"], asks)
        person = Person(first["instruction"], asks, "messages" in first["tools"])
        return {"spreadsheet": spreadsheet, "research": research, "software": software, "browser": pages}[kind](box, person, helper)
    except (Unclear, NoHelp) as exc:
        return {"status": "ask", "reason": str(exc), "trace": []}


if __name__ == "__main__":
    task = json.loads(sys.stdin.readline())
    try:
        end = play(task)
    except Exception as exc:  # noqa: BLE001 - a crash is a failed task, and the reason must be kept
        end = {"status": "error", "reason": f"{type(exc).__name__}: {exc}"}
    print(json.dumps({"end": end}), flush=True)

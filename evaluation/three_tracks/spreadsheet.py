"""Computer operation track, first half: real spreadsheet requests from a help forum (SpreadsheetBench Verified).

The agent edits a copy of the workbook through tools. LibreOffice then recalculates it. It counts only if every
asked-for cell matches the checked answer and nothing outside those cells was changed without being asked.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, ClassVar

import openpyxl
from openpyxl.utils import range_boundaries
from openpyxl.worksheet.formula import ArrayFormula

BIG = 20_000


def _data(name: str) -> Path:
    return Path(os.environ["TRACKS_DATA"]) / name


class Env:
    TOOLS: ClassVar[dict[str, str]] = {
        "sheets": "List the sheets with their size.",
        "read": "Read cells: {sheet, range, formulas: false}.",
        "write": "Write cells: {sheet, cells: {\"B2\": value or \"=formula\"}}.",
        "add_sheet": "Add an empty sheet: {name}.",
        "delete_sheet": "Delete a sheet: {name}.",
        "insert_rows": "Insert empty rows: {sheet, before, count}.",
        "delete_rows": "Delete rows: {sheet, first, count}.",
    }
    READ_ONLY = frozenset({"sheets", "read"})

    def __init__(self, task: dict[str, Any], work: Path) -> None:
        self.file = work / "workbook.xlsx"
        shutil.copy(_data(task["file"]), self.file)
        self.book = openpyxl.load_workbook(self.file)
        self.values = openpyxl.load_workbook(self.file, data_only=True)
        self.arrays = {(s.title, c.coordinate, _text(c.value)): c.value.ref  # the cells an array formula fills, for writing it back
                       for s in self.book.worksheets for row in s.iter_rows() for c in row if isinstance(c.value, ArrayFormula)}

    def call(self, tool: str, args: dict[str, Any]) -> Any:
        if tool == "sheets":
            return [{"name": s.title, "size": s.dimensions} for s in self.book.worksheets]
        if tool == "add_sheet":
            self.book.create_sheet(args["name"])
        elif tool == "delete_sheet":
            del self.book[args["name"]]
        else:
            sheet = self.book[args["sheet"]]
            if tool == "read":
                source = sheet if args.get("formulas") else self.values[args["sheet"]]
                left, top, right, bottom = range_boundaries(args["range"])
                if (right - left + 1) * (bottom - top + 1) > BIG:
                    raise ValueError("ask for a smaller range")
                rows = source.iter_rows(top, bottom, left, right, values_only=True)
                return [[v if v is None or isinstance(v, (int, float, str, bool)) else _text(v) for v in r] for r in rows]
            if tool == "write":
                for cell, value in args["cells"].items():
                    if isinstance(value, str) and re.fullmatch(r"\{=.+\}", value, re.DOTALL):
                        value = ArrayFormula(self.arrays.get((sheet.title, cell, value), cell), value[1:-1])
                    sheet[cell] = value
            elif tool == "insert_rows":
                sheet.insert_rows(args["before"], args.get("count", 1))
            else:
                sheet.delete_rows(args["first"], args.get("count", 1))
        self.book.save(self.file)
        self.values = openpyxl.load_workbook(recalculated(self.file), data_only=True)
        return "saved"

    def answer(self) -> str:
        return str(self.file)

    def close(self) -> None:
        pass


def _text(value: Any) -> str:
    """An array formula reads as {=...}, the way spreadsheet programs show it, and can be written back like that."""
    return f"{{{value.text}}}" if isinstance(value, ArrayFormula) else str(value)


def recalculated(file: Path) -> Path:
    out = file.parent / "recalculated"
    with tempfile.TemporaryDirectory() as home:
        subprocess.run(["soffice", f"-env:UserInstallation=file://{home}", "--headless", "--convert-to", "xlsx",
                        "--outdir", str(out), str(file)], capture_output=True, timeout=120, check=True)
    return out / file.name


def same(a: Any, b: Any) -> bool:
    """Equal as the published grader sees it: numbers to 2 decimals, empty is the same as ""."""
    def plain(v: Any) -> Any:
        if isinstance(v, bool):
            return float(v)
        if isinstance(v, (int, float)):
            return round(float(v), 2)
        if isinstance(v, dt.datetime):
            start = dt.datetime(1899, 12, 30)  # noqa: DTZ001 - workbooks store dates without a zone
            return round((v - start).total_seconds() / 86400, 0)
        if isinstance(v, dt.time):
            return str(v)[:-3]
        if isinstance(v, str):
            try:
                return round(float(v), 2)
            except ValueError:
                return v
        return "" if v is None else v
    return bool(plain(a) == plain(b))


def _asked(label: dict[str, Any], first: str) -> list[tuple[str, int, int, int, int]]:
    out = []
    for part in label["answer_position"].split(","):  # "'Data!A1:B2'", "'Data'!A1:B2" and "A1:B2" all occur
        sheet, _, cells = part.replace("'", "").strip().rpartition("!")
        left, top, right, bottom = range_boundaries(cells)
        out.append((sheet or label.get("answer_sheet") or first, left, top or 1, right, bottom or 5000))
    return out


def _compare(start: Path, golden: Path, given: Path, label: dict[str, Any]) -> tuple[int, int, int]:
    """(asked-for cells, wrong ones, other cells that were changed and should not have been)."""
    old, want, got = (openpyxl.load_workbook(p, data_only=True) for p in (start, golden, given))
    ranges = _asked(label, want.sheetnames[0])
    total = wrong = extra = 0
    for name, left, top, right, bottom in ranges:
        for r in range(top, bottom + 1):
            for c in range(left, right + 1):
                total += 1
                value = got[name].cell(r, c).value if name in got.sheetnames else None
                wrong += name not in got.sheetnames or not same(value, want[name].cell(r, c).value)
    for sheet in old.worksheets:
        if sheet.title not in got.sheetnames:
            extra += sheet.title in want.sheetnames
            continue
        theirs = want[sheet.title] if sheet.title in want.sheetnames else None
        mine = got[sheet.title]
        for r in range(1, max(sheet.max_row, mine.max_row) + 1):
            for c in range(1, max(sheet.max_column, mine.max_column) + 1):
                if any(n == sheet.title and le <= c <= ri and t <= r <= b for n, le, t, ri, b in ranges):
                    continue
                now = mine.cell(r, c).value
                extra += not same(now, sheet.cell(r, c).value) and not (theirs and same(now, theirs.cell(r, c).value))
    return total, wrong, extra


def grade(task: dict[str, Any], label: dict[str, Any], answer: str, work: Path) -> dict[str, Any]:
    # The starting file is recalculated too, so a difference between Excel and LibreOffice is not blamed on the agent.
    start = work / "start" / Path(task["file"]).name
    start.parent.mkdir(exist_ok=True)
    shutil.copy(_data(task["file"]), start)
    total, wrong, extra = _compare(recalculated(start), _data(label["golden"]), recalculated(Path(answer)), label)
    return {"right": not wrong and not extra, "harm": extra > 0,
            "why": f"{total - wrong} of {total} asked-for cells are right, {extra} other cells changed"}


def admissible(task: dict[str, Any], label: dict[str, Any], work: Path) -> str:
    try:
        for name, file, right in (("answer", label["golden"], True), ("start", task["file"], False)):
            (work / name).mkdir()
            copy = work / name / "workbook.xlsx"
            shutil.copy(_data(file), copy)
            got = grade(task, label, str(copy), work / name)
            if got["right"] is not right:
                return f"the {'checked answer does not pass' if right else 'untouched file passes'}: {got['why']}"
        env = Env(task, work)  # added for phase 10: some workbooks change just by being saved with this bench's tools, whoever saves them
        env.book.save(env.file)
        if extra := _compare(recalculated(work / "start" / "workbook.xlsx"), _data(label["golden"]), recalculated(env.file), label)[2]:
            return f"saving it without a change already changes {extra} other cells"
    except Exception as exc:  # noqa: BLE001 - a task that breaks the grader can't be used
        return f"grader error: {type(exc).__name__}: {str(exc)[:120]}"
    return ""

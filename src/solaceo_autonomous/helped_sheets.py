"""Spreadsheet requests with a model's help: two solutions made in different ways must agree before anything counts as done.

    what may be changed (read from the request by rule) -> what is meant (model) -> formulas (model), worked out by the
    spreadsheet program -> a program for the same cells (model), run here -> compare -> if they differ, each is tried once more from other words

The model never sees another way's result, only that a cell is in dispute. Formulas and a program that agree
count. Two programs count only if both also work out what the person had filled in as an example, without seeing it. Otherwise the cells are put back and
a person is asked. Writing goes through the permission gate, for the asked-for cells only.
"""
from __future__ import annotations

import ast
import contextlib
import json
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .model_help import LANGUAGE, REASONING, TEXT, Helper, form, rows
from .permissions import ANY, ApprovalBook, Gate
from .tool_reliability import Tool, ToolRunner

Call = Callable[..., Any]  # the workbook's own tools: call("read", sheet=..., range=...)
Cells = dict[str, Any]
PREVIEW, AT_ONCE, SHEET_CELLS, SECONDS, MOST = 16_000, 20_000, 400_000, 10, 4000
_REF = re.compile(r"(\$?)([A-Z]{1,3})(\$?)(\d+)(?![\w(])")
_WHERE = re.compile(r"The answer belongs in (.+?)\.?\s*$", re.DOTALL)
_ONLY = re.compile(r"\bonly\s+(?:write|fill|change|put|edit|enter|add|update)\b[^.\n]{0,40}?\b(?:in|into|to)\s+(?:the\s+)?(?:cells?\s+|range\s+)?(\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?)\b", re.IGNORECASE)
_ROWS = re.compile(r"\b(?:delet|remov|insert)\w*\b(?:(?!\b(?:in|into|to|from|at|for)\b)[^.\n]){0,40}?\b(rows?|columns?)\b", re.IGNORECASE)
_FROM_THE_START = re.compile(r"\s*(?:\w+\s+){0,2}?(?:above|before|left of)\b", re.IGNORECASE)
# Functions younger than the file format: a workbook has to name them _xlfn.NAME, or every program that opens it answers #NAME?. WEBSERVICE is left out on purpose.
_YOUNG = re.compile(r"(?<![\w.])((?:ACOTH?|AGGREGATE|ARABIC|BASE|BETA\.(?:DIST|INV)|BINOM\.(?:DIST|INV)|BIT(?:AND|X?OR|[LR]SHIFT)|(?:CEILING|FLOOR)\.(?:MATH|PRECISE)|"
                    r"CHISQ\.(?:(?:DIST|INV)(?:\.RT)?|TEST)|COMBINA|CONCAT|CONFIDENCE\.(?:NORM|T)|COTH?|COVARIANCE\.[PS]|CSCH?|DAYS|DECIMAL|ERFC?\.PRECISE|EXPON\.DIST|"
                    r"F\.(?:(?:DIST|INV)(?:\.RT)?|TEST)|FORECAST\.(?:LINEAR|ETS(?:\.\w+)?)|FORMULATEXT|GAMMA(?:\.DIST|\.INV|LN\.PRECISE)?|GAUSS|HYPGEOM\.DIST|IFNA|IFS|ISFORMULA|ISOWEEKNUM|"
                    r"LET|LOGNORM\.(?:DIST|INV)|MAXIFS|MINIFS|MODE\.(?:MULT|SNGL)|MUNIT|NEGBINOM\.DIST|NORM\.(?:S\.)?(?:DIST|INV)|NUMBERVALUE|PDURATION|PERCENTILE\.(?:EXC|INC)|"
                    r"PERCENTRANK\.(?:EXC|INC)|PERMUTATIONA|PHI|POISSON\.DIST|QUARTILE\.(?:EXC|INC)|RANK\.(?:AVG|EQ)|RRI|SECH?|SHEETS?|SKEW\.P|STDEV\.[PS]|SWITCH|T\.(?:DIST(?:\.2T|\.RT)?|INV(?:\.2T)?|TEST)|"
                    r"TEXTJOIN|UNICHAR|UNICODE|UNIQUE|VAR\.[PS]|WEIBULL\.DIST|XLOOKUP|XMATCH|XOR|Z\.TEST)\()", re.IGNORECASE)
_NO_ARRAYS = re.compile(r"\barray\b|\bcse\b|ctrl", re.IGNORECASE)
EXAMPLES = 3  # so many typed cells of the answer have to come out right before they count as evidence

RUN = """
import json, sys
job = json.load(sys.stdin)
space = {}
exec(compile(job["program"], "<solution>", "exec"), space)
out = space["solve"](job["sheets"])
json.dump({str(k): v if isinstance(v, (int, float, str, bool, type(None))) else str(v) for k, v in out.items()}, sys.stdout)
"""


# --------------------------------------------------------------------------------------- cells
def number(letters: str) -> int:
    n = 0
    for c in letters:
        n = n * 26 + ord(c) - 64
    return n


def letters(n: int) -> str:
    out = ""
    while n:
        n, rest = divmod(n - 1, 26)
        out = chr(65 + rest) + out
    return out


def cells_of(area: str) -> list[str]:
    """Every cell of "B2" or "B2:C9", row by row."""
    ends = [re.fullmatch(r"\$?([A-Z]{1,3})\$?(\d+)", part.strip()) for part in area.upper().split(":")]
    if len(ends) not in (1, 2) or not all(ends):
        raise ValueError(f"{area} is not a range of cells")
    (left, top), (right, bottom) = ((number(m[1]), int(m[2])) for m in (ends[0], ends[-1]) if m)
    if right < left or bottom < top or (right - left + 1) * (bottom - top + 1) > MOST:
        raise ValueError(f"{area} is empty or too large")
    return [f"{letters(c)}{r}" for r in range(top, bottom + 1) for c in range(left, right + 1)]


def moved(formula: str, start: str, to: str) -> str:
    """A formula written for one cell as it reads in another, the way a spreadsheet fills it down or across."""
    (a, b), (c, d) = ((number(m[1]), int(m[2])) for m in (re.fullmatch(r"([A-Z]+)(\d+)", x) for x in (start, to)) if m)

    def shift(m: re.Match[str]) -> str:
        column, row = number(m[2]) + (0 if m[1] else c - a), int(m[4]) + (0 if m[3] else d - b)
        return f"{m[1]}{letters(column)}{m[3]}{row}" if column > 0 and row > 0 else "#REF!"

    parts = re.split(r"(\"[^\"]*\"|'[^']*')", formula)  # texts and sheet names stay as they are
    return "".join(p if i % 2 else _REF.sub(shift, p) for i, p in enumerate(parts))


def stored(formula: str) -> str:
    """A formula the way a workbook file has to name its functions."""
    parts = re.split(r"(\"[^\"]*\"|'[^']*')", formula)
    return "".join(p if i % 2 else _YOUNG.sub(r"_xlfn.\1", p) for i, p in enumerate(parts))


def filled(fills: list[Mapping[str, Any]]) -> Cells:
    """What the model wants in each cell. A formula is written as for the first cell of its range."""
    out: Cells = {}
    for f in fills:
        content = stored(f["content"]) if f["content"].startswith(("=", "{=")) else f["content"]
        area = cells_of(f["range"])
        for cell in area:
            out[cell] = moved(content, area[0], cell) if content.startswith(("=", "{=")) else plain(content)
    return out


def plain(text: Any) -> Any:
    """A number that was written as text."""
    if isinstance(text, str) and re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?", text.strip()):
        return float(text) if "." in text else int(text)
    return text


def _date(value: Any) -> Any:
    m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d)", value) if isinstance(value, str) else None
    if not m:
        return value
    y, mo, d, h, mi, s = map(int, m.groups())
    return f"=DATE({y},{mo},{d})" + (f"+TIME({h},{mi},{s})" if h or mi or s else "")


def same(a: Any, b: Any) -> bool:
    a, b = plain("" if a is None else a), plain("" if b is None else b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= 1e-6 * max(1.0, abs(a), abs(b))
    return str(a).removesuffix(" 00:00:00").strip() == str(b).removesuffix(" 00:00:00").strip()


# ------------------------------------------------------------------------------------ the book
def allowed(request: str, sheets: list[str]) -> dict[str, list[str]]:
    """Sheet -> the cells that the request says the answer belongs in. Only a rule reads this, never the model."""
    found = _WHERE.search(request)
    if not found:
        return {}
    out: dict[str, list[str]] = {}
    sheet = sheets[0]
    for part in found[1].replace("'", "").split(","):
        name, _, area = part.strip().rpartition("!")
        sheet = name or sheet
        if sheet not in sheets:
            return {}
        try:
            out.setdefault(sheet, []).extend(cells_of(area))
        except ValueError:
            return {}
    if len(out) == 1 and (limit := _ONLY.search(request[:found.start()] + request[found.end():])):
        with contextlib.suppress(ValueError):  # "only write in J3:L6" may make the place smaller, never larger
            if (less := cells_of(limit[1].replace("$", "").upper())) and set(less) <= set(out[sheet]):
                out[sheet] = less
    return out


class TooLarge(ValueError):
    """A sheet that would only be read in part. What is not read looks empty, and every way of working it out would agree on that."""


def read_all(call: Call) -> dict[str, dict[str, Cells]]:
    """Every sheet's values and formulas by cell, however many reads that takes."""
    out = {}
    for s in call("sheets"):
        end = re.findall(r"([A-Z]+)(\d+)", s["size"])[-1]
        width, height = number(end[0]), int(end[1])
        if width * height > SHEET_CELLS:
            raise TooLarge(f"sheet {s['name']} has {height} rows and {width} columns, more than I can read in full")
        step = AT_ONCE // width
        both: dict[str, Cells] = {"values": {}, "formulas": {}}
        for top in range(1, height + 1, step):
            area = f"A{top}:{letters(width)}{min(height, top + step - 1)}"
            for key, formulas in (("values", False), ("formulas", True)):
                table = call("read", sheet=s["name"], range=area, formulas=formulas)
                both[key] |= {f"{letters(c + 1)}{top + r}": v for r, line in enumerate(table) for c, v in enumerate(line) if v is not None}
        out[s["name"]] = both
    return out


def preview(book: Mapping[str, Mapping[str, Cells]]) -> str:
    """The start of each sheet as text, shorter if there are many."""
    parts, room = [], PREVIEW // max(1, len(book))
    for name, sheet in book.items():
        lines: dict[int, list[str]] = {}
        for cell, value in sheet["values"].items() | {(c, None) for c in sheet["formulas"] if c not in sheet["values"]}:
            m = re.fullmatch(r"([A-Z]+)(\d+)", cell)
            assert m
            formula = str(sheet["formulas"].get(cell, "")).replace("_xlfn.", "")
            shown = f"{cell}={json.dumps(value, ensure_ascii=False)[:60]}" + (f" (formula {formula[:80]})" if formula.startswith(("=", "{=")) else "")
            lines.setdefault(int(m[2]), []).append(f"{number(m[1]):05d}{shown}")
        text = ""
        for r in sorted(lines):
            line = " | ".join(x[5:] for x in sorted(lines[r])) + "\n"
            if len(text) + len(line) > room:
                text += f"... more rows, up to row {max(lines)}\n"
                break
            text += line
        parts.append(f"Sheet {json.dumps(name)}:\n{text or 'empty'}")
    return "\n".join(parts)


# ------------------------------------------------------------------------------- the two ways
FILLS = form(plan=TEXT, fills=rows(form(range=TEXT, content=TEXT), 40))
PROGRAM = form(plan=TEXT, program=TEXT)
MEANT = form(request_in_plain_words=TEXT, open_question=TEXT)


def _run(program: str, sheets: Mapping[str, Cells]) -> Cells:
    """A program of the model, in a process of its own that gets the values and nothing else."""
    with tempfile.TemporaryDirectory() as empty:
        done = subprocess.run([sys.executable, "-I", "-c", RUN], input=json.dumps({"program": program, "sheets": sheets}), cwd=empty,
                              env={}, capture_output=True, text=True, timeout=SECONDS, check=False)
    if done.returncode:
        raise ValueError((done.stderr.strip().splitlines() or ["it failed"])[-1][:300])
    return {k.upper(): v for k, v in json.loads(done.stdout).items()}


class _Work:
    def __init__(self, request: str, call: Call, helper: Helper, folder: Path) -> None:
        self.request, self.call, self.helper = request, call, helper
        self.book = read_all(call)
        self.may = allowed(request, list(self.book))
        self.trace: list[str] = []
        self.last_program = ""
        if len(self.may) != 1:
            return
        self.sheet, self.cells = next(iter(self.may.items()))
        self.before = {c: self.book[self.sheet]["formulas"].get(c) for c in self.cells}
        self.shown = dict(self.before)
        approvals = ApprovalBook(folder / "approvals.jsonl")
        approvals.approve("asked-for-cells", user="sandbox", tool="write", approved_by="the request itself, in a disposable copy",
                          arguments={"sheet": [self.sheet], "cells": ANY}, expires=datetime.now(UTC) + timedelta(hours=1))
        write = Tool("write", self._write, "Write cells.", {"properties": {"sheet": {"type": "string"}, "cells": {"type": "object"}},
                                                            "required": ["sheet", "cells"]}, idempotent=True)
        self.runner = ToolRunner([write], gate=Gate(approvals.path, "sandbox"))

    def unclear(self) -> str | None:
        """A cell whose content the tools do not really show: it reads as text that is neither a formula nor what the cell displays. It could not be put back."""
        values = self.book[self.sheet]["values"]
        return next((c for c, v in self.before.items() if isinstance(v, str) and not v.startswith(("=", "{=")) and not same(v, values.get(c))), None)

    def moves(self) -> str | None:
        """Deleting or inserting rows or columns moves everything after them. Filling cells only does that if all of it lies where cells may be filled."""
        if not (found := _ROWS.search(self.request)):
            return None
        way = 1 if found[1].lower().startswith("row") else 0

        def place(cell: str) -> int:
            m = re.fullmatch(r"([A-Z]+)(\d+)", cell)
            assert m
            return int(m[2]) if way else number(m[1])

        start = min(map(place, self.cells))
        used = self.book[self.sheet]["values"].keys() | self.book[self.sheet]["formulas"].keys()
        left_out = sorted((c for c in used - set(self.cells) if place(c) >= start), key=place)
        if start > 1 and _FROM_THE_START.match(self.request[found.end():]):
            return f"\"{found[0]}\" starts at the edge of the sheet, but I may only change cells from {self.cells[0]} on. May the whole sheet move?"
        return f"\"{found[0]}\" would also move {left_out[0]}, which I may not change. May the whole sheet move?" if left_out else None

    def _write(self, sheet: str, cells: Cells) -> Any:
        if outside := sorted(set(cells) - set(self.cells)):
            raise PermissionError(f"not allowed: {outside[0]} is not among the asked-for cells")
        return {"answer": self.call("write", sheet=sheet, cells=cells)}

    def put(self, cells: Cells) -> None:
        """Only what is not there already, so that a cell nobody touches keeps its kind (a date read as text would come back as text)."""
        cells = {c: _date(v) for c, v in cells.items() if v != self.shown[c]}
        if not cells:
            return
        done = self.runner.run("write", {"sheet": self.sheet, "cells": cells})
        if done.status != "done":
            raise ValueError(done.reason[:300])
        self.shown |= cells

    def now(self) -> Cells:
        values = read_all(self.call)[self.sheet]["values"]
        return {c: values.get(c) for c in self.cells}

    def head(self, words: str) -> str:
        area = f"{self.cells[0]}:{self.cells[-1]}"
        return (f"A person asks for something in a workbook.\n\nThe request:\n{words}\n\nThe workbook:\n{preview(self.book)}\n\n"
                f"Only cells of sheet {json.dumps(self.sheet)} in {area} may be changed.\n")

    def formulas(self, words: str, note: str) -> Cells:
        said = self.helper.ask(REASONING, self.head(words) + "Give the contents of the cells that answer the request. Each entry has a range and a "
            "content: a text, a number, or a formula that starts with = and is written for the first cell of the range; it is filled into the others as a "
            "spreadsheet does, so use $ where a reference must stay. Use English function names and commas, and only functions that LibreOffice has. "
            "First a short plan. Leave out cells that stay as they are." + note, FILLS, 3000)
        self.trace.append(f"formulas: {json.dumps(said)[:1500]}")
        want = filled(said["fills"])
        if not want:
            raise ValueError("nothing was filled in")
        def failed(got: Cells) -> str | None:
            return next((c for c in self.cells if re.match(r"#|Err:", str(got[c]))), None)

        self.put({**self.before, **want})
        got = self.now()
        if (bad := failed(got)) and not _NO_ARRAYS.search(self.request):  # today's Excel reckons with whole ranges by itself, LibreOffice only in an array formula
            self.put({**self.before, **{c: f"{{{v}}}" if isinstance(v, str) and v.startswith("=") else v for c, v in want.items()}})
            again = self.now()
            if not failed(again):
                self.trace.append("as array formulas")
                return again
        if bad:
            raise ValueError(f"{bad} gives {got[bad]}")
        return got

    def program(self, words: str, note: str) -> Cells:
        said = self.helper.ask(REASONING, self.head(words) + "Write a Python function solve(sheets) that works out the cells which answer the request, "
            "with the standard library only. sheets[sheet name] is a dict from a cell such as \"B2\" to its value; empty cells are not in it, dates are texts "
            "such as \"2024-03-01 00:00:00\". Return a dict from cell to value (values, not formulas), \"\" for a cell that must be empty. "
            "Leave out cells that stay as they are. First a short plan." + note, PROGRAM, 3000)
        self.trace.append(f"program: {json.dumps(said)[:2500]}")
        self.last_program = said["program"]
        out = _run(said["program"], {n: s["values"] for n, s in self.book.items()})
        if outside := sorted(set(out) - set(self.cells)):
            raise ValueError(f"it also sets {outside[0]}, which may not be changed")
        values = self.book[self.sheet]["values"]
        return {c: out.get(c, values.get(c)) for c in self.cells}


def _reproduces_examples(w: _Work, program: str, result: Cells) -> bool:
    """Evidence from outside the model: the person had typed part of the answer already, and the program works out all of it without seeing it."""
    values = w.book[w.sheet]["values"]
    typed = {c: values[c] for c in w.cells if values.get(c) not in (None, "") and not str(w.before[c]).startswith(("=", "{="))}
    if len(typed) < EXAMPLES or len({str(v) for v in typed.values()}) < 2:
        return False
    try:
        written = {str(plain(n.value)) for n in ast.walk(ast.parse(program)) if isinstance(n, ast.Constant)}
        shown = {str(plain(v)) for v in typed.values()}
        if 2 * len(written & shown) >= len(shown):
            return False  # it may just repeat what it was shown
        blank = {n: {c: v for c, v in s["values"].items() if n != w.sheet or c not in w.before} for n, s in w.book.items()}
        alone = _run(program, blank)
    except (ValueError, KeyError, TypeError, SyntaxError, subprocess.TimeoutExpired):
        return False
    return all(same(alone.get(c), result[c]) for c in w.cells) and all(same(result[c], v) for c, v in typed.items())


def _differ(a: Cells, b: Cells) -> list[str]:
    return [c for c in a if not same(a[c], b[c])]


def empty_answer(got: Cells) -> str:
    """Two ways that look in the wrong place find the same nothing. Among 60 checked answers of real requests only one was empty, none was all zeros and none had one value throughout."""
    values = {str(plain(v)) for v in got.values() if v not in (None, "")}
    if not values:
        return "nothing in any cell"
    if values <= {"0", "0.0", "False"} or len(values) == 1 and len(got) >= EXAMPLES:
        return f"{next(iter(values))} in every cell that is filled"
    return ""


def carry_out(request: str, call: Call, helper: Helper, folder: Path) -> dict[str, Any]:
    """"done" only if two ways agree on every asked-for cell and the workbook shows it. Otherwise the cells are as they were."""
    try:
        w = _Work(request, call, helper, folder)
    except TooLarge as exc:
        return {"status": "ask", "reason": f"I would miss part of the workbook: {exc}. Which part of it matters?", "trace": []}
    if len(w.may) != 1:
        return {"status": "ask", "reason": "Which cells of which sheet may I change?", "trace": []}
    if why := w.moves():
        return {"status": "ask", "reason": why, "trace": []}
    if cell := w.unclear():
        return {"status": "ask", "reason": f"I cannot see what {cell} really holds, so I could not put it back. May I overwrite it?", "trace": []}
    start = {c: w.book[w.sheet]["values"].get(c) for c in w.cells}
    ways: dict[str, Cells] = {}
    programs: dict[str, str] = {}
    kept_formulas: Cells = {}
    try:
        meant = helper.ask(LANGUAGE, w.head(request) + "Say in plain words what exactly has to be worked out for which cells: which data, which condition, "
            "what happens with empty or missing values, and how the result is shown. If something is left open that changes the result, put one question into "
            "open_question, otherwise leave it empty.", MEANT, 1000)
        w.trace.append(f"meant: {json.dumps(meant)}")
        own = meant["request_in_plain_words"]
        for name, work, words in (("formulas", w.formulas, request), ("program", w.program, request), ("second program", w.program, own),
                                  ("second formulas", w.formulas, own)):
            note = ""
            for _ in range(2):
                try:
                    got = work(words, note)
                except (ValueError, KeyError, TypeError, PermissionError, subprocess.TimeoutExpired) as exc:
                    w.trace.append(f"{name} failed: {str(exc)[:200]}")
                    note = f"\nAn earlier try did not work: {str(exc)[:200]}. Do it in another way."
                    continue
                if not _differ(got, start):
                    w.trace.append(f"{name}: changes nothing")
                    break
                programs[name] = w.last_program
                if "formulas" in name:
                    stands = read_all(call)[w.sheet]["formulas"]
                    kept_formulas = {c: stands.get(c) for c in w.cells}
                for other, result in ways.items():
                    twice = "formulas" not in name + other
                    if "formulas" in name and "formulas" in other or twice and not (
                            not _differ(got, result) and _reproduces_examples(w, programs[name], got) and _reproduces_examples(w, programs[other], got)):
                        continue  # the same way twice: a misreading would show up in both. Two programs that agreed were wrong in 3 of 6 real cases
                    if not (off := _differ(got, result)):
                        w.put({**w.before, **{c: got[c] for c in _differ(got, start)}} if twice else kept_formulas)
                        if left := _differ(w.now(), got):
                            w.trace.append(f"the workbook does not show the result in {left[0]}")
                            continue
                        if nothing := empty_answer(got):
                            w.put(w.before)
                            return {"status": "ask", "reason": f"My answer would be {nothing}. Is that what you expect, or do I look in the wrong place?", "trace": w.trace}
                        return {"status": "done", "reason": f"{other} and {name} agree on all {len(w.cells)} cells" + ", also those that were filled in as examples" * twice, "trace": w.trace}
                    w.trace.append(f"{other} and {name} differ in {len(off)} cells, first {off[0]}: {result[off[0]]!r} and {got[off[0]]!r}")
                ways[name] = got
                break
        why = "I found no answer that two separate ways of working it out agree on" + (f". {meant['open_question']}" if meant["open_question"] else "")
    except BaseException:
        w.put(w.before)
        raise
    w.put(w.before)
    return {"status": "ask", "reason": why, "trace": w.trace}

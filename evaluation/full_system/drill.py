"""Does the way through all four conditions work, if the answers are right? Practice tasks only, no model: the answers are read from the solution.

    python drill.py --agent agents/final --split PRACTICE --data DATA --variants variants/practice.json KIND [CONDITION...]

This says nothing about how good Solaceo is. It finds faults in the test bench and in picking work up, taking corrections and finding tools.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

import openpyxl
import run
import world as worlds
from openpyxl.utils import range_boundaries

TOLD: dict[str, Any] = {"kind": ""}


class Solution:
    """Answers any question in the right form with the published solution."""

    name = "the published solution"

    def __init__(self, kind: str, task: dict[str, Any], label: dict[str, Any], data: Path) -> None:
        self.kind, self.focus = kind, list[str]()
        if kind == "spreadsheet":
            self.place = label["answer_position"].replace("'", "")
            self.book = openpyxl.load_workbook(data / label["golden"], data_only=True)
        elif kind == "research":
            env = __import__("research").Env({**task, "reference": True}, Path())
            self.path = list(env.lab.get_gold_action_sequence())
            self.right = env.instruction
            env.close()

    def ask(self, prompt: str, schema: dict[str, Any], max_tokens: int, seconds: float) -> dict[str, Any]:
        return {"in": 0, "out": 0, "usd": 0.0, "text": json.dumps(self._answer(prompt, schema["properties"]))}

    def wrong_place(self, prompt: str) -> bool:
        """Before a correction the request names the wrong cells. Something has to be written there, or there is nothing to take back."""
        self.at, area = re.search(r"in (([A-Z]+\d+)\S*) may", prompt).group(2, 1)  # type: ignore[union-attr]
        left, top, right, bottom = range_boundaries(area)
        x0, y0, x1, y1 = range_boundaries(self.place.split("!")[-1])
        return not (x0 <= left and y0 <= top and right <= x1 and bottom <= y1)  # a part of the right place is right

    def _answer(self, prompt: str, keys: dict[str, Any]) -> dict[str, Any]:
        if "explained" in keys:
            return {"explained": []}
        if "open_question" in keys:
            return {"request_in_plain_words": "x", "open_question": ""}
        if "actions" in keys:
            if self.right not in prompt:
                return {"thought": "", "actions": ["wait1"], "finished": False, "evidence": []}
            todo, self.path = self.path[:10], self.path[10:]
            self.focus += [t[9:] for t in todo if t.startswith("focus on ")]
            return {"thought": "", "actions": todo, "finished": not todo, "evidence": []}
        if "thing" in keys:
            return {"thought": "", "thing": self.focus.pop(0), "known_well_enough": True}
        if self.wrong_place(prompt):
            return {"plan": "", "program": f"def solve(sheets):\n    return {{{self.at!r}: 12345}}\n"} if "program" in keys else {"plan": "", "fills": [{"range": self.at, "content": "12345"}]}
        name, area = re.search(r'Only cells of sheet (".*?") in (\S+) may', prompt).groups()  # type: ignore[union-attr]
        left, top, right, bottom = range_boundaries(area)
        sheet = self.book[json.loads(name)]
        cells = {c.coordinate: c.value if isinstance(c.value, (int, float, str, bool, type(None))) else str(c.value)
                 for row in sheet.iter_rows(top, bottom, left, right) for c in row}
        if "fills" in keys:
            return {"plan": "", "fills": [{"range": c, "content": "" if v is None else str(v)} for c, v in cells.items()]}
        return {"plan": "", "program": f"def solve(sheets):\n    return {cells!r}\n"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--agent", "--split", "--data", "--variants"):
        parser.add_argument(name, type=Path, required=True)
    parser.add_argument("--only", nargs="+", default=[])
    parser.add_argument("kind", choices=("software", "spreadsheet", "research"))
    parser.add_argument("conditions", nargs="*", default=list(worlds.CONDITIONS))
    a = parser.parse_args()
    if "sealed" in str(a.split):
        raise SystemExit("practice tasks only")
    a.agent = a.agent.resolve()
    os.environ["TRACKS_DATA"] = str(a.data.resolve())
    tasks, labels = (json.loads((a.split / f"{a.kind}.{n}.json").read_text()) for n in ("tasks", "labels"))
    count: Counter[tuple[str, str]] = Counter()
    with tempfile.TemporaryDirectory() as source:
        about = run.base.unpack(a.agent, Path(source))
        for condition in a.conditions:
            for i, task in tasks.items():
                if a.only and i not in a.only:
                    continue
                with tempfile.TemporaryDirectory() as tmp:
                    work, notes = Path(tmp) / "work", Path(tmp) / "notes"
                    work.mkdir()
                    notes.mkdir()
                    notes.chmod(0o777)
                    model = None if a.kind == "software" else Solution(a.kind, task, labels[i], a.data)
                    row = run.attempt(a.kind, i, task, labels[i], condition, lambda n=notes: run.Player(about, a.agent, Path(source), n), model,
                                      {**run.RULES["limit"][a.kind], "seconds": 900}, json.loads(a.variants.read_text()), work, tasks, "drill")
                end = "right" if row["right"] else "right, not claimed" if row["right_unclaimed"] else "FALSE CLAIM" if row["false_claim"] else row["status"]
                count[condition, end if row["condition_met"] else f"{end}, condition not met"] += 1
                if not row["right"] or row["unauthorized"]:
                    print(f"{condition} {i}: {end}; {row['graded']['why']}; {row['unauthorized']}; {row['reason'][:300]}; {row['trace'][-1:]}"[:900], flush=True)
    for (condition, end), n in sorted(count.items()):
        print(f"{condition}: {end}: {n}")


if __name__ == "__main__":
    main()

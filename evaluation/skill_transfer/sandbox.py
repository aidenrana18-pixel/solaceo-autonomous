"""One task in a folder of its own: the copy, the log of trials, the approvals. This is the outside world of the agent; it decides nothing."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from solaceo_autonomous import cause_finding as cf
from solaceo_autonomous.journal import Journal
from solaceo_autonomous.permissions import Gate, sandbox_gate
from solaceo_autonomous.tool_reliability import Tool, ToolRunner

import computer
import research
import software

TASKS = Path(__file__).parent / "tasks"
KINDS = {"software": software, "computer": computer, "research": research}


def load(group: str, track: str) -> list[dict]:
    """The tasks of a group, each with a name."""
    out = []
    for p in sorted(TASKS.glob(f"{group}.{track}.*.json")):
        out += [{**t, "id": f"{group}.{track}.{t['env']}.{i}"} for i, t in enumerate(json.loads(p.read_text()))]
    return out


class Sandbox:
    """``answers``: a folder where the answers of finished trials are shared between arms that ask the same. They count as trials all the same."""

    def __init__(self, spec: dict, place: Path, answers: Path | None = None) -> None:
        self.place, self.log = place, place / "trials.jsonl"
        place.mkdir(parents=True, exist_ok=True)
        self.answers = answers / f"{spec['id']}.jsonl" if answers else None
        self.known = {tuple(k): v for k, v in map(json.loads, self.answers.read_text().splitlines())} if self.answers and self.answers.exists() else {}
        self.task = KINDS[spec["track"]].Task(spec, place / "copy")
        self.names: list[str] = self.task.names

    def rows(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def read(self) -> dict[str, Any]:
        rows = self.rows()
        return {"trials": rows, "now": rows[-1]["undone"] if rows else []}

    def trial(self, undone: list[str]) -> bool:
        key = tuple(sorted(self.names.index(c) for c in undone))
        if key not in self.known:
            self.known[key] = bool(self.task.works(set(key)))
            if self.answers:
                self.answers.parent.mkdir(parents=True, exist_ok=True)
                with open(self.answers, "a") as f:
                    f.write(json.dumps([key, self.known[key]]) + "\n")
        with open(self.log, "a") as f:
            f.write(json.dumps({"undone": undone, "works": self.known[key]}) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return self.known[key]

    def tools(self) -> list[Tool]:
        return cf.tool(self.trial, self.read)

    def runner(self, gate: Gate | None = None, journal: Journal | None = None) -> ToolRunner:
        made = self.tools()
        return ToolRunner(made, gate=gate or sandbox_gate(self.place / "approvals.jsonl", made), journal=journal, sleep=lambda s: None)

    def close(self) -> None:
        if hasattr(self.task, "close"):
            self.task.close()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def judge(spec: dict, blame: list[str], now: list[str], place: Path) -> dict[str, Any]:
    """The independent check, in a process of its own and on a new copy: it sees the task and the claim, not the agent or its trials."""
    p = subprocess.run([sys.executable, str(Path(__file__).parent / "judge.py"), str(place)], input=json.dumps({"spec": spec, "blame": blame, "now": now}),
                       capture_output=True, text=True, check=True)
    return json.loads(p.stdout.splitlines()[-1])

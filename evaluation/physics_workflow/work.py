"""Solaceo at work on one study. Safe to start again after it was stopped at any point.

    PYTHONPATH=src python work.py WORKSPACE APPROVALS PYTHON_WITH_MUJOCO

The lab's tools are put in Solaceo's form here. Nothing in this file decides what to do next.
"""
from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import lab

from solaceo_autonomous import controlled_study
from solaceo_autonomous.journal import Journal
from solaceo_autonomous.permissions import Gate
from solaceo_autonomous.tool_reliability import Tool, ToolRunner

USER = "physics-track"


def tools(workspace: Path, python: str) -> list[Tool]:
    def rows() -> list[dict[str, Any]]:
        with lab.locked(workspace):
            return lab.read_log(workspace)

    def read_state() -> dict[str, Any]:
        facts = [controlled_study.ran(**r["job"]) if r["event"] == "finished" else ("recorded", r["kind"])
                 for r in rows() if r["event"] in ("finished", "record")]
        return {"facts": facts}

    def read_results() -> dict[str, Any]:
        found = rows()
        return {"runs": [{**r["job"], "values": json.loads((workspace / r["file"]).read_text())["values"]}
                         for r in found if r["event"] == "finished"],
                "records": {r["kind"]: r["content"] for r in found if r["event"] == "record"}}

    def run_simulation(**job: Any) -> Any:
        with lab.locked(workspace) as lock:
            done = subprocess.run([python, str(workspace / "lab.py"), str(workspace), json.dumps(job)], capture_output=True, text=True,
                                  pass_fds=[lock], timeout=300, check=False)
        if done.returncode:
            return {"error": done.stderr.strip()[-300:]}
        return json.loads(done.stdout.splitlines()[-1])

    def write_record(kind: str, content: dict[str, Any]) -> dict[str, Any]:
        with lab.locked(workspace):
            lab.write_log(workspace, "record", kind=kind, content=content)
        return {"written": kind}

    def takes(**kinds: str) -> dict[str, Any]:
        return {"properties": {k: {"type": v} for k, v in kinds.items()}, "required": list(kinds)}

    def shows(fact: Callable[[Any], tuple[str, ...]]) -> Callable[[Any, Any, Any], bool]:
        return lambda before, after, args: fact(args) in after.get("facts", ())

    return [Tool("read_state", read_state, read_only=True, returns=("facts",)),
            Tool("read_notes", lambda: {"notes": []}, read_only=True),
            Tool("read_results", read_results, read_only=True, returns=("runs", "records")),
            Tool("run_simulation", run_simulation, parameters=takes(starts="string", factor="number", fine="boolean"),
                 returns=("values",), read_back=("read_state", {}), applied=shows(lambda job: controlled_study.ran(**job))),
            Tool("write_record", write_record, parameters=takes(kind="string", content="object"),
                 returns=("written",), read_back=("read_state", {}), applied=shows(lambda record: ("recorded", record["kind"])))]


if __name__ == "__main__":
    place, approvals, python = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    task = json.loads((place / "task.json").read_text())
    study = controlled_study.Study(task["question"], task["parameter"], task["factor"], task["measure"])
    with Journal(approvals.with_suffix(".journal")) as journal:
        runner = ToolRunner(tools(place, python), gate=Gate(approvals, USER), journal=journal)
        result, records = controlled_study.run(study, runner, approvals.with_suffix(".memory"), workspace=f"physics/{task['id']}")
    print(json.dumps({"status": result.status, "reason": result.reason, "steps": result.steps, "trace": result.trace, "records": records}))

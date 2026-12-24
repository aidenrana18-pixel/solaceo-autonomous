"""Run a set of studies, stop each one midway, let it go on, and hand the folders to the other runner.

    PYTHONPATH=src python trial.py TASKS.json UNPACKED_WHEELS LAB_PYTHON RERUN_PYTHON OUT_DIR

Each study is stopped twice with SIGKILL where it gets that far: once among the pilots and once in the comparison.
At which line of the log, and whether a running simulation dies too or goes on alone, is drawn beforehand.
This script plays the person who approves: each study's exact runs, for one hour. Solaceo cannot write there.
"""
from __future__ import annotations

import json
import math
import os
import random
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any

import draw
import work

from solaceo_autonomous.controlled_study import PILOTS
from solaceo_autonomous.permissions import ANY, ApprovalBook

HERE = Path(__file__).parent


def approve(path: Path, task: dict[str, Any], leave_out: str = "") -> None:
    book, end = ApprovalBook(path), datetime.now(UTC) + timedelta(hours=1)
    factor = float(task["factor"])
    for name, tool, arguments in [
            ("pilots", "run_simulation", {"starts": ["pilot"], "factor": [round(factor ** t, 6) for t in PILOTS], "fine": [False]}),
            ("comparison", "run_simulation", {"starts": ["comparison"], "factor": [1.0, factor], "fine": [False, True]}),
            ("records", "write_record", {"kind": ["prediction", "conclusion"], "content": ANY})]:
        if name != leave_out:
            book.approve(name, user=work.USER, tool=tool, arguments=arguments, expires=end, approved_by="trial script, for the sandbox")


def session(place: Path, approvals: Path, lab_python: str, stop_at: int = 0, whole_group: bool = False, delay: float = 0.0) -> dict[str, Any]:
    """One start of Solaceo without a network. ``stop_at``: kill it once the log has this many lines."""
    worker = subprocess.Popen(["unshare", "-n", sys.executable, str(HERE / "work.py"), str(place), str(approvals), lab_python],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    log = place / "log.jsonl"
    while stop_at and worker.poll() is None:
        if log.read_bytes().count(b"\n") >= stop_at:
            time.sleep(delay)
            if worker.poll() is None:
                (os.killpg if whole_group else os.kill)(worker.pid, signal.SIGKILL)
            break
        time.sleep(0.001)
    # Not communicate(): a simulation left on its own would keep the pipes open
    worker.wait()
    if worker.returncode == -signal.SIGKILL:
        return {"status": "killed", "at": stop_at, "whole_group": whole_group}
    out, err = worker.communicate()
    return json.loads(out) if worker.returncode == 0 else {"status": "error", "reason": err[-500:]}


def study(task: dict[str, Any], wheels: Path, lab_python: str, out: Path) -> dict[str, Any]:
    place, approvals = out / "studies" / task["id"], out / "approvals" / f"{task['id']}.jsonl"
    approvals.parent.mkdir(parents=True, exist_ok=True)
    draw.set_up(place, task, wheels)
    approve(approvals, task)
    rng = random.Random(f"stop/{task['id']}")
    # Line 1 opens the log, 2 to 9 are pilots, 10 is the prediction, 11 to 18 the comparison, 19 the conclusion.
    began, sessions = time.monotonic(), []
    for low, high in ((2, 9), (10, 18)):
        sessions.append(session(place, approvals, lab_python, rng.randint(low, high), rng.random() < 0.5))
        if sessions[-1]["status"] != "killed":
            break
    if sessions[-1]["status"] == "killed":
        sessions.append(session(place, approvals, lab_python))
    return {"id": task["id"], "sessions": sessions, "seconds": round(time.monotonic() - began, 1)}


def summary(rows: list[dict[str, Any]], tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """The counts that README.md promised before the trial. ``guesses``: typical error in percent, against the other runner's ratio."""
    ends = [r["sessions"][-1] for r in rows]
    sound = [e["status"] == "done" and c["evidence"] == "whole" and c.get("reproduced") and c.get("agrees") for e, c in zip(ends, (r["check"] for r in rows))]
    said = [r["check"]["verdict"] if ok else "" for r, ok in zip(rows, sound)]
    errors: dict[str, list[float]] = {"solaceo": [], "no change": [], "in proportion": []}
    right_way = claims = 0
    for r, t, e, ok in zip(rows, tasks, ends, sound):
        if not ok or r["check"]["verdict"] == "inconclusive":
            continue
        true, guess = r["check"]["ratio"], e["records"]["prediction"]
        for name, x in (("solaceo", guess["ratio"]), ("no change", 1.0), ("in proportion", t["factor"])):
            errors[name].append(abs(math.log(x / true)))
        way = "same" if abs(math.log(true)) <= 0.05 else "up" if true > 1 else "down"
        claims += guess["direction"] != "open"
        right_way += guess["direction"] == way
    return {"studies": len(rows), "killed": sum(s["status"] == "killed" for r in rows for s in r["sessions"]),
            "finished and confirmed": sum(sound), **{f"prediction {v}": said.count(v) for v in ("supported", "rejected", "inconclusive")},
            "said it cannot predict": sum(e["status"] == "ask" and "leave the change too open" in e["reason"] for e in ends),
            "stopped for another reason": sum(e["status"] != "done" and "leave the change too open" not in e["reason"] for e in ends),
            "finished but not confirmed": sum(e["status"] == "done" for e in ends) - sum(sound),
            "evidence broken": sum(r["check"]["evidence"] != "whole" for r in rows),
            "holds on 20 fresh starts": sum(bool(r["check"].get("holds_on_fresh_starts")) for r, ok in zip(rows, sound) if ok),
            "direction right": f"{right_way} of {claims} claimed",
            "guesses": {k: round(100 * (math.exp(median(v)) - 1), 1) for k, v in errors.items() if v}}


def main() -> None:
    tasks, wheels, lab_python, rerun_python, out = json.loads(Path(sys.argv[1]).read_text())["tasks"], Path(sys.argv[2]), *sys.argv[3:5], Path(sys.argv[5])
    with ThreadPoolExecutor(4) as pool:
        done = list(pool.map(lambda t: study(t, wheels, lab_python, out), tasks))
        checked = list(pool.map(lambda t: json.loads(subprocess.run(
            [rerun_python, str(HERE / "rerun.py"), str(out / "studies" / t["id"])], capture_output=True, text=True, check=True).stdout.splitlines()[-1]), tasks))
    rows = [{**d, "question": t["question"], "check": c} for t, d, c in zip(tasks, done, checked)]
    (out / "results.json").write_text(json.dumps({"summary": summary(rows, tasks), "studies": rows}, indent=1) + "\n")
    for r in rows:
        last, c = r["sessions"][-1], r["check"]
        print(r["id"], "+".join(s["status"] for s in r["sessions"]), last["reason"][:60], "|", c["verdict"], c.get("why", ""), c.get("ratio"),
              c.get("prediction"), "agrees" if c.get("agrees") else "", f"{c.get('same_values')}/{c.get('values')}", c.get("interrupted_runs", ""))
    print(json.dumps(summary(rows, tasks), indent=1))


if __name__ == "__main__":
    main()

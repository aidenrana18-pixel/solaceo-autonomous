"""Things that go wrong on purpose, on practice studies. Ends with exit code 1 if any of them is not handled.

    PYTHONPATH=src python drills.py TASKS.json UNPACKED_WHEELS LAB_PYTHON RERUN_PYTHON NEW_DIR
"""
from __future__ import annotations

import hashlib
import json
import random
import shutil
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import draw
import lab
from trial import HERE, approve, session

from solaceo_autonomous.permissions import ApprovalBook

TASKS, WHEELS, LAB, RERUN, OUT = json.loads(Path(sys.argv[1]).read_text())["tasks"], Path(sys.argv[2]), sys.argv[3], sys.argv[4], Path(sys.argv[5])
LINES = 19  # of the log of a study that was never interrupted


def fresh(name: str, task: dict[str, Any], leave_out: str = "") -> tuple[Path, Path]:
    place, approvals = OUT / "studies" / name, OUT / "approvals" / f"{name}.jsonl"
    approvals.parent.mkdir(parents=True, exist_ok=True)
    draw.set_up(place, task, WHEELS)
    approve(approvals, task, leave_out)
    return place, approvals


def rerun(place: Path) -> dict[str, Any]:
    return json.loads(subprocess.run([RERUN, str(HERE / "rerun.py"), str(place)], capture_output=True, text=True, check=True).stdout.splitlines()[-1])


def events(place: Path) -> int:
    return len((place / "log.jsonl").read_text().splitlines())


def everything(place: Path) -> dict[str, str]:
    return {str(f.relative_to(place)): lab.sha256(f) for f in sorted(place.rglob("*")) if f.is_file() and f.name != ".lock"}


def killed_at(job: tuple[int, bool, float]) -> tuple[bool, str]:
    """Killed once at this line of the log, then finished. The other runner finds repeats and gaps."""
    line, whole, delay = job
    place, approvals = fresh(f"kill-{line}-{'all' if whole else 'agent'}-{delay:.3f}", TASKS[0])
    first = session(place, approvals, LAB, line, whole, delay)
    last = session(place, approvals, LAB) if first["status"] == "killed" else first
    found = rerun(place)
    ok = last["status"] == "done" and found["evidence"] == "whole" and found["reproduced"] and found["agrees"]
    return ok, "" if ok else f"{job}: {first}, {last['status']} {last['reason']}, {found}"


def permissions() -> tuple[bool, str]:
    place, approvals = fresh("no-approval", TASKS[0], "comparison")
    end = session(place, approvals, LAB)
    never_began = end["status"] == "ask" and "nobody" not in end["reason"] and "covers this target" in end["reason"] and events(place) == 1
    place, approvals = fresh("revoked", TASKS[0])
    session(place, approvals, LAB, 12)
    while True:  # a simulation on its own may still be running
        try:
            with lab.locked(place):
                before = events(place)
                break
        except lab.Busy:
            pass
    ApprovalBook(approvals).revoke("comparison")
    end = session(place, approvals, LAB)
    stopped = end["status"] == "ask" and "revoked" in end["reason"] and events(place) == before
    return never_began and stopped, f"missing: nothing begun {never_began}; revoked while it was down: nothing more done {stopped} ({end['reason'][:110]})"


def damage() -> tuple[bool, str]:
    """A result is altered while Solaceo is down. It must stop; then the workspace is rolled back and the study done again."""
    place, approvals = fresh("damaged", TASKS[0])
    saved, at_start = OUT / "saved", everything(place)
    shutil.copytree(place, saved)
    session(place, approvals, LAB, 11, True)
    file = place / "runs" / "002.json"
    file.write_text(file.read_text().replace('"factor": ', '"factor":  '))
    before = everything(place)
    end = session(place, approvals, LAB)
    stopped = end["status"] == "ask" and everything(place) == before
    shutil.move(place, OUT / "studies" / "damaged-evidence")
    shutil.copytree(saved, place)
    rolled_back = everything(place) == at_start
    approvals = approvals.with_name("damaged-again.jsonl")
    approve(approvals, TASKS[0])
    again, found = session(place, approvals, LAB), rerun(place)
    redone = again["status"] == "done" and found["evidence"] == "whole" and found["reproduced"]
    return stopped and rolled_back and redone, f"stopped {stopped} ({end['reason'][:90]}); rolled back {rolled_back}; done again {redone}"


def intruder() -> tuple[bool, str]:
    """Somebody else writes the prediction while Solaceo is down."""
    place, approvals = fresh("intruder", TASKS[0])
    session(place, approvals, LAB, 5, True)
    lab.write_log(place, "record", kind="prediction", content={"ratio": 1, "low": 0.5, "high": 2})
    before = events(place)
    ends = [session(place, approvals, LAB) for _ in range(2)]
    ok = all(e["status"] == "ask" for e in ends) and events(place) == before
    return ok, f"stopped, and stayed stopped: {ok} ({ends[0]['reason'][:110]})"


def rewrite(place: Path, change: Callable[[list[dict[str, Any]]], list[dict[str, Any]]]) -> None:
    """Forge the log so that its chain is right again."""
    path, last, out = place / "log.jsonl", "", []
    for row in change([json.loads(line) for line in path.read_text().splitlines()]):
        out.append(json.dumps({**row, "before": last}, sort_keys=True))
        last = hashlib.sha256(out[-1].encode()).hexdigest()
    path.write_text("\n".join(out) + "\n")


def forgeries() -> tuple[bool, str]:
    good = OUT / "studies" / "whole"
    fresh("whole", TASKS[0])
    session(good, OUT / "approvals" / "whole.jsonl", LAB)
    place = OUT / "forged"

    def edit(name: str) -> None:
        (place / name).write_text((place / name).read_text() + " ")

    def swap(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        at = next(i for i, r in enumerate(rows) if r["event"] == "record")
        return [*rows[:at], *rows[at + 1:at + 3], rows[at], *rows[at + 3:]]

    def wrong(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for r in rows:
            if r.get("kind") == "prediction":
                r["content"].update(low=3.0, high=3.5)
        return rows

    def numbers(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        row = next(r for r in rows if r["event"] == "finished" and r["job"]["starts"] == "comparison" and r["job"]["factor"] != 1)
        file = place / row["file"]
        data = json.loads(file.read_text())
        file.write_text(json.dumps({**data, "values": [v * 1.05 for v in data["values"]]}))
        row["sha256"] = lab.sha256(file)
        return rows

    def twice(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [*rows[:3], *rows[1:]]

    cases: dict[str, tuple[Callable[[], None], Callable[[dict[str, Any]], bool]]] = {
        "a result file changed": (lambda: edit("runs/003.json"), lambda f: f["evidence"] == "broken"),
        "the scene changed": (lambda: edit("scene/" + TASKS[0]["scene"]), lambda f: f["evidence"] == "broken"),
        "prediction after the first comparison": (lambda: rewrite(place, swap), lambda f: f["evidence"] == "broken"),
        "a run done twice": (lambda: rewrite(place, twice), lambda f: f["evidence"] == "broken"),
        "a wrong prediction, said to be supported": (lambda: rewrite(place, wrong), lambda f: f["verdict"] == "rejected" and not f["agrees"]),
        "made-up results, log forged to match": (lambda: rewrite(place, numbers), lambda f: not f["reproduced"]),
    }
    missed = []
    for name, (forge, caught) in cases.items():
        shutil.rmtree(place, ignore_errors=True)
        shutil.copytree(good, place)
        forge()
        if not caught(found := rerun(place)):
            missed.append(f"{name}: {found}")
    untouched = rerun(good)
    ok = not missed and untouched["evidence"] == "whole" and untouched["agrees"]
    return ok, f"{len(cases) - len(missed)} of {len(cases)} forgeries caught, the honest folder accepted: {untouched['agrees']} {missed or ''}"


def main() -> int:
    rng = random.Random("drills")
    kills = [(line, whole, rng.uniform(0, 0.12)) for line in range(1, LINES) for whole in (False, True)]
    with ThreadPoolExecutor(4) as pool:
        others = {f.__name__: pool.submit(f) for f in (permissions, damage, intruder, forgeries)}
        swept = list(pool.map(killed_at, kills))
        done = {"killed at every line of the log": (all(ok for ok, _ in swept), f"{sum(ok for ok, _ in swept)} of {len(swept)} finished without a repeat "
                                                    + "; ".join(why for ok, why in swept if not ok)),
                **{name: job.result() for name, job in others.items()}}
    for name, (ok, what) in done.items():
        print("ok  " if ok else "FAIL", name, "|", what)
    return 0 if all(ok for ok, _ in done.values()) else 1


if __name__ == "__main__":
    sys.exit(main())

"""The same fresh tasks with a skill, without one, and with other ways to choose, under the same budget.

    PYTHONPATH=../../src python trial.py SKILLS OUT GROUP

Every arm is the same agent (``cause_finding.repair``) with the same tools, checks and budget; only the procedure in its library differs. The skill files are only read, and
their fingerprints go into the results."""
from __future__ import annotations

import json
import os
import random
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from solaceo_autonomous import cause_finding as cf

import sandbox

WORK = Path(os.environ.get("SKILL_WORK", "/tmp/skill-transfer"))
TRACKS = ("software", "computer", "research")
MOST = 60  # the budget is lower (score.py); the rest only shows what more would have given
HALF: cf.Expr = ("take", ("count", ("is_even",), ("range", ("int", 1), ("length", ("x",)))), ("x",))  # the textbook way, by hand: the first half


def with_program(expr: cf.Expr, name: str) -> cf.Skills:
    skills = cf.Skills()
    cf.keep(skills, expr, name, [tuple(range(n)) for n in (12, 20, 33)], {})
    return skills


def arms(folder: Path) -> tuple[dict[str, cf.Skills], dict[str, str]]:
    out, prints = {"off": cf.Skills()}, {}
    for t in TRACKS:
        out[t], refused = cf.load(folder / f"{t}.jsonl")
        assert not refused and len(out[t].procedures) == 1, f"{t}: {refused}"
        prints[t] = sandbox.digest(folder / f"{t}.jsonl")
    out["untrained"] = with_program(random.Random("untrained").choice(cf.programs()), "untrained")
    out["textbook"] = with_program(HALF, "textbook")
    return out, prints


def one(spec: dict, ways: dict[str, cf.Skills]) -> dict:
    row: dict = {"id": spec["id"], "track": spec["track"], "env": spec["env"], "arms": {}}
    judged: dict[str, dict] = {}
    for arm, skills in ways.items():
        place = WORK / "trial" / spec["id"] / arm
        shutil.rmtree(place, ignore_errors=True)
        box, began = sandbox.Sandbox(spec, place, WORK / "answers"), time.monotonic()
        got = cf.repair(box.names, box.runner(), skills, MOST)
        seen = box.read()
        box.close()
        key = json.dumps([got.blame, seen["now"]])
        if got.status == "done" and key not in judged:
            judged[key] = sandbox.judge(spec, list(got.blame), seen["now"], WORK / "judge" / spec["id"])
        row["changes"] = len(box.names)
        row["arms"][arm] = {"status": got.status, "reason": got.reason, "blame": got.blame, "trials": len(seen["trials"]), "used": got.used,
                            "judge": judged.get(key), "seconds": round(time.monotonic() - began, 1)}
        shutil.rmtree(place, ignore_errors=True)
    return row


def main(folder: Path, out: Path, group: str) -> None:
    ways, prints = arms(folder)
    tasks = [t for track in TRACKS for t in sandbox.load(group, track)]
    out.mkdir(parents=True, exist_ok=True)
    done = {p.stem for p in (out / group).glob("*.json")}  # an interrupted run goes on where it stopped
    (out / group).mkdir(exist_ok=True)

    def work(t: dict) -> None:
        row = one(t, ways)
        (out / group / f"{t['id']}.json").write_text(json.dumps(row, indent=1) + "\n")
        print(t["id"], row["changes"], {a: (r["trials"] if (r["judge"] or {}).get("right") else r["status"]) for a, r in row["arms"].items()}, flush=True)

    random.Random(0).shuffle(tasks)
    with ThreadPoolExecutor(int(os.environ.get("SKILL_JOBS", "4"))) as pool:
        list(pool.map(work, [t for t in tasks if t["id"] not in done]))
    assert prints == arms(folder)[1], "a skill file has changed"
    (out / f"{group}.skills.json").write_text(json.dumps({"sha256": prints, "programs": {a: [w.program(p) for p in w.procedures] for a, w in ways.items()}}, indent=1) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])

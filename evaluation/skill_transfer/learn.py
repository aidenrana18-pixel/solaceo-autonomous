"""Learn one procedure per track from its practice tasks, and freeze it.

    PYTHONPATH=../../src python learn.py OUT software computer research

Half of the practice tasks are solved one change at a time without a limit. On them all short programs are rehearsed on paper. The five best are tried for real on the
other half. Each track sees its own tasks only."""
from __future__ import annotations

import json
import os
import random
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from solaceo_autonomous import cause_finding as cf

import sandbox

WORK = Path(os.environ.get("SKILL_WORK", "/tmp/skill-transfer"))


def main(out: Path, track: str) -> None:
    tasks = sandbox.load("practice", track)
    random.Random(f"learn/{track}").shuffle(tasks)
    first, second = tasks[::2], tasks[1::2]
    count = 0

    def solve(t: dict, choose: cf.Choose) -> tuple[int, frozenset[int], int]:
        nonlocal count
        count += 1
        place = WORK / "learn" / track / str(count)
        shutil.rmtree(place, ignore_errors=True)
        box = sandbox.Sandbox(t, place, WORK / "answers")
        n, asked = len(box.names), {frozenset(), frozenset(range(len(box.names)))}

        def works(undone: frozenset[int]) -> bool:
            asked.add(undone)
            return box.trial([box.names[i] for i in sorted(undone)])

        try:
            blame = cf.isolate(n, works, choose)
        except cf.Stuck:
            blame, asked = frozenset(), set(range(200))  # type: ignore[arg-type]
        box.close()
        shutil.rmtree(place, ignore_errors=True)
        return n, blame, len(asked)

    def every(ts: list[dict], choose: cf.Choose) -> list[tuple[int, frozenset[int], int]]:
        with ThreadPoolExecutor(int(os.environ.get("SKILL_JOBS", "4"))) as pool:
            return list(pool.map(lambda t: solve(t, choose), ts))

    slow = every(first, cf.program(cf.ONE_BY_ONE))
    tried: list[dict] = []

    def measure(choose: cf.Choose) -> float:
        got = [r[2] for r in every(second, choose)]
        tried.append({"trials": got})
        return mean(got)

    skills = cf.Skills()
    made = cf.learn(skills, track, [(n, blame) for n, blame, _ in slow], measure)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{track}.jsonl"
    path.unlink(missing_ok=True)
    cf.save(skills, path)
    note = {"track": track, "practice": len(tasks), "changes": [n for n, _, _ in slow], "to_blame": [len(b) for _, b, _ in slow], "trials_one_by_one": [k for _, _, k in slow], "tried": tried,
            "best_on_paper": cf.rehearse([(n, b) for n, b, _ in slow]), "procedure": made and {"skill": made.skill, "evidence": dict(made.evidence)},
            "program": made and skills.program(made), "sha256": sandbox.digest(path)}
    (out / f"{track}.learned.json").write_text(json.dumps(note, indent=1) + "\n")
    print(track, note["program"], note["procedure"], "one by one:", sorted(note["trials_one_by_one"]), sorted(tried[0]["trials"]))


if __name__ == "__main__":
    for t in sys.argv[2:]:
        main(Path(sys.argv[1]), t)

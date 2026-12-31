"""Practice tasks that nobody here has seen, from outside every existing set: python unseen.py draw|check --data DIR [--kinds KIND...] [--set dev]

The rule, written before the draw. The baseline, the reserve and the sealed sets are neither used nor opened, and nothing drawn here can be in them:

- Bugs: SWE-rebench V2, the same demands as in ../../three_tracks/draw.py, but only projects that have no bug from 2025 on. Every earlier set took one bug per project from 2025 on, so none of these
  projects was ever in a draw. One bug per project.
- Spreadsheets: first the practice tasks that were drawn in phase 1 and never run. Then requests of the first SpreadsheetBench (912) whose forum thread is not in the checked edition (400), which every earlier
  set came from. The checkers of that edition did not take these, some for faults, so they are reported apart. One per thread, kept only if the published answers of all its workbooks pass here.
- Lab: ScienceWorld variations of the training part that are in no list of ours, one for each kind of experiment. The sealed sets come from its test part.

The order is fixed by SEED. The first that can be graded here are kept; a dropped one is replaced by the next. No text of a task is printed. Whoever changes Solaceo does not read a task before it was run.
``--set dev`` draws, by the same rule and from what is left, tasks to work on: they are read, run with a free model and built on. The unseen ones are never among them.
``--set dev-2 --kinds software`` (30 December) draws 10 more bugs the same way, once the bugs of ``dev`` were used up: none from a project that ``unseen`` or ``dev`` drew, kept or not.
``--set dev-3 --kinds software`` (31 December) draws 10 more, once ``dev-2`` was used up: none from a project that ``unseen``, ``dev`` or ``dev-2`` drew, kept or not.

Web pages come from ../new_pages/write.py with another model than before, see README.md.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import signal
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
TRACKS = HERE.parents[1] / "three_tracks"
sys.path.insert(0, str(TRACKS))
import draw as phase1

BUGS_ONLY = {"software": 10, "spreadsheet": 0, "research": 0}
SIZES = {"dev-3": BUGS_ONLY, "dev-2": BUGS_ONLY, "unseen": {"software": 12, "spreadsheet": 20, "research": 30}, "dev": {"software": 12, "spreadsheet": 50, "research": 60}}
SPARE_BUGS = {"software": 40, "spreadsheet": 0, "research": 0}
SPARES = {"dev-3": SPARE_BUGS, "dev-2": SPARE_BUGS, "unseen": {"software": 40, "spreadsheet": 80, "research": 3}, "dev": {"software": 40, "spreadsheet": 200, "research": 6}}
SET = "unseen"
SEED = "unseen-1"


def before(kind: str) -> set[str]:
    """What the earlier sets drew, kept or not: a later set leaves all of it alone."""
    return {i for name in {"unseen": (), "dev": ("unseen",), "dev-2": ("unseen", "dev")}.get(SET, ("unseen", "dev", "dev-2")) for i in json.loads((HERE / name / "ids.json").read_text())[kind]}


def listed(split: str) -> dict[str, list[str]]:
    return dict(json.loads((TRACKS / f"tasks/{split}.ids.json").read_text()))


def software(data: Path, rng: random.Random) -> list[str]:
    import pyarrow.parquet as pq
    by_repo: dict[str, list[tuple[str, str]]] = {}
    for row in pq.read_table(data / "swe-rebench-v2.parquet", columns=["instance_id", "repo", "language", "created_at", "license", "meta"]).to_pylist():
        judged = row["meta"]["llm_metadata"] or {}
        if (row["language"] == "python" and row["license"] and judged.get("code") == "A" and (judged.get("confidence") or 0) >= 0.9
                and judged.get("intent_completeness") == "complete" and row["repo"].split("/")[1].lower() not in phase1.USED_PROJECTS):
            by_repo.setdefault(row["repo"].lower(), []).append((row["created_at"], row["instance_id"]))
    taken = before("software")
    picks = [rng.choice(sorted(rows))[1] for _, rows in sorted(by_repo.items())
             if max(rows)[0] < phase1.PROTOCOL["software"]["created_from"] and not taken & {i for _, i in rows}]
    rng.shuffle(picks)
    return picks[:SPARES[SET]["software"]]


def spreadsheet(data: Path, rng: random.Random) -> list[str]:
    used = set(json.loads((TRACKS / "tasks/practice.used.json").read_text())["spreadsheet"])
    left = [i for i in listed("practice")["spreadsheet"] if i not in used and SET == "unseen"]
    checked = {str(r["id"]).split("-")[0] for r in json.loads((data / "spreadsheetbench/dataset.json").read_text())}
    threads = {i.split("-")[0]: i for i in sorted(str(r["id"]) for r in json.loads((data / "first/dataset.json").read_text()))}
    others = sorted(i for thread, i in threads.items() if thread not in checked and thread not in {i.split("-")[0] for i in before("spreadsheet")})
    rng.shuffle(others)
    return left + others[:SPARES[SET]["spreadsheet"]]


def research(rng: random.Random) -> list[str]:
    from scienceworld import ScienceWorldEnv
    known = {i for split in ("practice", "baseline") for i in listed(split)["research"]} | before("research")
    lab, out = ScienceWorldEnv(""), []
    for kind in lab.get_task_names():
        lab.load(kind, 0, "")
        pool = [f"{kind}:{v}" for v in lab.get_variations_train() if f"{kind}:{v}" not in known]
        rng.shuffle(pool)
        out += pool[:SPARES[SET]["research"]]
    lab.close()
    return out


def first_edition(ids: list[str], data: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Tasks, labels, and for each the other workbooks of the same request."""
    rows = {str(r["id"]): r for r in json.loads((data / "first/dataset.json").read_text())}
    tasks, labels, others = {}, {}, {}
    for i in ids:
        folder = data / "first/spreadsheet" / i
        pairs = [(str(p.relative_to(data)), str(p.with_name(p.name.replace("_input", "_answer")).relative_to(data))) for p in sorted(folder.glob("*_input.xlsx"))]
        instruction = f"{rows[i]['instruction']} The answer belongs in {rows[i]['answer_position']}."
        made = [({"file": start, "instruction": instruction}, {"golden": end, "answer_position": rows[i]["answer_position"], "answer_sheet": rows[i].get("answer_sheet")}) for start, end in pairs]
        (tasks[i], labels[i]), others[i] = made[0], made[1:]
    return tasks, labels, others


def _check(job: tuple[str, str, Any, Any, list[Any]]) -> tuple[str, str]:
    kind, i, task, label, others = job
    if SET == "dev" and kind == "spreadsheet":  # a workbook that takes minutes to compare only holds everything up
        signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError("too large to compare in time")))
        signal.alarm(120)
    for task_, label_ in ((task, label), *others):
        if why := phase1._check((kind, i, task_, label_))[1]:
            return i, why
    signal.alarm(0)
    return i, ""


def check(kind: str, ids: list[str], data: Path) -> None:
    others: dict[str, Any] = {}
    if kind == "spreadsheet":
        old = set(listed("practice")["spreadsheet"])
        tasks, labels = phase1.build(kind, [i for i in ids if i in old], data)
        more = first_edition([i for i in ids if i not in old], data)
        tasks, labels, others = {**tasks, **more[0]}, {**labels, **more[1]}, more[2]
    else:
        tasks, labels = phase1.build(kind, ids, data)
    size, share = SIZES[SET][kind], SIZES[SET][kind] // 30
    kept: list[str] = []
    dropped: dict[str, str] = {}
    waiting = [i for i in ids if i in tasks]
    with ProcessPoolExecutor(3) as pool:
        while waiting and len(kept) < size:
            if kind == "research":  # as many for each kind of experiment
                done = Counter(i.split(":")[0] for i in kept)
                waiting = [i for i in waiting if done[i.split(":")[0]] < share]
                batch = list({i.split(":")[0]: i for i in reversed(waiting)}.values())
            else:
                batch = waiting[:size - len(kept)]
            waiting = [i for i in waiting if i not in batch]
            for i, why in pool.map(_check, [(kind, i, tasks[i], labels[i], others.get(i, [])) for i in batch]):
                if why:
                    dropped[i] = why
                else:
                    kept.append(i)
            print(f"{kind}: {len(kept)} kept, {len(dropped)} dropped", flush=True)
    kept.sort(key=ids.index)
    for name, what in (("tasks", {i: tasks[i] for i in kept}), ("labels", {i: labels[i] for i in kept}), ("dropped", dropped)):
        phase1.write(HERE / f"{SET}/{kind}.{name}.json", what)
    if kind == "spreadsheet" and SET == "unseen":  # the workbooks go along, because the paid machine has no other source
        for i in kept:
            for file in (tasks[i]["file"], labels[i]["golden"]):
                (HERE / "data" / file).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(data / file, HERE / "data" / file)


def main() -> None:
    global SET, SEED
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=("draw", "check"))
    parser.add_argument("--data", type=Path, required=True, help="swe-rebench-v2.parquet, spreadsheetbench (the checked edition) and first (the first edition)")
    parser.add_argument("--kinds", nargs="+", default=list(SIZES["unseen"]), choices=list(SIZES["unseen"]))
    parser.add_argument("--set", default="unseen", choices=list(SIZES))
    a = parser.parse_args()
    SET, SEED = a.set, a.set if a.set in ("dev-2", "dev-3") else f"{a.set}-1"
    data = a.data.resolve()
    os.environ["TRACKS_DATA"] = str(data)
    file = HERE / SET / "ids.json"
    if a.step == "draw":
        if file.exists():
            raise SystemExit("already drawn")
        ways = {"software": lambda rng: software(data, rng), "spreadsheet": lambda rng: spreadsheet(data, rng), "research": research}
        phase1.write(file, {kind: ways[kind](random.Random(f"{SEED} {kind}")) for kind in a.kinds})
        return
    for kind in a.kinds:
        check(kind, json.loads(file.read_text())[kind], data)


if __name__ == "__main__":
    main()

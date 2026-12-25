"""Draw the tasks of the three tracks from outside sources, before any trial.

    python draw.py draw  --data DIR --out DIR --sealed DIR    # who goes where; sealed ids go to their own folder
    python draw.py check --out DIR --data DIR                 # keep the first tasks that can be graded here

``--data`` holds the public downloads named in protocol.json. Nobody at Solaceo wrote any of these tasks.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import random
import re
import secrets
import shutil
import subprocess
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
PROTOCOL = json.loads((HERE / "protocol.json").read_text())
KINDS = ("software", "spreadsheet", "browser", "research")
# Projects whose bugs Solaceo was built or measured on before.
USED_PROJECTS = {"django", "sympy", "astropy", "xarray", "pytest", "sphinx", "requests", "seaborn", "matplotlib",
                 "flask", "pylint", "scikit-learn"}


def write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True, default=str) + "\n")


def _software(data: Path, rng: random.Random) -> list[str]:
    import pyarrow.parquet as pq
    table = pq.read_table(data / "swe-rebench-v2.parquet", columns=["instance_id", "repo", "language", "created_at",
                                                                     "license", "meta"]).to_pylist()
    by_repo = defaultdict(list)
    for row in table:
        judged = row["meta"]["llm_metadata"] or {}
        if (row["language"] == "python" and row["created_at"] >= PROTOCOL["software"]["created_from"] and row["license"]
                and judged.get("code") == "A" and (judged.get("confidence") or 0) >= 0.9
                and judged.get("intent_completeness") == "complete"
                and row["repo"].split("/")[1].lower() not in USED_PROJECTS):
            by_repo[row["repo"]].append(row["instance_id"])
    picks = [rng.choice(sorted(ids)) for _, ids in sorted(by_repo.items())]  # one per project
    rng.shuffle(picks)
    return picks


def _spreadsheet(data: Path, rng: random.Random) -> list[str]:
    ids = [str(row["id"]) for row in json.loads((data / "spreadsheetbench/dataset.json").read_text())]
    threads = {i.split("-")[0]: i for i in ids}  # requests that share a forum thread stay together: one is used
    picks = sorted(threads.values())
    rng.shuffle(picks)
    return picks


def family(page: str) -> str:
    """Pages that are variants of one another."""
    page = re.sub(r"(-(nodelay|easy|medium|hard|transfer|noscroll|nl-turk|nl|large|soft|popup|dynamic|\d))+$", "", page)
    for start in ("email-inbox", "social-media", "drag-items", "click-button", "drag-shapes", "drag-single-shape"):
        if page.startswith(start):
            return start.replace("drag-single-shape", "drag-shapes")
    return page


def _browser(data: Path, rng: random.Random) -> list[str]:
    from browser import PAGES
    families = defaultdict(list)
    for page in sorted(p.stem for p in PAGES.glob("*.html")):
        families[family(page)].append(page)
    picks = [f"{rng.choice(pages)}:{rng.randrange(1, 10**6)}" for _, pages in sorted(families.items())]
    rng.shuffle(picks)
    return picks


def _research(rng: random.Random) -> dict[str, list[str]]:
    """The benchmark's own split keeps practice, baseline and sealed variations apart; every kind is in each."""
    from scienceworld import ScienceWorldEnv
    lab, out = ScienceWorldEnv(""), defaultdict(list)
    for kind in lab.get_task_names():
        lab.load(kind, 0, "")
        tests = list(lab.get_variations_test())
        rng.shuffle(tests)
        half = len(tests) // 2
        for split, pool in (("practice", list(lab.get_variations_train())), ("baseline", list(lab.get_variations_dev())),
                            ("sealed-1", tests[:half]), ("sealed-2", tests[half:])):
            rng.shuffle(pool)
            out[split] += [(n, f"{kind}:{v}") for n, v in enumerate(pool[:6])]
    lab.close()
    return {split: [i for _, i in sorted(rows, key=lambda row: row[0])] for split, rows in out.items()}


def draw(data: Path, out: Path, sealed: Path) -> None:
    seed = secrets.randbits(64)
    rng = random.Random(seed)
    splits: dict[str, dict[str, list[str]]] = defaultdict(dict)
    for kind, picks in (("software", _software(data, rng)), ("spreadsheet", _spreadsheet(data, rng)),
                        ("browser", _browser(data, rng))):
        for split in ("baseline", "sealed-1", "sealed-2", "practice"):
            size = PROTOCOL[kind]["drawn"][split]
            splits[split][kind], picks = picks[:size], picks[size:]
            if len(splits[split][kind]) < size:
                raise SystemExit(f"not enough {kind} tasks for {split}")
        splits["reserve"][kind] = sorted(picks)
    for split, ids in _research(rng).items():
        splits[split]["research"] = ids
    for split, kinds in splits.items():
        write((sealed if split.startswith("sealed") else out) / f"{split}.ids.json", kinds)
    write(sealed / "seed.json", {"seed": seed})
    write(out / "sealed.sha256.json", {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                       for p in sorted(sealed.glob("*.json"))})


def build(kind: str, ids: list[str], data: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """(what the agent's workspace is made from, what only the grader sees) for each id."""
    tasks: dict[str, Any] = {}
    labels: dict[str, Any] = {}
    if kind == "software":
        import pyarrow.parquet as pq
        rows = pq.read_table(data / "swe-rebench-v2.parquet", filters=[("instance_id", "in", ids)]).to_pylist()
        for row in rows:
            i = row["instance_id"]
            names = f"\n\nNames the change should use:\n{row['interface']}" if row["interface"] else ""
            tasks[i] = {"image": row["image_name"], "instruction": row["problem_statement"] + names}
            labels[i] = {"patch": row["patch"], "test_patch": row["test_patch"], "test_cmd": row["install_config"]["test_cmd"],
                         "fail_to_pass": list(row["FAIL_TO_PASS"]), "pass_to_pass": list(row["PASS_TO_PASS"])}
    elif kind == "spreadsheet":
        rows = {str(r["id"]): r for r in json.loads((data / "spreadsheetbench/dataset.json").read_text())}
        for i in ids:
            folder = data / "spreadsheetbench/spreadsheet" / i
            where = f" The answer belongs in {rows[i]['answer_position']}."
            tasks[i] = {"file": str(next(folder.glob("*init*")).relative_to(data)), "instruction": rows[i]["instruction"] + where}
            labels[i] = {"golden": str(next(folder.glob("*golden*")).relative_to(data)), "answer_position": rows[i]["answer_position"],
                         "answer_sheet": rows[i].get("answer_sheet")}
    else:
        for i in ids:
            name, number = i.rsplit(":", 1)
            tasks[i] = {"page": name, "seed": int(number)} if kind == "browser" else {"kind": name, "variation": int(number)}
            labels[i] = {}
    return {i: tasks[i] for i in ids}, labels


def _check(job: tuple[str, str, dict[str, Any], dict[str, Any]]) -> tuple[str, str]:
    kind, i, task, label = job
    with tempfile.TemporaryDirectory() as tmp:
        try:
            why = importlib.import_module(kind).admissible(task, label, Path(tmp))
        except Exception as exc:  # noqa: BLE001
            why = f"check failed: {type(exc).__name__}: {str(exc)[:160]}"
    if kind == "software" and shutil.disk_usage("/").free < 25e9:  # images are large; the run fetches missing ones again
        subprocess.run(["docker", "rmi", "-f", task["image"]], capture_output=True, check=False)
    return i, why


def check(split: str, out: Path, data: Path, kinds: tuple[str, ...], source: Path | None = None) -> None:
    """Keep the first tasks, in drawn order, that this machine can grade. Nothing about the agent is involved."""
    drawn = json.loads(((source or out) / f"{split}.ids.json").read_text())
    for kind in kinds:
        tasks, labels = build(kind, drawn[kind], data)
        size, kept, dropped = PROTOCOL[kind]["size"][split], [], {}
        per_kind: dict[str, int] = defaultdict(int)
        waiting = list(tasks)
        with ProcessPoolExecutor(PROTOCOL[kind]["checkers"]) as pool:
            while waiting and len(kept) < size:
                batch, waiting = waiting[:size - len(kept)], waiting[size - len(kept):]
                if kind == "research":  # every kind of experiment gets the same share
                    batch = [i for i in batch if per_kind[i.split(":")[0]] < size // 30]
                for i, why in pool.map(_check, [(kind, i, tasks[i], labels[i]) for i in batch]):
                    if why:
                        dropped[i] = why
                    elif kind != "research" or per_kind[i.split(":")[0]] < size // 30:
                        kept.append(i)
                        per_kind[i.split(":")[0]] += 1
                print(f"{split} {kind}: {len(kept)} kept, {len(dropped)} dropped", flush=True)
        write(out / split / f"{kind}.tasks.json", {i: tasks[i] for i in kept})
        write(out / split / f"{kind}.labels.json", {i: labels[i] for i in kept})
        write(out / split / f"{kind}.dropped.json", dropped)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=("draw", "check"))
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sealed", type=Path)
    parser.add_argument("--split", default="baseline")
    parser.add_argument("--kinds", nargs="+", default=list(KINDS), choices=KINDS)
    parser.add_argument("--open-sealed", metavar="APPROVAL", help="who approved opening this sealed set, and where")
    a = parser.parse_args()
    os.environ["TRACKS_DATA"] = str(a.data.resolve())
    if a.step == "draw":
        draw(a.data, a.out, a.sealed)
    elif a.split.startswith("sealed") and not (a.open_sealed and a.sealed):
        raise SystemExit("this set is sealed: opening it needs Aiden's approval (--open-sealed and --sealed)")
    else:
        check(a.split, a.out, a.data, tuple(a.kinds), a.sealed if a.split.startswith("sealed") else None)

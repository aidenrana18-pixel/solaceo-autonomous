"""Draw the recorded failures (for the agent) and the fresh cases (for the judge only).

    PYTHONPATH=../../src:../../scripts python draw.py ALFRED CLUTRR OUT

OUT/practice/DOMAIN and OUT/recorded/DOMAIN: cases.jsonl with the verdict of the code as it is, and what is needed to repeat them.
OUT/fresh/DOMAIN-1.jsonl and -2.jsonl: never shown to the agent.
"""
from __future__ import annotations

import ast
import json
import random
import shutil
import sys
from pathlib import Path
from typing import Any

import eval_request_reader as reader
import eval_story_checker_fresh as stories
from cases import Bench

from solaceo_autonomous.campaign import clutrr

HERE = Path(__file__).parent
SEED = 20261225


def requests(rows: list[dict[str, Any]], tag: str) -> list[dict[str, Any]]:
    """Move requests only: the reader has no words for looking at things under a lamp, and says so."""
    return [{"id": f"{tag}-{i}-{j}", "text": text, "objects": row["objects"], "wanted": reader.recorded(row)}
            for i, row in enumerate(rows) if reader.recorded(row) is not None for j, text in enumerate(row["texts"])]


def family(path: Path, rules: dict, tag: str) -> list[dict[str, Any]]:
    rng = random.Random(SEED)
    return [{"id": f"{tag}-{i}", "text": r["story"], "people": r["people"], "wanted": r["label"], "not_wanted": stories.misread(r, rules, rng)}
            for i, r in enumerate(stories.load(path))]


def main() -> None:
    alfred, families, out = (Path(p) for p in sys.argv[1:4])
    out.mkdir(mode=0o700)
    rng = random.Random(SEED)
    train = reader.load(alfred, "train")
    rng.shuffle(train)
    names, fresh = train[: len(train) // 2], train[len(train) // 2:]  # the names of things come from rooms that are not in the fresh half
    learned = reader.learn_names(names)
    chains = json.loads((families / "gen_train23_test2to10_train.json").read_text())
    rules = clutrr.consolidate([[ast.literal_eval(r["edge_types"]), r["target_text"]] for r in chains])
    told = family(families / "gen_train23_test2to10_train.json", rules, "train")
    rng.shuffle(told)
    wild = [c for kind in ("clean", "disc", "irr", "sup")
            for c in family(families / f"rob_train_{kind}_23_test_all_23_test.json", rules, kind)]
    rng.shuffle(wild)
    a, b = requests(fresh, "new"), family(families / "gen_train23_test2to10_test.json", rules, "test")
    known = {x["text"].strip().lower().rstrip(". ") for x in requests(names, "old")}
    recorded = [c for split in ("valid_seen", "valid_unseen") for c in requests(reader.load(alfred, split), split)]
    known |= {x["text"].strip().lower().rstrip(". ") for x in recorded}
    unique: dict[str, dict[str, Any]] = {}
    for case in a:  # no wording that the agent has seen, and each wording once
        key = case["text"].strip().lower().rstrip(". ")
        if key not in known:
            unique.setdefault(key, case)
    a = list(unique.values())
    sets = {"practice/reader": requests(names[:1400], "practice"), "recorded/reader": recorded + requests(names[1400:], "log"), "practice/stories": told[:1000], "recorded/stories": b}
    for name, cases in sets.items():
        folder = out / name
        folder.mkdir(parents=True)
        for part in ("worker.py", "reader.py", "stories.py", "household.py", "../cases.py"):
            shutil.copy(HERE / "repro" / part, folder)
        (folder / "names.json").write_text(json.dumps(learned))
        with Bench(HERE.parents[1], folder, folder.name) as bench:
            verdicts = bench.verdicts(cases)
        (folder / "cases.jsonl").write_text("".join(json.dumps({**c, "verdict": v}) + "\n" for c, v in zip(cases, verdicts, strict=True)))
        print(name, len(cases), {v: verdicts.count(v) for v in ("right", "asked", "wrong")})
    (out / "fresh").mkdir()
    cut, half = len(a) * 2 // 3, 1000 + (len(told) - 1000) * 2 // 3
    for name, cases in {"reader-1": a[:cut], "reader-2": a[cut:], "stories-1": told[1000:half], "stories-2": told[half:] + wild}.items():
        (out / "fresh" / f"{name}.jsonl").write_text("".join(json.dumps(c) + "\n" for c in cases))
        print("fresh", name, len(cases))


if __name__ == "__main__":
    main()

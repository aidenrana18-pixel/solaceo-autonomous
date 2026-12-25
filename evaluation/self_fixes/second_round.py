"""Round 2: more recorded failures for the agent, and fresh variants of what it repairs for the judge.

    PYTHONPATH=../../src python second_round.py recorded DATA DATA2           requests of round 1, practice and fresh 1, all recorded now
    PYTHONPATH=../../src python second_round.py variants DATA2 PROPOSALS      after the agent has run

A variant is a recorded request with other things and another place of the same room put in, and with the goal that then follows. DATA2/fresh/reader-1.jsonl
holds up to 20 for each request that a proposed fix repaired, and one for each of 2,500 requests that were already read right. Fresh 2 is copied unread.
"""
from __future__ import annotations

import json
import random
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from cases import Bench

HERE = Path(__file__).resolve().parent
SEED = 20261226
EACH, RIGHT = 20, 2500
CONTAINERS = {"Bowl", "Box", "Cup", "Mug", "Pan", "Plate", "Pot"}


def jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def write(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def recorded(data: Path, new: Path) -> None:
    new.mkdir(mode=0o700)
    shutil.copytree(data / "recorded" / "reader", new / "recorded" / "reader")
    shutil.copytree(data / "fresh", new / "fresh")
    folder = new / "recorded" / "reader"
    fresh = jsonl(data / "fresh" / "reader-1.jsonl")
    with Bench(HERE.parents[1], folder, "reader") as bench:
        fresh = [{**c, "verdict": v} for c, v in zip(fresh, bench.verdicts(fresh), strict=True)]
    rows = jsonl(folder / "cases.jsonl") + jsonl(data / "practice" / "reader" / "cases.jsonl") + fresh
    assert len({r["id"] for r in rows}) == len(rows)
    write(folder / "cases.jsonl", rows)
    print(len(rows), "recorded,", sum(r["verdict"] != "right" for r in rows), "not right")


def variant(case: dict[str, Any], names: dict[str, dict[str, list[str]]], rng: random.Random) -> dict[str, Any] | None:
    """The same request about something else: one or two of its things and places are swapped, in the words and in the goal."""
    text, wanted = case["text"], [atom.split() for atom in case["wanted"]]
    kinds = list(dict.fromkeys(x for atom in wanted for x in atom[1:]))
    rng.shuffle(kinds)
    changed = 0
    for kind in kinds:
        group = "thing" if kind in names["thing"] and kind in case["objects"] else "place"
        others = [k for k in names[group] if k not in kinds and (group == "place" or k in case["objects"]) and (k in CONTAINERS) == (kind in CONTAINERS)]
        said = next((n for n in sorted(names[group].get(kind, ()), key=len, reverse=True) if re.search(rf"\b{re.escape(n)}s?\b", text, re.IGNORECASE)), None)
        rng.shuffle(others)
        for other in others:
            every = [n for g in names.values() for k, some in g.items() if k != other for n in some]
            name = next((n for n in names[group][other] if n not in every and not re.search(r"(?:s|x|f|fe|y|sh|ch)$", n)), None)
            if said and name and not re.search(rf"\b{re.escape(name)}", text, re.IGNORECASE):
                text = re.sub(rf"\b(?:(an?) )?{re.escape(said)}(s?)\b",
                              lambda m, n=name: (("an " if n[0] in "aeiou" else "a ") if m[1] else "") + n + m[2], text, flags=re.IGNORECASE)
                wanted = [[other if x == kind else x for x in atom] for atom in wanted]
                changed += 1
                break
        if changed == 2:
            break
    return {"text": text, "objects": case["objects"], "wanted": sorted(" ".join(a) for a in wanted)} if changed else None


def variants(new: Path, proposals: Path) -> None:
    folder, rng = new / "recorded" / "reader", random.Random(SEED)
    names, cases = json.loads((folder / "names.json").read_text()), jsonl(folder / "cases.jsonl")
    repaired = {i for p in json.loads((proposals / "reader" / "proposals.json").read_text())["proposals"] for i in p["repaired"]}
    right = [c for c in cases if c["verdict"] == "right"]
    seen, out = {c["text"].strip().lower() for c in cases}, []
    for case, n in [(c, EACH) for c in cases if c["id"] in repaired] + [(c, 1) for c in rng.sample(right, min(RIGHT, len(right)))]:
        for i in range(n):
            made = variant(case, names, rng)
            if made and made["text"].strip().lower() not in seen:
                seen.add(made["text"].strip().lower())
                out.append({"id": f"variant-{case['id']}-{i}", **made})
    write(new / "fresh" / "reader-1.jsonl", out)
    print(len(out), "variants")


if __name__ == "__main__":
    {"recorded": recorded, "variants": variants}[sys.argv[1]](Path(sys.argv[2]), Path(sys.argv[3]))

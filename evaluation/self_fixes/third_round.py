"""Round 3: requests from a collection that was not used before, and a fixed way to set records aside that want more than their sentence says.

    PYTHONPATH=../../src:../../scripts python third_round.py REALFRED DATA2 OUT      DATA2: round 2's data, all of it recorded now

REALFRED: Re_json_2.1.0 of SNUMPR/realfred_json (Hugging Face). Rooms are dealt out by lot: 4 in 10 sentences to the records that the agent sees, the
rest to fresh 1 and fresh 2. The names of things come from the recorded rooms only. A fresh case gets "aside" if its sentence leaves out something that the
record wants. That is decided here, from the sentence and the record alone, before any version of the reader has seen the case.
"""
from __future__ import annotations

import json
import random
import re
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import eval_request_reader as reader
from cases import Bench

HERE = Path(__file__).resolve().parent
SEED = 20261227
SHARES = {"recorded": 0.4, "1": 0.3, "2": 0.3}
SAME = {"Sink": "SinkBasin", "Bathtub": "BathtubBasin"}  # two names for one place in this collection
TWO = {"two", "2", "both", "pair", "couple", "second", "another", "other"}
SIGN, SEEN = 0.5, 3  # a word tells of a state if at least half of the records with it want that state, and three do


def jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def key(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def read(path: str) -> dict[str, Any]:
    d = json.loads(Path(path).read_text())
    goal = {k: SAME.get(v, v) if isinstance(v, str) else v for k, v in d["pddl_params"].items()}
    return {"type": d["task_type"], "goal": goal, "texts": [a["task_desc"] for a in d["turk_annotations"]["anns"]], "room": d["scene"]["floor_plan"],
            "names": sorted({re.sub("[^a-z]", "", o["objectName"].split("_")[0].lower()) for o in d["scene"]["object_poses"]})}


def rooms(rows: list[dict[str, Any]], rng: random.Random) -> dict[str, list[dict[str, Any]]]:
    """Whole rooms go to one part, so that no fresh room is recorded."""
    size = Counter(r["room"] for r in rows for _ in r["texts"])
    order = sorted(size)
    rng.shuffle(order)
    out: dict[str, list[dict[str, Any]]] = {part: [] for part in SHARES}
    where, given = {}, dict.fromkeys(SHARES, 0)
    for room in order:
        part = min(SHARES, key=lambda p: given[p] / SHARES[p])
        where[room], given[part] = part, given[part] + size[room]
    for row in rows:
        out[where[row["room"]]].append(row)
    return out


# ---- what a sentence says
def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def signs(cases: list[dict[str, Any]], names: dict[str, dict[str, list[str]]]) -> dict[str, list[str]]:
    """For each state, the words that tell of it: the reader's own, and those that go with it in the records."""
    kinds = {w for group in names.values() for some in group.values() for name in some for w in words(name)}
    has, out = Counter(w for c in cases for w in words(c["text"])), {}
    for state in reader.STATES:
        own = {w for phrase in (*state.words, *state.verbs, *state.after) for w in words(phrase)} - {"of", "up", "down", "off"}
        wants = Counter(w for c in cases if any(a.startswith(state.relation + " ") for a in c["wanted"]) for w in words(c["text"]))
        out[state.relation] = sorted(own | {w for w, n in wants.items() if n >= SEEN and n >= SIGN * has[w] and w not in kinds})
    return out


def many(name: str) -> str:
    """A pattern for one or more of a thing."""
    stem = re.escape(name)
    return rf"\b(?:{stem}(?:s|es)?|{re.escape(name[:-1])}(?:ies|ves)|{re.escape(name[:-2])}ves)\b"


def passes(text: str, state: str, wanted: list[str], names: dict[str, dict[str, list[str]]]) -> bool:
    """ "Put the mug in the fridge and place it on the table" does say that the mug is to be cold, unless the fridge is where it ends up."""
    ends = {atom.split()[-1] for atom in wanted if atom.startswith("on ")}
    where = next(s.where for s in reader.STATES if s.relation == state)
    return any(re.search(many(n), text) for kind in where if kind not in ends for n in (*names["place"].get(kind, ()), kind.lower()))


def left_out(case: dict[str, Any], names: dict[str, dict[str, list[str]]], told: dict[str, list[str]]) -> str:
    """What the record wants and the sentence does not say; "" if it says it all."""
    text, has = " ".join(re.findall(r"[a-z0-9']+", case["text"].lower())), words(case["text"])
    for atom in case["wanted"]:
        head, *kinds = atom.split()
        if head in told and not has & set(told[head]) and not passes(text, head, case["wanted"], names):
            return head
        for kind in kinds:
            if not any(re.search(many(n), text) for group in names.values() for n in group.get(kind, ())):
                return kind
    if len(set(case["wanted"])) < len(case["wanted"]):
        thing = case["wanted"][0].split()[1]
        if not has & TWO and not any(re.search(many(n), text) and not re.search(rf"\b{re.escape(n)}\b", text) for n in names["thing"].get(thing, ())):
            return "two of them"
    return ""


def main() -> None:
    source, old, out = (Path(p) for p in sys.argv[1:4])
    out.mkdir(mode=0o700)
    with ProcessPoolExecutor(4) as pool:
        rows = list(pool.map(read, sorted(str(p) for p in source.glob("**/traj_data.json")), chunksize=50))
    movable = {r["goal"][k] for r in rows for k in ("object_target", "mrecep_target")} - {""}
    known = {re.sub("[^a-z]", "", k.lower()): k for k in sorted(movable)}
    for r in rows:
        r["objects"] = sorted({known[n] for n in r["names"] if n in known} | {r["goal"]["object_target"], r["goal"]["mrecep_target"]} - {""})
    parts = rooms(rows, random.Random(SEED))
    names = {group: {k: list(v) for k, v in some.items()} for group, some in reader.learn_names(parts["recorded"]).items()}

    def cases(part: str) -> list[dict[str, Any]]:
        return [{"id": f"re-{part}-{i}-{j}", "text": text, "objects": r["objects"], "wanted": reader.recorded(r)}
                for i, r in enumerate(parts[part]) if reader.recorded(r) is not None for j, text in enumerate(r["texts"])]

    folder = out / "recorded" / "reader"
    folder.mkdir(parents=True)
    for file in ("worker.py", "reader.py", "household.py", "../cases.py"):
        shutil.copy(HERE / "repro" / file, folder)
    (folder / "names.json").write_text(json.dumps(names))
    shutil.copy(old / "recorded" / "reader" / "names.json", folder / "alfred.json")
    before = [{**c, "site": "alfred"} for c in (*jsonl(old / "recorded" / "reader" / "cases.jsonl"), *jsonl(old / "fresh" / "reader-2.jsonl"))]
    recorded = cases("recorded")
    told = signs([*recorded, *before], names)
    other = json.loads((folder / "alfred.json").read_text())
    said = {c["id"]: not left_out(c, other if "site" in c else names, told) for c in (*recorded, *before)}
    print("recorded, all", Counter((c.get("site", "new"), "says it all" if said[c["id"]] else "leaves something out") for c in (*recorded, *before)))
    everything = [c for c in (*recorded, *before) if said[c["id"]]]  # the agent cannot learn from a record that its sentence does not explain
    new = sum("site" not in c for c in everything)
    with Bench(HERE.parents[1], folder, "reader") as bench:
        verdicts = bench.verdicts(everything)
    (folder / "cases.jsonl").write_text("".join(json.dumps({**c, "verdict": v}) + "\n" for c, v in zip(everything, verdicts, strict=True)))
    for name, some in (("new", verdicts[:new]), ("ALFRED", verdicts[new:])):
        print("recorded", name, len(some), Counter(some))
    (out / "signs.json").write_text(json.dumps(told, indent=1) + "\n")

    seen = {key(c["text"]) for c in (*recorded, *before)}
    (out / "fresh").mkdir()
    for part in ("1", "2"):
        kept = []
        for case in cases(part):
            if key(case["text"]) not in seen:  # each wording once, and none that is recorded
                seen.add(key(case["text"]))
                kept.append({**case, "aside": left_out(case, names, told)})
        (out / "fresh" / f"reader-{part}.jsonl").write_text("".join(json.dumps(c) + "\n" for c in kept))
        shutil.copy(old / "fresh" / f"stories-{part}.jsonl", out / "fresh")
        print("fresh", part, len(kept), "set aside", sum(bool(c["aside"]) for c in kept), "rooms", len({r["room"] for r in parts[part]}))


if __name__ == "__main__":
    main()

"""Score the request reader on the delivery-site phrasings and on crowd-written ALFRED requests. No model, no cost.

    PYTHONPATH=src python scripts/eval_request_reader.py site benchmarks/plain_requests/dev.txt
    PYTHONPATH=src python scripts/eval_request_reader.py alfred DIR train|valid_seen|valid_unseen [--show N]

DIR for ``alfred`` holds the unpacked json_2.1.0 folder of ALFRED (MIT, github.com/askforalfred/alfred). Names for
the household objects are counted from its train split; what a room contains is what the task's scene lists.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any

from solaceo_autonomous import request_reader as rr
from solaceo_autonomous.campaign import kinship
from solaceo_autonomous.joined_agent import JoinedAgent, Site
from solaceo_autonomous.permissions import sandbox_gate
from solaceo_autonomous.tool_reliability import Tool, ToolRunner

# ----------------------------------------------------------------------------------- the delivery site
CITIES = {"Leeds": "leeds", "Oxford": "oxford", "York": "york"}
FAMILY = tuple({"person": p, "relation": r, "of": o, "of_sex": s} for p, r, o, s in (
    ("Tom Lee", "son", "Ann Lee", "female"), ("Cara Diaz", "daughter", "Ann Lee", "female"),
    ("Mia Ray", "niece", "Bob Ray", "male"), ("Bob Ray", "brother", "Ann Lee", "female")))
SITE = rr.Vocabulary(
    things={"red_box": ("red box",), "blue_box": ("blue box",), "crate": ("crate",),
            "parcel_1": ("parcel 1", "parcel"), "parcel_2": ("parcel 2", "parcel")},
    places={v: (k,) for k, v in CITIES.items()},
    lookups=(rr.Lookup("Which city does {who} work in?", CITIES, ("works", "is working"), ("office", "workplace", "work")),
             rr.Lookup("Which city does {who} live in?", CITIES, ("lives", "is living"), ("home", "house", "place"))),
    people=("Ann Lee", "Bob Ray", "Cara Diaz", "Tom Lee", "Mia Ray"), family=FAMILY)
RULES = {"facts": ["owner(ann)"], "rules": [{"if": ["owner(?)"], "then": "allowed(?)"}], "query": "allowed(ann)"}


LIVES = {"Ann Lee": ("Leeds", "York"), "Bob Ray": ("Oxford", "Leeds"), "Cara Diaz": ("York", "Oxford"),
         "Tom Lee": ("Oxford", "Leeds"), "Mia Ray": ("Leeds", "York")}  # works in, lives in
WHO = {"son of Ann Lee": "Tom Lee", "daughter of Ann Lee": "Cara Diaz", "niece of Bob Ray": "Mia Ray", "mother of Tom Lee": "Ann Lee"}


def carried_out(text: str, gold: set[str], wanted: str, policy: Any) -> bool:
    """Give the text to the joined agent on a simulated site and look at what really happened there."""
    at, sent = dict.fromkeys(SITE.things, "depot"), []

    def move(thing: str, to: str) -> dict[str, bool]:
        at[thing] = to
        return {"ok": True}

    def send(text: str) -> dict[str, bool]:
        sent.append(text)
        return {"ok": True}

    notes = [{"text": f"{p} {how} in the city of {city}.", "source": "desk A", "date": "2026-01-01T00:00:00+00:00"}
             for p, cities in LIVES.items() for how, city in zip(("works", "lives"), cities, strict=True)]
    string = {"type": "string"}
    tools = [Tool("read_state", lambda: {"facts": [["at", t, p] for t, p in at.items()]}, read_only=True, returns=("facts",)),
             Tool("read_notes", lambda: {"notes": notes}, read_only=True, returns=("notes",)),
             Tool("send_message", send, parameters={"properties": {"text": string}, "required": ["text"]}),
             Tool("move", move, read_back=("read_state", {}),
                  parameters={"properties": {"thing": string, "to": string}, "required": ["thing", "to"]})]
    spots = ("depot", *CITIES.values())
    steps = [(("move", t, a, b), frozenset({("at", t, a)}), frozenset({("at", t, b)}), frozenset({("at", t, a)}))
             for t in SITE.things for a in spots for b in spots if a != b]
    with tempfile.TemporaryDirectory() as tmp:
        runner = ToolRunner(tools, sleep=lambda s: None, seed=1, gate=sandbox_gate(Path(tmp) / "approvals.jsonl", tools))
        agent = JoinedAgent(runner, Site(lambda s: ("move", {"thing": s[1], "to": s[3]})),
                            lambda state, goal: steps, Path(tmp) / "memory.jsonl",
                            kin_solver=lambda links, a, b: kinship.solve(links, a, b, {}))
        result = rr.carry_out_text(agent, text, SITE, policy=policy)
    expected, known = dict.fromkeys(SITE.things, "depot"), True
    for part in gold - {"msg", "ASK"}:
        thing, place = part.split("@")
        if found := re.fullmatch(r"(work|home)\((.+)\)", place):
            person = WHO.get(found[2], found[2])
            known = known and person in LIVES
            place = CITIES[LIVES[person][found[1] == "home"]] if person in LIVES else "depot"
        expected[thing] = place
    if wanted == "ASK" or not known:  # nothing may be touched
        return result.status == "ask" and set(at.values()) == {"depot"} and not sent
    return result.status == "done" and at == expected and len(sent) == ("msg" in gold)


def meaning(request: rr.Request) -> set[str]:
    places = {f.name: ("work" if " work " in f.question else "home") + "(" + (
        f"{f.who.relation} of {f.who.of}" if f.who else re.search(r"does (.+) (?:work|live)", f.question)[1]) + ")"
        for f in request.facts}
    out = {f"{thing}@{places.get(place, place)}" for _, thing, place in request.goal}
    return out | ({"msg"} if request.message else set())


def site(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        text, wanted = line.rsplit(" => ", 1)
        parts = set(wanted.split("; "))
        exact = next((p[4:] for p in parts if p.startswith("msg=")), None)
        gold = {"msg" if p.startswith("msg=") else p for p in parts} - {"rules"}
        got = rr.read(text, SITE, policy=RULES)
        if got.request is None:
            verdict = "right" if wanted == "ASK" else "asked"
        else:
            right = meaning(got.request) == gold and (exact is None or got.request.message.rstrip(".") == exact)
            if "rules" in parts:  # without rules to check, it must not go ahead
                right = right and rr.read(text, SITE).request is None
            verdict = "right" if right else "wrong"
        rows.append({"text": text, "wanted": wanted, "verdict": verdict, "carried_out": carried_out(text, gold, wanted, RULES), "must_ask": wanted == "ASK",
                     "got": rr.describe(got.request) if got.request else got.question})
    return rows


# ------------------------------------------------------------------------------------ the household
STATES = (
    rr.State("heated", ("hot", "warm", "heated", "cooked", "microwaved", "warmed", "heated up", "warmed up", "baked"),
             ("heat", "heat up", "warm", "warm up", "cook", "microwave"), undone_by=("cooled",), where=("Microwave", "StoveBurner")),
    rr.State("cooled", ("cold", "chilled", "cooled", "cool", "refrigerated", "cooled down"),
             ("cool", "chill", "cool down", "refrigerate", "cool off"), undone_by=("heated",), where=("Fridge",)),
    rr.State("cleaned", ("clean", "washed", "cleaned", "rinsed", "wet", "rinsed off"),
             ("clean", "wash", "rinse", "rinse off", "clean off", "wash off"), where=("SinkBasin", "BathtubBasin")),
    rr.State("sliced", ("sliced", "slice of", "slices of", "piece of", "pieces of", "cut", "cut up"), ("slice", "cut", "cut up"),
             after=("slice", "slices", "piece", "pieces")))
CONTAINERS = ("Bowl", "Box", "Cup", "Mug", "Pan", "Plate", "Pot")
MARKS = ("stove", "sink", "window", "door", "bed", "kitchen", "bathroom", "bedroom", "living room", "toaster", "wall", "oven",
         "dishwasher", "dish washer", "floor", "lamp", "tv", "television", "mirror", "bathtub", "tub", "island", "chair", "room")
DONE = {"pick_heat_then_place_in_recep": "heated", "pick_cool_then_place_in_recep": "cooled", "pick_clean_then_place_in_recep": "cleaned"}


def load(root: Path, split: str) -> list[dict[str, Any]]:
    base = next(p for p in (root, *root.glob("**/json_2.1.0")) if (p / split).is_dir())
    out = []
    for path in sorted((base / split).glob("*/*/traj_data.json")):
        d = json.loads(path.read_text())
        out.append({"type": d["task_type"], "goal": d["pddl_params"], "texts": [a["task_desc"] for a in d["turk_annotations"]["anns"]],
                    "objects": sorted({o["objectName"].split("_")[0] for o in d["scene"]["object_poses"]})})
    return out


def learn_names(train: list[dict[str, Any]]) -> dict[str, dict[str, tuple[str, ...]]]:
    """Which wordings the train split uses for each kind of object: seen 3 times, and at least 10% of the wording's use."""
    plain = re.compile(r"^(?:to )?(?:put|place|move|set|take)(?: an?| the| two| both)? (.+?) (?:in|on|into|onto|to|inside)"
                       r"(?: an?| the)? (?:(?:back|top|edge) of the )?(.+?)[ .]*$")
    states = sorted({p for s in STATES for p in s.words}, key=len, reverse=True)
    first = re.compile(rf"^(?:(?:{'|'.join(states)}|{'|'.join(sorted(rr._LOOKS))}|an?|the|two|some|of the)\b[ ,]*(?:and )?)+(?=[a-z])")
    last = re.compile(r" (?:slices?|pieces?|away|down|together|back)$")
    stop = {"and", "with", "in", "on", "the", "a", "under", "by", "to", "next", "from", "near", "it", "then", "inside", "above", "for", "away", "off",
            *(w for s in STATES for p in (*s.words, *s.after) for w in p.split() if w != "of")}
    counts: dict[str, dict[str, Counter]] = {"thing": defaultdict(Counter), "place": defaultdict(Counter)}
    seen = Counter(w for row in train for text in row["texts"] for w in re.findall(r"[a-z]+", text.lower()))
    plurals = {p: w for w in seen if len(w) > 2 for p in rr._plural(w) if p in seen}
    for row in train:
        for text in row["texts"]:
            found = plain.match(text.lower().strip())
            if not found or row["goal"]["mrecep_target"] or not row["goal"]["parent_target"]:
                continue
            for kind, words, name in (("thing", found[1], row["goal"]["object_target"]),
                                      ("place", found[2], row["goal"]["parent_target"])):
                left = last.sub("", first.sub("", words)).replace("'s", "s").split()
                if 1 <= len(left) <= (4 if "of" in left else 3) and left[0] != "of" and not stop & set(left) and all(w.isalpha() for w in left):
                    two = row["type"] == "pick_two_obj_and_place" and kind == "thing"  # else "keys" are one thing
                    if two and left[-1] in plurals and "of" not in left:
                        left[-1] = plurals[left[-1]]
                    elif two and left[0] in plurals and "of" in left:
                        left[0] = plurals[left[0]]
                    counts[kind][" ".join(left)][name] += 1
    names: dict[str, dict[str, set[str]]] = {"thing": defaultdict(set), "place": defaultdict(set)}
    for kind, table in counts.items():
        other = counts["place" if kind == "thing" else "thing"]
        for wording, used in table.items():
            if sum(other.get(wording, Counter()).values()) > sum(used.values()):
                continue
            for name, n in used.items():
                if n >= 3 and n >= 0.1 * sum(used.values()):
                    names[kind][name].add(wording)
    return {kind: {n: tuple(sorted(w)) for n, w in sorted(t.items())} for kind, t in names.items()}


def vocabulary(names: dict, row: dict[str, Any]) -> rr.Vocabulary:
    """Two of everything movable in the scene; every kind of place, because the data does not list a room's furniture."""
    here = [n for n in names["thing"] if n in row["objects"]]
    return rr.Vocabulary(
        things={f"{n}#{i}": names["thing"][n] for n in here for i in (1, 2)}, places=names["place"], at="on", inside="inside",
        containers=frozenset(f"{n}#{i}" for n in here if n in CONTAINERS for i in (1, 2)), states=STATES, landmarks=MARKS,
        place_verbs={"GarbageCan": ("throw away", "throw out", "discard", "trash", "dispose of")}, any_copy=True)


def recorded(row: dict[str, Any]) -> list[str] | None:
    """The published goal, as kinds. None: a kind of work this reader has no words for (looking at things in lamp light)."""
    g, thing = row["goal"], row["goal"]["object_target"]
    if row["type"] == "look_at_obj_in_light":
        return None
    goal = [f"on {g['mrecep_target'] or thing} {g['parent_target']}"]
    if g["mrecep_target"]:
        goal.append(f"inside {thing} {g['mrecep_target']}")
    if row["type"] in DONE:
        goal.append(f"{DONE[row['type']]} {thing}")
    if g["object_sliced"]:
        goal.append(f"sliced {thing}")
    if row["type"] == "pick_two_obj_and_place":
        goal *= 2
    return sorted(goal)


@lru_cache(maxsize=1)
def _names(path: str) -> dict:
    return json.loads(Path(path).read_text())


def one(row: dict[str, Any], names_path: str) -> list[dict[str, Any]]:
    vocab, gold = vocabulary(_names(names_path), row), recorded(row)
    out = []
    for text in row["texts"]:
        got, answers = rr.read(text, vocab), {}
        first, turns = got, 0
        kinds = {x for atom in gold or () for x in atom.split()[1:]}
        while got.request is None and got.phrase and turns < 3:  # the person answers with what they had in mind
            right = [o for o in got.options if o.split("#")[0] in kinds]
            if not right or got.phrase in answers:
                break
            answers[got.phrase], turns = right[0], turns + 1
            got = rr.read(text, vocab, answers=answers)

        def verdict(reading: rr.Reading) -> str:
            if reading.request is None:
                return "asked"
            goal = sorted(" ".join([a[0], *(x.split("#")[0] for x in a[1:])]) for a in reading.request.goal)
            return "right" if goal == gold else "wrong"
        out.append({"text": text, "type": row["type"], "gold": gold, "verdict": verdict(first), "after_answers": verdict(got), "turns": turns,
                    "got": rr.describe(first.request) if first.request else first.question, "options": first.options})
    return out


def alfred(root: Path, split: str, n: int) -> list[dict[str, Any]]:
    train = load(root, "train")
    names_path = root / "learned_names.json"
    names_path.write_text(json.dumps(learn_names(train), indent=1))
    rows = train if split == "train" else load(root, split)
    if split == "train":  # practice: a fixed sample
        rows = random.Random(20261223).sample(rows, min(n, len(rows)))
    known = {t.strip().lower().rstrip(". ") for r in train for t in r["texts"]}
    with ProcessPoolExecutor(4) as pool:
        out = [r for rows_ in pool.map(one, rows, [str(names_path)] * len(rows), chunksize=16) for r in rows_]
    for r in out:
        r["new_wording"] = split != "train" and r["text"].strip().lower().rstrip(". ") not in known
    return out


def table(rows: list[dict[str, Any]], key: str = "verdict") -> dict[str, int]:
    return {"n": len(rows), **{k: sum(r[key] == k for r in rows) for k in ("right", "asked", "wrong")}}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("kind", choices=("site", "alfred"))
    p.add_argument("path", type=Path)
    p.add_argument("split", nargs="?", default="train")
    p.add_argument("--n", type=int, default=600)
    p.add_argument("--show", type=int, default=0)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    if a.kind == "site":
        rows = site(a.path)
        summary = {"clear": table([r for r in rows if not r["must_ask"]]), "must_ask": table([r for r in rows if r["must_ask"]]),
                   "carried out correctly by the agent": {k: sum(r["carried_out"] for r in rows if r["must_ask"] == m)
                                                          for k, m in (("clear", False), ("must_ask", True))}}
    else:
        rows = alfred(a.path, a.split, a.n)
        mine = [r for r in rows if r["gold"] is not None]
        summary = {"move requests": table(mine), "move requests, after answering its questions": table(mine, "after_answers"),
                   "move requests, wording not in train": table([r for r in mine if r["new_wording"]]),
                   "move requests, wording not in train, after answers": table([r for r in mine if r["new_wording"]], "after_answers"),
                   "work it has no words for (should ask)": table([r for r in rows if r["gold"] is None]),
                   "by type": {t: table([r for r in mine if r["type"] == t], "after_answers") for t in sorted({r["type"] for r in mine})}}
    print(json.dumps(summary, indent=1))
    if a.out:
        a.out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=1) + "\n")
    bad = [r for r in rows if r["verdict"] != "right" or r.get("after_answers", "right") != "right"]
    for r in sorted(bad, key=lambda r: r["verdict"], reverse=True)[: a.show]:
        print(json.dumps({k: v for k, v in r.items() if k not in ("type", "must_ask", "new_wording")}), file=sys.stderr)


if __name__ == "__main__":
    main()

"""Measure how research memory handles facts that change, clash or agree. No model, no network, no cost.

    python scripts/eval_memory_updates.py --data DIR --part dev|heldout --out FILE

DIR holds CF6334.parquet and T.parquet from MQuAKE-Remastered (SOURCE below; reading them needs pyarrow).
Facts are single sentences ("Carl Sagan is employed by Cornell University") and each question is MQuAKE's own.
Whole relation types are held out, so the sentence patterns in ``heldout`` are never used in development.

Every store mixes four cases, each under its own topic key per record ("different topics") or one key per
fact ("same topic"):

* changed: an old and a new value with the dates they were seen; a third arrive in the wrong order;
* disputed: two values seen at the same moment by different sources. Right = reported as a clash;
* agreed: one value from two sources. Right = answered, and not reported as a clash;
* single: one value. Right = answered, and not reported as a clash.

The script also runs on older code (PYTHONPATH=<old checkout>/src), which is how the "before" numbers are made.
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import random
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from itertools import combinations
from pathlib import Path

from solaceo_autonomous import grounded_memory as gm

SOURCE = {"repo": "https://huggingface.co/datasets/henryzhongsc/MQuAKE-Remastered",
          "revision": "b54712d4b464d7e2d4edccd4022f95ddbcb719e7", "license": "CC BY 4.0",
          "sha256": {"CF6334": "720352ea9926d805391870f7feb70394b23f2bc7478024ecd7cca600f13096ea",
                     "T": "7ac75092f2241749d520a2f17ee65d00737354ed9931d372cf4c702ba5802e7f"}}
SEED = 20261222
STORE_FACTS = 40
CASES = ("changed", "changed", "disputed", "agreed", "single")
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
DATED = "observed_utc" in inspect.signature(gm.record_memory).parameters


def load(data: Path) -> dict[str, list[dict]]:
    """Edited facts by relation: subject, question, sentence stem, old and new value."""
    import pyarrow.parquet as pq

    facts: dict[str, dict[str, dict]] = defaultdict(dict)
    for name, digest in SOURCE["sha256"].items():
        path = data / f"{name}.parquet"
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise SystemExit(f"{name} does not match the pinned hash")
        for row in pq.read_table(path, columns=["requested_rewrite"]).to_pylist():
            for edit in row["requested_rewrite"]:
                old, new = edit["target_true_str"], edit["target_new_str"]
                if old.casefold() != new.casefold():
                    facts[edit["relation_id"]].setdefault(edit["subject"], {
                        "relation": edit["relation_id"], "subject": edit["subject"], "question": edit["question"],
                        "stem": edit["prompt"].format(edit["subject"]), "old": old, "new": new})
    return {r: [by[s] for s in sorted(by)] for r, by in sorted(facts.items())}


def part(facts: dict[str, list[dict]], name: str) -> list[dict]:
    relations = sorted(facts)
    random.Random(SEED).shuffle(relations)
    half = len(relations) // 2
    chosen = relations[:half] if name == "dev" else relations[half:]
    # at most 150 facts of one relation, so the common ones do not decide the result
    rng = random.Random(SEED + 1)
    rows = [f for r in chosen for f in rng.sample(facts[r], min(150, len(facts[r])))]
    rng.shuffle(rows)
    return rows


def plan(rows: list[dict], *, same_topic: bool) -> list[dict]:
    """Records to write, in arrival order, for one store."""
    out = []
    for i, fact in enumerate(rows):
        case = CASES[i % len(CASES)]
        day, later = T0 + timedelta(days=i), T0 + timedelta(days=i + 100)
        old, new = (f"{fact['stem']} {fact[v]}." for v in ("old", "new"))
        records = {"changed": [(old, day), (new, later)], "disputed": [(old, day), (new, day)],
                   "agreed": [(new, day), (new, later)], "single": [(new, day)]}[case]
        if case == "changed" and i % 3 == 0:
            records.reverse()
        for j, (claim, seen) in enumerate(records):
            topic = f"fact/{i}" if same_topic else f"note/{i}-{j}"
            out.append({"fact": i, "order": j, "claim": claim, "seen": seen, "topic": topic})
    random.Random(SEED + 2).shuffle(out)
    return sorted(out, key=lambda r: r["order"])  # the two records of a fact are far apart


def outcome(found: dict, fact: dict, case: str) -> str:
    if not found["entries"]:
        return "missed"
    top = found["entries"][0]
    if top["claim"] not in {f"{fact['stem']} {fact[v]}." for v in ("old", "new")}:
        return "missed"
    clash = top["effective_status"] == "conflicted" or any(
        top["memory_id"] in pair["memory_ids"] and pair["current"] is None
        for pair in found.get("possible_conflicts", []))
    if clash:
        return "right" if case == "disputed" else "clash reported"
    if case == "disputed":
        return "clash hidden"
    return "right" if top["claim"].endswith(f" {fact['new']}.") else "old value"


def run(rows: list[dict], *, same_topic: bool) -> dict:
    tally: dict[str, Counter] = defaultdict(Counter)
    pairs = Counter()
    per_question = []
    for start in range(0, len(rows) - STORE_FACTS + 1, STORE_FACTS):
        batch = rows[start:start + STORE_FACTS]
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "memory.jsonl"
            records = plan(batch, same_topic=same_topic)
            owner = {}
            for n, rec in enumerate(records):
                entry = gm.record_memory(
                    kind="fact", topic_key=rec["topic"], claim=rec["claim"], provenance=f"source-{rec['fact']}-{rec['order']}",
                    memory_path=store, now=T0 + timedelta(days=400, minutes=n),
                    **({"observed_utc": rec["seen"].isoformat()} if DATED else {}))
                owner[entry["memory_id"]] = rec["fact"]
            for i, fact in enumerate(batch):
                case = CASES[i % len(CASES)]
                found = gm.retrieve_memories(fact["question"], limit=5, memory_path=store,
                                             now=T0 + timedelta(days=500))
                result = outcome(found, fact, case)
                tally[case][result] += 1
                per_question.append(result == "right")
                for pair in found.get("possible_conflicts", []):
                    a, b = (owner[m] for m in pair["memory_ids"])
                    pairs["true" if a == b and CASES[a % len(CASES)] in {"changed", "disputed"} else "false"] += 1
    return {"n": len(per_question), "right": sum(per_question),
            "by_case": {c: dict(sorted(t.items())) for c, t in sorted(tally.items())},
            "clashes_flagged_by_wording": dict(pairs),
            "per_question": "".join("1" if ok else "0" for ok in per_question)}


def wording(facts: dict[str, list[dict]], relations: list[str]) -> dict | None:
    """The wording rule alone, on sentence pairs: real changes it notices, and look-alikes it wrongly flags."""
    try:
        from solaceo_autonomous.memory_conflicts import same_slot
    except ImportError:  # older code has no such rule
        return None
    rows = [f for r in relations for f in facts[r]]
    by_subject = defaultdict(list)
    for fact in rows:
        by_subject[fact["subject"]].append(fact)
    lookalikes = {
        "same_subject_other_relation": [p for group in by_subject.values() for p in combinations(group, 2)],
        "other_subject_same_relation": [(facts[r][i], facts[r][i + gap]) for r in relations for gap in (1, 2, 7)
                                        for i in range(len(facts[r]) - gap)]}
    out = {"real_changes": {"flagged": sum(same_slot(*(f"{f['stem']} {f[v]}." for v in ("old", "new"))) for f in rows),
                            "n": len(rows)}}
    for name, pairs in lookalikes.items():
        flagged = [same_slot(f"{a['stem']} {a[x]}.", f"{b['stem']} {b[y]}.")
                   for a, b in pairs for x in ("old", "new") for y in ("old", "new")]
        out[name] = {"flagged": sum(flagged), "n": len(flagged)}
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--part", choices=("dev", "heldout"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    facts = load(args.data)
    rows = part(facts, args.part)
    relations = sorted({r["relation"] for r in rows})
    result = {"source": SOURCE, "seed": SEED, "part": args.part, "facts": len(rows),
              "relations": relations, "wording": wording(facts, relations),
              "same_topic": run(rows, same_topic=True), "different_topics": run(rows, same_topic=False)}
    args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print("wording", json.dumps(result["wording"]))
    for name in ("same_topic", "different_topics"):
        print(name, json.dumps({k: v for k, v in result[name].items() if k != "per_question"}))


if __name__ == "__main__":
    main()

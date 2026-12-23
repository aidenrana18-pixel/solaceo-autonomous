"""Measure Solaceo's research-memory search on LongMemEval, with no model, no network and no cost.

    python scripts/eval_memory_search.py --data DIR --out docs/reports/memory-search-20261222

DIR holds longmemeval_s_cleaned.json at the revision pinned in campaign/longmemeval.py. Each question's
past sessions are written to a throwaway memory store and searched with the shipped
``grounded_memory.retrieve_memories``. ``before`` is the word-count ranking it replaced (kept here, fixed)
and ``bm25`` is LongMemEval's official baseline. Only the 179 development questions
(campaign/longmemeval_seen.py) are read; the other 240 eligible ones stay unseen for a campaign.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing
import random
import re
import tempfile
from collections import defaultdict
from math import comb
from pathlib import Path

from solaceo_autonomous import grounded_memory
from solaceo_autonomous.campaign import longmemeval as lme
from solaceo_autonomous.campaign.longmemeval_seen import SEEN

SPLIT_SEED = 20261222
TUNE = 90
METRICS = ("recall_all@5", "ndcg_any@5", "recall_all@10")


def before(question: str, texts: dict[str, str]) -> list[str]:
    """retrieve_memories' order until 2026-12-22: query words found as substrings, ties by id."""
    terms = {w for w in re.findall(r"[a-z0-9_]+", question.lower()) if len(w) >= 2}
    count = {sid: sum(t in f"session/{sid} {text} episode".lower() for t in terms) for sid, text in texts.items()}
    return sorted((s for s in texts if count[s]), key=lambda s: (-count[s], s))


def after(question: str, texts: dict[str, str]) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / "memory.jsonl"
        store.write_text("".join(json.dumps({
            "memory_id": sid, "topic_key": f"session/{sid}", "claim": text, "kind": "episode",
            "scope": "research_public", "status": "active", "confidence": 1.0}) + "\n"
            for sid, text in texts.items()), encoding="utf-8")
        found = grounded_memory.retrieve_memories(question, limit=len(texts), memory_path=store)
    return [e["memory_id"] for e in found["entries"]]


def bm25(question: str, texts: dict[str, str]) -> list[str]:
    ids = list(texts)
    scores = lme.BM25Okapi([t.split(" ") for t in texts.values()]).get_scores(question.split(" "))
    return [ids[i] for i in lme.rank(scores)]


ARMS = {"before": before, "after": after, "bm25": bm25}


def score(entry: dict) -> dict:
    texts = {lme._hid(sid): " ".join(t["content"] for t in session if t["role"] == "user")
             for sid, session in zip(entry["haystack_session_ids"], entry["haystack_sessions"], strict=True)}
    gold = [lme._hid(s) for s in lme.evidence(entry)]
    row = {"id": entry["question_id"], "kind": entry["question_type"]}
    for arm, search in ARMS.items():
        ranking = search(entry["question"], texts)
        got = {**lme.metrics(ranking, gold, len(texts), 5), **lme.metrics(ranking, gold, len(texts), 10)}
        row[arm] = {m: got[m] for m in METRICS}
    return row


def split(eligible: list[str]) -> dict[str, set[str]]:
    ids = sorted(eligible)
    random.Random(SPLIT_SEED).shuffle(ids)
    return {"tune": set(ids[:TUNE]), "confirm": set(ids[TUNE:len(SEEN)])}


def compare(rows: list[dict], a: str, b: str) -> dict:
    """Paired recall_all@5: questions only one arm got right, and the exact two-sided sign test."""
    gained = sum(r[a]["recall_all@5"] > r[b]["recall_all@5"] for r in rows)
    lost = sum(r[a]["recall_all@5"] < r[b]["recall_all@5"] for r in rows)
    n = gained + lost
    p = min(1.0, 2 * sum(comb(n, i) for i in range(min(gained, lost) + 1)) / 2**n) if n else 1.0
    return {"gained": gained, "lost": lost, "p": round(p, 6)}


def summarise(rows: list[dict]) -> dict:
    kinds: dict[str, dict] = defaultdict(lambda: {"n": 0, **dict.fromkeys(ARMS, 0)})
    for r in rows:
        kinds[r["kind"]]["n"] += 1
        for arm in ARMS:
            kinds[r["kind"]][arm] += int(r[arm]["recall_all@5"])
    return {"n": len(rows),
            "found_all_in_top_5": {a: int(sum(r[a]["recall_all@5"] for r in rows)) for a in ARMS},
            "mean": {a: {m: round(sum(r[a][m] for r in rows) / len(rows), 4) for m in METRICS} for a in ARMS},
            "after_vs_before": compare(rows, "after", "before"), "after_vs_bm25": compare(rows, "after", "bm25"),
            "by_kind": dict(sorted(kinds.items()))}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    eligible = [e for e in lme.load(args.data) if "_abs" not in e["question_id"] and lme.evidence(e)]
    parts = split([e["question_id"] for e in eligible])
    if parts["tune"] | parts["confirm"] != SEEN:
        raise SystemExit("the split no longer matches longmemeval_seen.py")
    with multiprocessing.Pool() as pool:
        rows = pool.map(score, [e for e in eligible if e["question_id"] in SEEN], chunksize=4)
    result = {"source": lme.SOURCE, "split_seed": SPLIT_SEED, "unseen_left": len(eligible) - len(SEEN),
              **{name: summarise([r for r in rows if r["id"] in ids]) for name, ids in parts.items()}}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("tune", "confirm")}, indent=1))


if __name__ == "__main__":
    main()

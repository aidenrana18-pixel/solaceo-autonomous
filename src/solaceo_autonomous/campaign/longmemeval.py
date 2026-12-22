"""Phase 4 memory track: LongMemEval session retrieval (the retrieval half of the benchmark).

Each question comes with its own haystack of about 48 past chat sessions. A retriever ranks the
sessions; the grader scores the ranking with LongMemEval's own retrieval metrics (recall_any@k,
recall_all@k and NDCG@k, ``src/retrieval/eval_utils.py``), at session level over the user turns,
as the official ``flat`` index does. Following the official evaluation, abstention questions and
questions whose evidence sits only in assistant turns are left out. LongMemEval's question
answering half needs a GPT-4o judge and stays unmeasured (the owner chose to hold it).

Per question, ``correct`` means every evidence session is in the top five (recall_all@5).

Arms (the same model, claude-haiku-5-5, wherever a model is used):

* ``direct``: the official ``flat-bm25`` baseline, reproduced exactly (whitespace tokens, BM25Okapi
  k1=1.5, b=0.75, epsilon=0.25), no model;
* the Solaceo arm: normalised tokens (case, punctuation, stop words, light stemming) and a query
  the model expands with search keywords and, if the question points to a time, a date window;
  ``time_window`` boosts sessions dated inside that window, ``fusion`` combines the normalised
  ranking with the plain BM25 ranking by reciprocal rank.

Session ids are replaced with hashes before anything reaches a retriever (the upstream ids name
the evidence sessions). The data is public (MIT) and never committed.
"""
from __future__ import annotations

import json
import math
import random
import re
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from .core import CampaignError, read_json, write_json
from .longmemeval_seen import SEEN

NAME = "longmemeval"
PHASE = 4
DIMENSION = "memory"
SOURCE = {"repo": "https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned",
          "revision": "98d7416c24c778c2fee6e6f3006e7a073259d48f", "file": "longmemeval_s_cleaned.json",
          "sha256": "d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442",
          "scorer": "https://github.com/xiaowu0162/LongMemEval src/retrieval/eval_utils.py @9e0b455"}
UPSTREAM = {"name": "LongMemEval_S (session retrieval)", **SOURCE, "license": "MIT",
            "authors": "Di Wu, Hongwei Wang, Wenhao Yu, Yuwei Zhang, Kai-Wei Chang and Dong Yu",
            "exposure": "public since 2024; exposure during model training unknown",
            "scope": "retrieval only; question answering needs a GPT-4o judge and is not measured"}
GROUP_SIZES = {"dev": 40, "A": 100, "B": 100}
KS = (1, 3, 5, 10, 30, 50)
TOP = 50
ATTEMPT_TOKENS = 600
TASK_OUTPUT_TOKENS = ATTEMPT_TOKENS
BASELINE_ARM = "direct"
INCUMBENT = {"expand": True, "time_window": False, "fusion": False}
CANDIDATES = [  # (option, value, failure categories it targets, relative cost rank)
    ("time_window", True, {"miss_temporal-reasoning", "miss_knowledge-update"}, 0),
    ("fusion", True, {"miss_multi-session", "miss_single-session-user", "miss_single-session-preference"}, 0),
]
EXPAND_SCHEMA = {"type": "object", "properties": {
    "keywords": {"type": "array", "items": {"type": "string"}},
    "date_from": {"type": "string"}, "date_to": {"type": "string"}},
    "required": ["keywords", "date_from", "date_to"]}


def _hid(session_id: str) -> str:
    return "s" + sha256(session_id.encode()).hexdigest()[:16]


def load(data_dir: Path) -> list[dict[str, Any]]:
    path = Path(data_dir) / SOURCE["file"]
    if sha256(path.read_bytes()).hexdigest() != SOURCE["sha256"]:
        raise CampaignError("LongMemEval data does not match the pinned hash")
    return json.loads(path.read_text(encoding="utf-8"))


def evidence(entry: dict[str, Any]) -> list[str]:
    """Answer sessions with a user turn that holds the answer (the official session-level labels)."""
    out = []
    for sid, session in zip(entry["haystack_session_ids"], entry["haystack_sessions"]):
        if sid in entry["answer_session_ids"] and any(t.get("has_answer") for t in session if t["role"] == "user"):
            out.append(sid)
    return out


def freeze(sources: dict[str, Any], inputs: Path, grader: Path, seed: int,
           sizes: dict[str, int] | None = None) -> dict[str, Any]:
    entries = load(Path(sources["longmemeval_dir"]))
    eligible = [e for e in entries if "_abs" not in e["question_id"] and evidence(e) and e["question_id"] not in SEEN]
    sizes = sizes or GROUP_SIZES
    need = sum(sizes.values())
    if len(eligible) < need:
        raise CampaignError(f"LongMemEval: {len(eligible)} eligible questions, {need} needed")
    sample = random.Random(seed).sample(eligible, need)
    groups: dict[str, dict[str, Any]] = {}
    labels: dict[str, Any] = {}
    sessions: dict[str, list[str]] = {}
    start = 0
    for group, n in sizes.items():
        groups[group] = {}
        for entry in sorted(sample[start:start + n], key=lambda e: e["question_id"]):
            tid = f"{group}:{entry['question_id']}"
            ids = []
            for sid, session in zip(entry["haystack_session_ids"], entry["haystack_sessions"]):
                hid = _hid(sid)
                sessions.setdefault(hid, [t["content"] for t in session if t["role"] == "user"])
                ids.append(hid)
            groups[group][tid] = {"question": entry["question"], "question_date": entry["question_date"],
                                  "sessions": ids, "dates": list(entry["haystack_dates"])}
            labels[tid] = {"kind": entry["question_type"], "evidence": sorted(_hid(s) for s in evidence(entry))}
        start += n
    write_json(inputs / "tasks.json", {"groups": groups})
    write_json(inputs / "sessions.json", sessions)
    write_json(grader / "labels.json", labels)
    return {"upstream": UPSTREAM, "splits": {g: sorted(r) for g, r in groups.items()}, "group_sizes": sizes,
            "eligible": len(eligible),
            "left_out": "abstention questions, questions with no user-turn evidence and questions already used in "
                        "development (longmemeval_seen.py)",
            "correct_means": "recall_all@5 at session level", "task_output_tokens": TASK_OUTPUT_TOKENS}


# ------------------------------------------------------------------------------------- BM25
class BM25Okapi:
    """rank_bm25's BM25Okapi (k1=1.5, b=0.75, epsilon=0.25), as the official baseline uses it."""

    def __init__(self, corpus: list[list[str]], k1: float = 1.5, b: float = 0.75, epsilon: float = 0.25):
        self.k1, self.b = k1, b
        self.doc_len = [len(d) for d in corpus]
        self.avgdl = sum(self.doc_len) / len(corpus)
        self.doc_freqs = [Counter(d) for d in corpus]
        nd: Counter = Counter()
        for freqs in self.doc_freqs:
            nd.update(freqs.keys())
        self.idf: dict[str, float] = {}
        idf_sum, negative = 0.0, []
        for word, freq in nd.items():
            idf = math.log(len(corpus) - freq + 0.5) - math.log(freq + 0.5)
            self.idf[word] = idf
            idf_sum += idf
            if idf < 0:
                negative.append(word)
        eps = epsilon * idf_sum / len(self.idf) if self.idf else 0.0
        for word in negative:
            self.idf[word] = eps

    def get_scores(self, query: list[str]) -> list[float]:
        scores = [0.0] * len(self.doc_len)
        for q in query:
            idf = self.idf.get(q, 0.0)
            for i, freqs in enumerate(self.doc_freqs):
                f = freqs.get(q, 0)
                scores[i] += idf * (f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.doc_len[i] / self.avgdl)))
        return scores


def rank(scores: list[float]) -> list[int]:
    """numpy's argsort(scores)[::-1] for distinct scores; ties broken by higher index first."""
    return sorted(range(len(scores)), key=lambda i: (-scores[i], -i))


STOP = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "could", "did", "do", "does", "for", "from",
    "had", "has", "have", "how", "i", "if", "in", "into", "is", "it", "its", "me", "my", "of", "on", "or",
    "our", "she", "so", "than", "that", "the", "their", "them", "then", "there", "these", "they", "this", "to",
    "was", "we", "were", "what", "when", "where", "which", "who", "why", "will", "with", "would", "you", "your",
    "about", "after", "before", "any", "all", "also", "just", "more", "most", "some", "such"})


def normalise(text: str) -> list[str]:
    out = []
    for token in re.findall(r"[a-z0-9]+", text.lower()):
        if token in STOP:
            continue
        for suffix in ("ing", "ed", "es", "s"):
            if len(token) > len(suffix) + 2 and token.endswith(suffix):
                token = token[: -len(suffix)]
                break
        out.append(token)
    return out


def _date(text: str) -> date | None:
    for fmt in ("%Y/%m/%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip()[:10], fmt).date()  # noqa: DTZ007 - calendar dates only
        except ValueError:
            continue
    return None


# ------------------------------------------------------------------------------- inference
_CACHE: dict[str, Any] = {}


def _sessions(path: Path) -> dict[str, list[str]]:
    key = f"{path}:{path.stat().st_mtime_ns}"
    if key not in _CACHE:
        _CACHE.clear()
        _CACHE[key] = read_json(path)
    return _CACHE[key]


def expand_prompt(task: dict[str, Any]) -> str:
    return ("A user asks their assistant a question about things they said in earlier chats. Help search those "
            "chats: give `keywords`, up to 15 words or short phrases likely to appear in the user's own messages "
            "that hold the answer (names, objects, activities, synonyms). If the question points to a time "
            "(\"last week\", \"in March\", \"two months ago\"), give the date range to search as `date_from` and "
            "`date_to` (YYYY/MM/DD), else leave both empty.\n\n"
            f"Today is {task['question_date']}.\nQuestion: {task['question']}\n")


def run_task(task: dict[str, Any], arm: str, options: dict[str, Any], call: Callable,
             prepared: Any, root: Path) -> dict[str, Any]:
    from .providers import ModelFailure
    sessions = _sessions(Path(root) / "inputs" / NAME / "sessions.json")
    texts = [" ".join(sessions[s]) for s in task["sessions"]]
    plain = BM25Okapi([t.split(" ") for t in texts]).get_scores(task["question"].split(" "))
    if arm == BASELINE_ARM:
        return {"ranking": [task["sessions"][i] for i in rank(plain)[:TOP]]}
    keywords, window = [], None
    if options.get("expand", True):
        try:
            reply = json.loads(call(expand_prompt(task), EXPAND_SCHEMA, ATTEMPT_TOKENS))
            keywords = [str(k) for k in reply.get("keywords", [])][:15]
            start, end = _date(str(reply.get("date_from", ""))), _date(str(reply.get("date_to", "")))
            window = (start, end) if start and end and start <= end else None
        except ValueError:
            pass
        except ModelFailure as exc:
            return {"error": exc.kind}
    query = normalise(task["question"] + " " + " ".join(keywords))
    scores = BM25Okapi([normalise(t) or ["\0"] for t in texts]).get_scores(query)
    if options.get("time_window") and window:
        top = max(scores) or 1.0
        for i, d in enumerate(task["dates"]):
            when = _date(d)
            if when and window[0] <= when <= window[1]:
                scores[i] += 0.5 * top
    order = rank(scores)
    if options.get("fusion"):
        fused = [0.0] * len(scores)
        for ranking in (order, rank(plain)):
            for position, i in enumerate(ranking):
                fused[i] += 1 / (60 + position + 1)
        order = rank(fused)
    return {"ranking": [task["sessions"][i] for i in order[:TOP]], "keywords": keywords,
            "window": [str(window[0]), str(window[1])] if window else None}


# ------------------------------------------------------------------------------------ grade
def _dcg(relevances: list[int], k: int) -> float:
    rel = relevances[:k]
    # as upstream: rel[0] + sum(rel[1:] / log2(arange(2, len + 1))), so the second item has weight 1
    return (rel[0] + sum(r / math.log2(i + 1) for i, r in enumerate(rel[1:], start=1))) if rel else 0.0


def metrics(ranking: list[str], evidence_ids: list[str], corpus: int, k: int) -> dict[str, float]:
    """LongMemEval's evaluate_retrieval at k (recall_any, recall_all, ndcg_any)."""
    top = set(ranking[:k])
    gold = set(evidence_ids)
    ideal = [1] * len(gold) + [0] * max(0, corpus - len(gold))
    actual = [1 if s in gold else 0 for s in ranking[:k]]
    ideal_dcg = _dcg(ideal, k)
    return {f"recall_any@{k}": float(any(s in top for s in gold)), f"recall_all@{k}": float(all(s in top for s in gold)),
            f"ndcg_any@{k}": round(_dcg(actual, k) / ideal_dcg, 6) if ideal_dcg else 0.0}


def grade_in_worker(job: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for arm, answers in sorted(job["answers"].items()):
        graded = {}
        for tid, answer in sorted(answers.items()):
            label = job["labels"][tid]
            row: dict[str, Any] = {"kind": label["kind"], "metrics": {}}
            if answer.get("state") and answer["state"] != "completed":
                row.update(correct=False, category=answer["state"])
            elif answer.get("error") or not answer.get("ranking"):
                row.update(correct=False, category=answer.get("error") or "invalid_response")
            else:
                for k in KS:
                    row["metrics"].update(metrics(answer["ranking"], label["evidence"], job["corpus_sizes"][tid], k))
                ok = row["metrics"]["recall_all@5"] == 1.0
                row.update(correct=ok, category="correct" if ok else f"miss_{label['kind']}")
            graded[tid] = row
        out[arm] = graded
    return out


def exposure_strings(labels: dict[str, Any]) -> dict[str, list[str]]:
    return {}  # evidence ids are hashes that every task lists among its sessions


def regression_ok(incumbent: dict[str, dict], candidate: dict[str, dict]) -> tuple[bool, str]:
    before = sum(g["correct"] for g in incumbent.values())
    after = sum(g["correct"] for g in candidate.values())
    if after < before:
        return False, f"recall_all@5 fell {before}->{after}"
    return True, "ok"


def options_key(options: dict[str, Any]) -> str:
    on = [f"{k}={v}" for k, v in sorted(options.items()) if INCUMBENT.get(k) != v]
    return "memory[" + ",".join(on) + "]" if on else "memory[incumbent]"

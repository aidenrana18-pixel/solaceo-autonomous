"""Adapter from QUITE (Bayesian-network word problems, CC BY 4.0) to the `network` claim mode.

Each item is one evidence/query pair from one QUITE network: the problem text is the
network's numeric premises, the evidence and the question; the target is QUITE's answer.
We score three things on the same item and model:

  direct      the model's bare numeric answer
  claim       the model's stated answer alongside a `network` claim
  computed    exact inference in the model's own network (the verifier as calculator)

plus whether the claim verified, and `verified_but_wrong`: the checker accepted a claim
whose network did not match QUITE's. QUITE is public; it may be in training data.
No model, network or file write happens here: the model client is injected.
"""
from __future__ import annotations

import csv
import json
import random
import re
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from . import claim_prompt, claim_schema
from . import reasoning_verifiers as rv

TOLERANCE = 0.01          # absolute, on a probability
STRICT_TOLERANCE = 0.001

API_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}, "claim_json": {"type": "string"}},
    "required": ["answer", "claim_json"],
}
DIRECT_SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}

HINT = """Use mode network:
{"nodes": {node: [state, ...]}, "parents": {node: [parent, ...]},
 "cpt": {node: [{"given": {parent: state, ...}, "dist": {state: p, ...}}, ...]},
 "evidence": {node: state}, "query": {node: state}, "answer": p}
Give every node of the story with all its states, and for each node one cpt row per
combination of its parents' states ("given" is {} for a node with no parents). Each dist
covers all the node's states and sums to exactly 1: fill in complements the text leaves
implicit. Probabilities are exact decimal or fraction strings such as "0.295" or "1/3".
"evidence" holds the observed facts, "query" the state asked about, and "answer" is
P(query | evidence). Also return `answer`: that probability as a decimal string."""


def load_items(data_dir: Path, n: int, seed: int = 0, split: str = "test") -> list[dict[str, Any]]:
    """A seeded sample of n evidence/query pairs from the networks in one QUITE split."""
    root = Path(data_dir)
    meta = [r for r in csv.DictReader((root / "Metadata.csv").open(encoding="utf-8")) if r["split"] == split]
    pool = []
    for row in sorted(meta, key=lambda r: r["filename"]):
        story = json.loads((root / "data" / f"{row['filename']}.json").read_text(encoding="utf-8"))
        premises = "\n".join(p["content"] for p in story["numeric_premises"])
        for qe in story["evidence_query_pairs"]:
            evidence = " ".join(qe["evidences"])
            pool.append({"id": f"{row['filename']}:{qe['id']}", "network": row["filename"],
                         "reasoning": qe.get("reasoning_types", []), "target": float(qe["answer"]),
                         "problem": f"{premises}\n\nEvidence: {evidence or '(none)'}\nQuestion: {qe['query']}"})
    random.Random(f"quite:{split}:{seed}").shuffle(pool)
    return sorted(pool[:n], key=lambda i: i["id"])


def claim_prompt_for(item: Mapping[str, Any], feedback: str | None = None) -> str:
    text = (f"{claim_prompt.INSTRUCTIONS}\n\n{HINT}\n\nProblem:\n{item['problem']}\n")
    if feedback:
        text += f"\nYour previous claim was checked and found wrong:\n{feedback}\nReturn a corrected answer and claim.\n"
    return text


def direct_prompt(item: Mapping[str, Any]) -> str:
    return ("Answer the probability question below. Return JSON with `answer`: the probability as a "
            f"decimal string between 0 and 1. Give only the number, no working.\n\nProblem:\n{item['problem']}\n")


_NUM = re.compile(r"-?\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?%?")


def parse_probability(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        x = float(value)
    elif isinstance(value, str) and (m := _NUM.search(value.replace(",", ""))):
        t = m.group(0)
        try:
            x = float(Fraction(t.rstrip("%"))) / (100 if t.endswith("%") else 1)
        except (ValueError, ZeroDivisionError):
            return None
    else:
        return None
    return x if 0 <= x <= 1 else None


def _json(raw: Any) -> dict[str, Any]:
    try:
        out = json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        return {}
    return out if isinstance(out, dict) else {}


def computed_answer(claim: Mapping[str, Any] | None) -> float | None:
    """Exact P(query | evidence) in the model's own network, or None if it is malformed."""
    if not claim or claim.get("mode") != "network" or not isinstance(claim.get("payload"), Mapping):
        return None
    p = claim["payload"]
    try:
        return float(rv.network_probability(p["nodes"], p["parents"], p["cpt"], p["evidence"], p["query"]))
    except Exception:  # malformed claims of any shape count as "no computed answer"
        return None


def _close(x: float | None, target: float, tol: float = TOLERANCE) -> bool:
    return x is not None and abs(x - target) <= tol


def solve_item(call_claim: Callable[[str], str], call_direct: Callable[[str], str] | None,
               item: Mapping[str, Any], retries: int = 1) -> dict[str, Any]:
    target = item["target"]
    out: dict[str, Any] = {"id": item["id"], "network": item["network"], "reasoning": item["reasoning"],
                           "target": target}
    if call_direct is not None:
        direct = parse_probability(_json(call_direct(direct_prompt(item))).get("answer"))
        out["direct"] = {"answer": direct, "correct": _close(direct, target),
                         "strict": _close(direct, target, STRICT_TOLERANCE)}
    attempts = []
    feedback = None
    for _ in range(retries + 1):
        outer = _json(call_claim(claim_prompt_for(item, feedback)))
        claim, error = claim_prompt.parse_claim_text(json.dumps({"claim_json": outer.get("claim_json")}))
        verdict = claim_schema.verify_claim(claim) if claim is not None else rv.Verdict(rv.UNVERIFIABLE, error)
        stated = parse_probability(outer.get("answer"))
        computed = computed_answer(claim)
        attempts.append({"status": verdict.status, "reason": verdict.reason[:120], "stated": stated,
                         "computed": computed, "correct": _close(stated, target),
                         "computed_correct": _close(computed, target),
                         "strict": _close(stated, target, STRICT_TOLERANCE)})
        if verdict.ok:
            break
        feedback = claim_prompt.describe(verdict)
    out["attempts"] = attempts
    out["final"] = attempts[-1]
    return out


def summarise(results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    def counts(rs: Sequence[Mapping[str, Any]]) -> dict[str, int]:
        fin = [r["final"] for r in rs]
        c = {"n": len(rs),
             "claim_first_correct": sum(r["attempts"][0]["correct"] for r in rs),
             "claim_final_correct": sum(a["correct"] for a in fin),
             "claim_final_strict": sum(a["strict"] for a in fin),
             "computed_correct": sum(a["computed_correct"] for a in fin),
             "verified": sum(a["status"] == rv.VERIFIED for a in fin),
             "refuted": sum(a["status"] == rv.REFUTED for a in fin),
             "unverifiable": sum(a["status"] == rv.UNVERIFIABLE for a in fin),
             "verified_and_correct": sum(a["status"] == rv.VERIFIED and a["correct"] for a in fin),
             "verified_but_wrong": sum(a["status"] == rv.VERIFIED and not a["correct"] for a in fin),
             "retries_used": sum(len(r["attempts"]) > 1 for r in rs)}
        if rs and all("direct" in r for r in rs):
            c["direct_correct"] = sum(r["direct"]["correct"] for r in rs)
            c["direct_strict"] = sum(r["direct"]["strict"] for r in rs)
        return c
    kinds = sorted({k for r in results for k in r["reasoning"]})
    return {"overall": counts(results),
            "by_reasoning": {k: counts([r for r in results if k in r["reasoning"]]) for k in kinds}}

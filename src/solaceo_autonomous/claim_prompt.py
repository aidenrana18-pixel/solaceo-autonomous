"""Prompt and translator that turn a word problem into a verifiable reasoning claim.

The model reads a problem, formalises it, states its answer, and returns one claim in
`claim_schema` form. `solve` verifies the claim and, if it was refuted, shows the model
the verifier's witness once and asks again. The model client is injected, so tests use a
fake and the real run uses `planner_provider.ClaudeCodingProvider`.

Two things are reported separately because they are easy to confuse:
  self-consistent  the answer is right for the model's OWN formalisation
  answer-correct   the answer is right for a reference formalisation (`answer_correct`)
A verifier cannot tell if the model formalised the problem faithfully. Only the second
number, computed from a hand-written reference, measures that.
"""

from __future__ import annotations

import json
import re
from fractions import Fraction
from typing import Any, Callable, Mapping, Sequence

from . import claim_schema
from . import reasoning_verifiers as rv

# Which payload keys carry the model's answer, per mode. The rest is the formalisation.
ANSWER_KEYS = {
    "entailment": ("claim",),
    "contradiction": ("claim",),
    "elimination": ("survivors",),
    "posterior": ("posterior",),
    "bayesnet": ("answer",),
}

# The API gets a loose wrapper so formulas stay free-form; the claim is parsed locally.
API_SCHEMA = {
    "type": "object",
    "properties": {"claim_json": {"type": "string"}},
    "required": ["claim_json"],
}

INSTRUCTIONS = f"""You turn one reasoning problem into a machine-checkable claim.
Formalise the problem, work out the answer, and return the claim as a JSON string in
`claim_json`. Use schema "{claim_schema.SCHEMA_VERSION}". Pick exactly one mode:

entailment: {{"premises": [F, ...], "conclusion": F, "claim": "entails" | "not_entails"}}
contradiction: {{"premises": [F, ...], "claim": "consistent" | "contradictory"}}
elimination: {{"hypotheses": {{name: {{observable: value}}}}, "observations": {{observable: value}},
              "survivors": [name, ...]}}
posterior: {{"prior": {{h: p}}, "likelihood": {{h: p}}, "posterior": {{h: p}}}}

bayesnet: {{"nodes": {{name: {{"states": [s, ...], "parents": [name, ...],
          "cpt": [{{"given": {{parent: state}}, "dist": {{state: p}}}}, ...]}}}},
          "evidence": {{node: state}}, "query": {{"node": name, "state": s}}, "answer": p}}
          One cpt row per combination of parent states (a node with no parents has one row
          with "given": {{}}). Each row's dist covers every state and sums to 1: fill in
          any entry the premises leave out so that it does. Keep the claim compact.

A formula F is an atom (a short lowercase string) or a list: ["not", F], ["and", F, ...],
["or", F, ...], ["implies", F, F], ["iff", F, F]. Probabilities are strings like "1/3".
For elimination, list a prediction only where the hypothesis really makes one.
In posterior, "likelihood" is P(evidence | h) for each hypothesis, and your "posterior"
is P(h | evidence) as exact fractions.
Return only the claim object: {{"schema": "{claim_schema.SCHEMA_VERSION}", "mode": ..., "payload": {{...}}}}."""


def build_prompt(problem: str, feedback: str | None = None) -> str:
    text = f"{INSTRUCTIONS}\n\nProblem:\n{problem.strip()}\n"
    if feedback:
        text += f"\nYour previous claim was checked and found wrong:\n{feedback}\nReturn a corrected claim.\n"
    return text


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_claim_text(text: Any) -> tuple[dict[str, Any] | None, str]:
    """Return (claim, error). Accepts the wrapper object or a bare claim, with or without fences."""
    try:
        outer = json.loads(_FENCE.sub("", text.strip())) if isinstance(text, str) else None
        inner = outer.get("claim_json") if isinstance(outer, dict) and "claim_json" in outer else outer
        if isinstance(inner, str):
            inner = json.loads(_FENCE.sub("", inner.strip()))
    except (ValueError, AttributeError):
        return None, "output was not valid JSON"
    if not isinstance(inner, dict):
        return None, "claim was not a JSON object"
    return inner, ""


def describe(verdict: rv.Verdict) -> str:
    witness = json.dumps(verdict.witness, sort_keys=True, default=str)[:600] if verdict.witness is not None else "none"
    return f"status={verdict.status}; reason={verdict.reason}; witness={witness}"


def _norm(name: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def align_names(names: Sequence[Any], reference: Sequence[str]) -> dict[Any, str] | None:
    """Map a model's hypothesis names onto the reference's, or None if it is not unambiguous.

    Names match when equal after lower-casing and dropping punctuation, or when one
    contains the other ("urn_A" and "A"). Each name must match exactly one reference name
    and no two may match the same one, so a bad guess fails instead of passing by luck.
    """
    ref_norm = {r: _norm(r) for r in reference}
    mapping: dict[Any, str] = {}
    for name in names:
        n = _norm(name)
        exact = [r for r, rn in ref_norm.items() if rn == n]
        hits = exact or [r for r, rn in ref_norm.items() if n and rn and (rn in n or n in rn)]
        if len(hits) != 1:
            return None
        mapping[name] = hits[0]
    return mapping if len(set(mapping.values())) == len(mapping) else None


def _rename(claim: Mapping[str, Any], reference: Mapping[str, Any]) -> dict[str, Any] | None:
    """The model's answer fields, with hypothesis names translated to the reference's."""
    mode, payload = claim.get("mode"), claim.get("payload")
    if mode != reference.get("mode") or not isinstance(payload, Mapping):
        return None
    keys = ANSWER_KEYS.get(mode, ())
    if not all(k in payload for k in keys):
        return None
    answer = {k: payload[k] for k in keys}
    ref_names = list(reference["payload"].get("hypotheses", reference["payload"].get("prior", {})))
    try:
        if mode == "elimination":
            mapping = align_names(list(answer["survivors"]), ref_names)
            if mapping is None:
                return None
            answer["survivors"] = [mapping[n] for n in answer["survivors"]]
        elif mode == "posterior":
            mapping = align_names(list(answer["posterior"]), ref_names)
            if mapping is None:
                return None
            answer["posterior"] = {mapping[n]: v for n, v in answer["posterior"].items()}
    except (TypeError, AttributeError):
        return None
    return answer


def answer_correct(claim: Mapping[str, Any], reference: Mapping[str, Any]) -> bool:
    """Keep the model's answer, swap in the reference formalisation, and verify."""
    answer = _rename(claim, reference)
    if answer is None:
        return False
    merged = {**reference["payload"], **answer}
    return claim_schema.verify_claim({**reference, "payload": merged}).ok


def answers_agree(a: Mapping[str, Any] | None, b: Mapping[str, Any] | None, tolerance: str = "1/100") -> bool:
    """Do two independent claims give the same answer to the same problem?

    Used as a fidelity check that needs no reference: if two separate formalisations
    reach different answers, at least one is wrong, and the pair should not be trusted.
    """
    if not a or not b or a.get("mode") != b.get("mode"):
        return False
    pa, pb = a.get("payload"), b.get("payload")
    if not isinstance(pa, Mapping) or not isinstance(pb, Mapping):
        return False
    mode = a["mode"]
    try:
        if mode in ("entailment", "contradiction"):
            return pa.get("claim") == pb.get("claim") and pa.get("claim") is not None
        if mode == "elimination":
            names_b = list(pb["survivors"])
            mapping = align_names(list(pa["survivors"]), names_b) if pa["survivors"] else {}
            return mapping is not None and len(pa["survivors"]) == len(names_b) and set(mapping.values()) == set(names_b)
        if mode == "posterior":
            # A hypothesis is identified by its (prior, likelihood) pair, so "healthy" and
            # "no_disease" match. If pairs are not unique that identity is ambiguous, so
            # fall back to matching by name.
            tol = Fraction(tolerance)

            def rows(p: Mapping[str, Any]) -> dict[tuple[Fraction, Fraction], Fraction]:
                out = {(Fraction(p["prior"][n]), Fraction(p["likelihood"][n])): Fraction(p["posterior"][n])
                       for n in p["posterior"]}
                return out if len(out) == len(p["posterior"]) else {}

            ra, rb = rows(pa), rows(pb)
            if ra and rb:
                return set(ra) == set(rb) and all(abs(ra[k] - rb[k]) <= tol for k in ra)
            mapping = align_names(list(pa["posterior"]), list(pb["posterior"]))
            if mapping is None or len(pa["posterior"]) != len(pb["posterior"]):
                return False
            return all(abs(Fraction(pa["posterior"][n]) - Fraction(pb["posterior"][m])) <= tol
                       for n, m in mapping.items())
    except (TypeError, ValueError, KeyError, AttributeError, ZeroDivisionError):
        return False
    return False


def solve(call: Callable[[str], str], problem: str, reference: Mapping[str, Any] | None = None,
          retries: int = 1, second_opinion: bool = False) -> dict[str, Any]:
    """Ask, verify, and on a refutation or unverifiable claim retry with the witness.

    `call(prompt)` returns the model's raw JSON text. Returns one record per attempt.
    """
    attempts: list[dict[str, Any]] = []
    feedback = None
    for _ in range(retries + 1):
        raw = call(build_prompt(problem, feedback))
        claim, error = parse_claim_text(raw)
        if claim is None:
            verdict = rv.Verdict(rv.UNVERIFIABLE, error)
        else:
            verdict = claim_schema.verify_claim(claim)
        record = {"status": verdict.status, "reason": verdict.reason, "claim": claim,
                  "answer_correct": bool(claim and reference and answer_correct(claim, reference))}
        attempts.append(record)
        if verdict.ok:
            break
        feedback = describe(verdict)
    result: dict[str, Any] = {"attempts": attempts, "final": attempts[-1]}
    if second_opinion:
        # One more fresh, feedback-free formalisation; it must reach the same answer.
        other, _ = parse_claim_text(call(build_prompt(problem)))
        result["second_claim"] = other
        result["agrees"] = answers_agree(attempts[-1]["claim"], other)
    return result


def summarise(results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Counts for first attempt vs after one retry, over a list of `solve` results."""
    n = len(results)
    first = [r["attempts"][0] for r in results]
    last = [r["final"] for r in results]
    return {
        "problems": n,
        "first_attempt": {"verified": sum(a["status"] == rv.VERIFIED for a in first),
                          "unverifiable": sum(a["status"] == rv.UNVERIFIABLE for a in first),
                          "answer_correct": sum(a["answer_correct"] for a in first)},
        "after_retry": {"verified": sum(a["status"] == rv.VERIFIED for a in last),
                        "unverifiable": sum(a["status"] == rv.UNVERIFIABLE for a in last),
                        "answer_correct": sum(a["answer_correct"] for a in last)},
        "retries_used": sum(len(r["attempts"]) > 1 for r in results),
        "second_opinion": _second_opinion_counts(results),
    }


def _second_opinion_counts(results: Sequence[Mapping[str, Any]]) -> dict[str, int] | None:
    """How well "two formalisations agree" predicts a correct answer. None if not used."""
    checked = [r for r in results if "agrees" in r]
    if not checked:
        return None
    agree = [r for r in checked if r["agrees"]]
    disagree = [r for r in checked if not r["agrees"]]
    return {"checked": len(checked),
            "agree": len(agree), "agree_and_correct": sum(r["final"]["answer_correct"] for r in agree),
            "disagree": len(disagree), "disagree_but_correct": sum(r["final"]["answer_correct"] for r in disagree)}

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
from typing import Any, Callable, Mapping, Sequence

from . import claim_schema
from . import reasoning_verifiers as rv

# Which payload keys carry the model's answer, per mode. The rest is the formalisation.
ANSWER_KEYS = {
    "entailment": ("claim",),
    "contradiction": ("claim",),
    "elimination": ("survivors",),
    "posterior": ("posterior",),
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


def answer_correct(claim: Mapping[str, Any], reference: Mapping[str, Any]) -> bool:
    """Keep the model's answer, swap in the reference formalisation, and verify."""
    mode = claim.get("mode")
    if mode != reference.get("mode") or not isinstance(claim.get("payload"), Mapping):
        return False
    keys = ANSWER_KEYS.get(mode, ())
    if not all(k in claim["payload"] for k in keys):
        return False
    merged = {**reference["payload"], **{k: claim["payload"][k] for k in keys}}
    return claim_schema.verify_claim({**reference, "payload": merged}).ok


def solve(call: Callable[[str], str], problem: str, reference: Mapping[str, Any] | None = None,
          retries: int = 1) -> dict[str, Any]:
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
        record = {"status": verdict.status, "reason": verdict.reason,
                  "answer_correct": bool(claim and reference and answer_correct(claim, reference))}
        attempts.append(record)
        if verdict.ok:
            break
        feedback = describe(verdict)
    return {"attempts": attempts, "final": attempts[-1]}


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
    }

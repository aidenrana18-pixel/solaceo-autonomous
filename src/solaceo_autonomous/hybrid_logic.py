"""Route logic problems between a deterministic solver and bounded model adapters.

Three request shapes:
  {"premises", "conclusion"}  formal propositional logic, decided exactly with no model;
  {"theory", "statement"}     open-world facts and rules in English: a model formalizes them as
                              Horn rules and an exact forward-chainer decides (horn_logic, measured
                              120/120 vs 106/120 direct on ProofWriter);
  {"problem"}                 other prose logic: a model writes a checked claim.
"""
from collections.abc import Callable, Mapping

from . import horn_logic
from .agent_brain import checked_logic_answer
from .reasoning_verifiers import verify_entailment


def answer(
    request: Mapping,
    *,
    local: Callable[[str], str] | None = None,
    fallback: Callable[[str], str] | None = None,
    formalize: Callable[[str, dict], str] | None = None,
) -> dict:
    """Try each configured model at most once. Direct formulas need no model.

    `formalize(prompt, json_schema)` is a structured-output model call, used for theory requests.
    """
    if request.keys() == {"premises", "conclusion"}:
        premises = request["premises"]
        if not isinstance(premises, (list, tuple)):
            return {"route": "deterministic", "status": "unverifiable", "calls": []}
        verdict = verify_entailment(premises, request["conclusion"])
        return {"route": "deterministic", "status": verdict.status, "reason": verdict.reason,
                "witness": verdict.witness, "calls": []}
    if request.keys() == {"theory", "statement"}:
        theory, statement = request["theory"], request["statement"]
        if not all(isinstance(x, str) and 0 < len(x.strip()) <= 8000 for x in (theory, statement)):
            raise ValueError("Theory and statement must each contain 1 to 8000 characters")
        if formalize is None:
            return {"route": None, "status": "abstained", "reason": "no formalizer configured", "calls": []}
        try:
            result = horn_logic.answer(formalize, theory, statement)
        except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
            return {"route": "horn", "status": "abstained", "reason": type(exc).__name__, "calls": ["horn"]}
        return {"route": "horn", "status": "derived", "label": result["label"],
                "source_alignment": "unverified", "repaired": result["repaired"],
                "calls": ["horn"] * result["attempts"]}
    if request.keys() != {"problem"} or not isinstance(request["problem"], str):
        raise ValueError("Supply formal premises and conclusion, a theory and statement, or one prose problem")
    problem = request["problem"].strip()
    if not problem or len(problem) > 8000:
        raise ValueError("Prose problem must contain 1 to 8000 characters")
    calls = []
    for route, provider in (("local", local), ("fallback", fallback)):
        if provider is None:
            continue
        calls.append(route)
        try:
            result = checked_logic_answer(provider, problem, enabled=True, retries=0)
        except (OSError, ValueError, RuntimeError):
            continue
        if result and result["accepted"]:
            return {"route": route, "status": "formalization_verified",
                    "source_alignment": "unverified", "claim": result["claim"], "calls": calls}
    return {"route": None, "status": "abstained", "calls": calls}

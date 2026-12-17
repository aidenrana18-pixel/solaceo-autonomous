"""Route logic problems between a deterministic solver and bounded model adapters."""
from collections.abc import Callable, Mapping

from .agent_brain import checked_logic_answer
from .reasoning_verifiers import verify_entailment


def answer(
    request: Mapping,
    *,
    local: Callable[[str], str] | None = None,
    fallback: Callable[[str], str] | None = None,
) -> dict:
    """Try each configured model at most once. Direct formulas need no model."""
    if request.keys() == {"premises", "conclusion"}:
        premises = request["premises"]
        if not isinstance(premises, (list, tuple)):
            return {"route": "deterministic", "status": "unverifiable", "calls": []}
        verdict = verify_entailment(premises, request["conclusion"])
        return {"route": "deterministic", "status": verdict.status, "reason": verdict.reason,
                "witness": verdict.witness, "calls": []}
    if request.keys() != {"problem"} or not isinstance(request["problem"], str):
        raise ValueError("Supply formal premises and conclusion or one prose problem")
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

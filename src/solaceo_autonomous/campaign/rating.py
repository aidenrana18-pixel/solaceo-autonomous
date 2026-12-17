"""Turn graded evidence into roadmap ratings (0-10 per phase) and gate decisions.

Bands (docs/CAMPAIGN_PLAN.md section 1):
  0-4  components, fixtures and interpretable pilot results
  5-7  reliable end-to-end execution and a measured result on held-aside tasks
  8-9  replicated gains or near-ceiling performance, with costs and regressions measured
  10   the phase gate passes on two disjoint groups, zero interventions, reproducible reports,
       all regression checks passing.
"""
from __future__ import annotations

EXACT_TARGET = 0.95
POOLED_LOWER_BOUND = 0.90


def exact_answer_gate(groups: dict[str, dict], pooled: dict) -> bool:
    return (all(g["candidate"]["rate"] is not None and g["candidate"]["rate"] >= EXACT_TARGET for g in groups.values())
            and pooled["ci_low"] is not None and pooled["ci_low"] >= POOLED_LOWER_BOUND)


def improvement_gate(groups: dict[str, dict], newly_failing: int) -> bool:
    return newly_failing == 0 and all(g["candidate"]["k"] > g["baseline"]["k"] for g in groups.values())


def ladder(*, state: str, paid_evidence: bool, integration_ok: bool, groups: dict[str, dict],
           kind: str, gate: bool, interventions: int, reproducible: bool, regressions_ok: bool,
           pooled: dict | None, pooled_p: float | None) -> tuple[int, list[str]]:
    """Highest rating the evidence supports, with the reason for each step that was not reached."""
    notes: list[str] = []
    if state not in {"completed"}:
        return (3 if integration_ok else 0), [f"track state {state}"]
    if not integration_ok:
        return 0, ["integration checks failed"]
    if not paid_evidence:
        return 3, ["integration-only run with the scripted model: components and fixtures, no measured result"]
    measured = [g for g in groups.values() if g["n"]]
    if not measured:
        return 4, ["no held-aside group measured"]
    rating = 5
    if len(measured) == 2:
        rating = 6
    else:
        notes.append("only one held-aside group measured")
    if rating == 6 and all(g["candidate"]["k"] >= g["baseline"]["k"] for g in measured):
        rating = 7
    elif rating == 6:
        notes.append("candidate below baseline in a group")
    gain = all(g["candidate"]["k"] > g["baseline"]["k"] and g["candidate_only"] > g["baseline_only"] for g in measured)
    ceiling = all((g["candidate"]["rate"] or 0) >= EXACT_TARGET for g in measured)
    if rating == 7 and (gain or ceiling) and regressions_ok:
        rating = 8
    elif rating == 7:
        notes.append("no replicated gain or near-ceiling result with regressions passing")
    strong = (exact_answer_gate(groups, pooled) if kind == "exact" and pooled else
              gain and pooled_p is not None and pooled_p < 0.05)
    if rating == 8 and strong:
        rating = 9
    elif rating == 8:
        notes.append("pooled evidence below the strong-result bar")
    if rating == 9 and gate and interventions == 0 and reproducible and regressions_ok:
        rating = 10
    elif rating == 9:
        notes.append("phase gate, zero interventions, reproduction or regression checks not all met")
    return rating, notes

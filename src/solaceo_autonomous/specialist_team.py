"""Bounded sequential specialist coordinator for Solaceo Autonomous (Milestone 6).

Implements typed Researcher, Planner, Implementer, and Critic contracts under
one central durable runtime and evidence reconciler. Specialists submit cited
claims only—they never vote facts into existence, and conflicting reports
trigger explicit escalation rather than silent averaging.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import durable_runtime, grounded_memory
from .general_benchmark_agents import ClaudeBenchmarkAgent, MemoryPlanClaudeAgent
from .grounded_memory import (
    DEFAULT_MEMORY_PATH,
    GroundedMemoryError,
    retrieve_memories,
    retrieve_skills,
)
from .planner_provider import ClaudeCodingProvider
from .research_planner import PlannerError
from .workflow_planning import next_workflow_action

SPECIALIST_ROLES = ("researcher", "planner", "implementer", "critic")


class SpecialistError(ValueError):
    """Raised when a specialist report violates typed contract or citation rules."""


@dataclass(frozen=True)
class SpecialistReport:
    """Typed output produced by one bounded specialist role."""

    role: str
    summary: str
    claims: list[dict[str, Any]]
    proposed_action: dict[str, Any] | None
    blockers: list[str]
    confidence: float


def validate_specialist_report(
    report: SpecialistReport,
    *,
    allowed_citations: set[str],
) -> dict[str, Any]:
    """Enforce cited-evidence contract: ungrounded claims are rejected, never voted in."""
    if report.role not in SPECIALIST_ROLES:
        raise SpecialistError(f"Unknown specialist role: {report.role!r}")
    if isinstance(report.confidence, bool) or not 0.0 <= float(report.confidence) <= 1.0:
        raise SpecialistError("Specialist confidence must be in [0.0, 1.0].")

    verified_claims: list[dict[str, Any]] = []
    ungrounded: list[dict[str, Any]] = []
    for claim in report.claims:
        if not isinstance(claim, dict):
            raise SpecialistError("Each specialist claim must be a dict.")
        topic = str(claim.get("topic_key", "")).strip()
        text = str(claim.get("claim", "")).strip()
        citation = str(claim.get("citation", "")).strip()
        if not topic or not text:
            raise SpecialistError("Specialist claim requires non-empty topic_key and claim.")
        if not citation or (allowed_citations and citation not in allowed_citations):
            ungrounded.append({"topic_key": topic, "claim": text, "citation": citation})
            continue
        verified_claims.append({"topic_key": topic, "claim": text, "citation": citation})

    return {
        "role": report.role,
        "summary": report.summary,
        "verified_claims": verified_claims,
        "ungrounded_claims": ungrounded,
        "proposed_action": report.proposed_action,
        "blockers": list(report.blockers),
        "confidence": float(report.confidence),
    }


def reconcile_reports(
    reports: list[dict[str, Any]],
    *,
    memory_path: Path | None = None,
) -> dict[str, Any]:
    """Reconcile sequential specialist reports and detect conflicts without voting."""
    by_topic: dict[str, list[dict[str, Any]]] = {}
    all_blockers: list[str] = []
    ungrounded_count = 0

    for rep in reports:
        ungrounded_count += len(rep.get("ungrounded_claims", []))
        all_blockers.extend(rep.get("blockers", []))
        for item in rep.get("verified_claims", []):
            by_topic.setdefault(item["topic_key"], []).append({
                "role": rep["role"],
                "claim": item["claim"],
                "citation": item["citation"],
                "confidence": rep["confidence"],
            })

    conflicts: list[dict[str, Any]] = []
    agreed: dict[str, dict[str, Any]] = {}
    for topic, entries in sorted(by_topic.items()):
        distinct_claims = {e["claim"] for e in entries}
        if len(distinct_claims) > 1:
            conflicts.append({"topic_key": topic, "claims": entries})
        else:
            agreed[topic] = entries[0]

    if memory_path is not None:
        for topic, entries in by_topic.items():
            for entry in entries:
                try:
                    grounded_memory.record_memory(
                        kind="fact",
                        topic_key=topic,
                        claim=entry["claim"],
                        provenance=entry["citation"],
                        confidence=entry["confidence"],
                        scope="research_public",
                        memory_path=memory_path,
                    )
                except grounded_memory.GroundedMemoryError:
                    pass

    critic_blockers = [
        b for rep in reports if rep.get("role") == "critic" for b in rep.get("blockers", [])
    ]
    status = "conflict_escalated" if (conflicts or critic_blockers) else "reconciled"
    return {
        "status": status,
        "agreed_claims": agreed,
        "conflicts": conflicts,
        "critic_blockers": critic_blockers,
        "all_blockers": all_blockers,
        "ungrounded_rejected": ungrounded_count,
    }


def run_sequential_specialists(
    task_id: str,
    goal: str,
    handlers: dict[str, Callable[[dict[str, Any]], SpecialistReport]],
    *,
    allowed_citations: set[str],
    state_dir: Path = durable_runtime.DEFAULT_STATE_DIR,
    memory_path: Path | None = None,
    max_cost_usd: float = 1.0,
    enabled: bool = True,
) -> dict[str, Any]:
    """Run sequential specialist roles under durable_runtime; disableable fallback."""
    if not enabled:
        return {"status": "specialists_disabled", "task_id": task_id, "reports": []}

    ordered_roles = [r for r in SPECIALIST_ROLES if r in handlers]
    if not ordered_roles:
        raise SpecialistError("At least one specialist role handler is required.")

    durable_runtime.create_task(
        task_id,
        goal,
        ordered_roles,
        assumptions=["sequential_least_privilege_specialists"],
        max_steps=len(ordered_roles) * 2,
        max_cost_usd=max_cost_usd,
        state_dir=state_dir,
    )

    def make_step(role: str) -> durable_runtime.DurableStep:
        def _run(ctx: dict[str, Any]) -> dict[str, Any]:
            rep = handlers[role](ctx)
            return validate_specialist_report(rep, allowed_citations=allowed_citations)

        return durable_runtime.DurableStep(
            name=role,
            handler=_run,
            idempotency_key=f"{task_id}-{role}",
            idempotent=False,
            max_retries=0,
        )

    final_state = durable_runtime.run_durable_plan(
        task_id,
        [make_step(role) for role in ordered_roles],
        state_dir=state_dir,
    )
    if final_state["status"] != "completed":
        return {
            "status": "specialist_run_failed",
            "task_id": task_id,
            "error": final_state.get("last_error"),
            "reports": [],
        }

    reports = [final_state["context"][role] for role in ordered_roles]
    reconciliation = reconcile_reports(reports, memory_path=memory_path)
    return {
        "status": reconciliation["status"],
        "task_id": task_id,
        "reports": reports,
        "reconciliation": reconciliation,
    }


class SpecialistBenchmarkAgent(ClaudeBenchmarkAgent):
    """Two-stage Researcher/Planner + Critic verification wrapper over Claude Haiku 5.5."""

    def __init__(self, *, max_budget_usd: float = 0.50) -> None:
        super().__init__(max_budget_usd=max_budget_usd)
        self.agent_id = f"{self.agent_id}+specialist-critic"

    def act(self, observation: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        tools = observation.get("tools", [])
        tool_names = [t["name"] for t in tools]
        # On terminal / critical commitment steps, run a single-turn Critic check inside the same budget.
        is_critical_step = len(history) >= 2 and any(
            k in tool_names for k in ("submit_fix", "submit_decision", "abstain_and_clarify", "submit_solution", "finish")
        )
        schema = {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "enum": tool_names},
                "arguments_json": {"type": "string"},
                "critic_check": {"type": "string"},
            },
            "required": ["tool", "arguments_json", "critic_check"],
            "additionalProperties": False,
        }
        is_code_debug = "run_checks" in tool_names or "submit_fix" in tool_names
        prior_rejections = sum(
            1
            for h in history
            if isinstance(h.get("result"), dict) and (h["result"].get("ok") is False or h["result"].get("passed") is False)
        )
        role_note = (
            "Act sequentially as Researcher -> Planner -> Critic: verify every citation/test constraint "
            "and edge case in `critic_check` before choosing a terminal action."
            if is_critical_step
            else "Act as Researcher -> Planner: inspect before acting and track dependencies."
        )
        if is_code_debug:
            role_note += (
                " CODE_DEBUG DISCIPLINE: (1) Read EVERY file/spec completely before editing. "
                "(2) All `.py` files share ONE virtual namespace: NEVER add `import`/`from ... import` "
                "or private/dunder `_names` (violating AST rules immediately triggers a fatal constraint_violation). "
                "(3) Conserve `run_checks` budget (if `max_test_runs=1`, complete EVERY fix across ALL files before calling `run_checks` once): "
                "verify ALL edge cases (validation, bounds, clamping, types, unsorted/empty, cycles) before running checks, "
                "ensure `run_checks` passes AFTER your final edit, and do NOT call `submit_fix` until verified."
            )
        role_note += (
            " CALIBRATION: judge `confidence` strictly by the FINAL verified state at submission time: "
            "emit 0.96-0.99 when final checks/specs passed cleanly (even if an earlier step failed before you fixed it); "
            "emit 0.40-0.65 only if any check or constraint remains unverified, failed, or genuinely ambiguous."
        )
        prompt = (
            f"{role_note} Return JSON with `tool`, `arguments_json`, and a brief `critic_check`.\n"
            f"OBSERVATION={json.dumps(observation, ensure_ascii=False)}\n"
            f"RECENT_HISTORY={json.dumps(history[-10:], ensure_ascii=False)}"
        )
        try:
            raw = self._provider.complete_json_text(prompt, schema, max_tokens=2400)
            parsed = json.loads(raw)
            args = json.loads(parsed["arguments_json"])
        except (PlannerError, ValueError, KeyError, TypeError) as exc:
            if "run limit" in str(exc) or "budget" in str(exc).lower():
                raise
            return {"tool": tool_names[0], "arguments": {"_malformed": True}}
        if not isinstance(args, dict):
            args = {}
        return {"tool": parsed["tool"], "arguments": args}


class UnifiedAdaptiveAgent(MemoryPlanClaudeAgent):
    """Unified flagship agent combining grounded episodic memory, skills, and Researcher->Planner->Critic checks."""

    def __init__(self, *, max_budget_usd: float = 0.50) -> None:
        super().__init__(max_budget_usd=max_budget_usd)
        self.agent_id = f"{self.agent_id.removesuffix('+grounded-memory')}+unified-adaptive"

    def act(self, observation: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        if not history:
            self._reset_episode_memory()
        self._ingest_observation(observation)
        workflow_action = next_workflow_action(observation, history)
        if workflow_action is not None:
            return workflow_action

        tools = observation.get("tools", [])
        tool_names = [t["name"] for t in tools]
        is_code_debug = "run_checks" in tool_names or "submit_fix" in tool_names
        is_critical_step = len(history) >= 2 and any(
            k in tool_names for k in ("submit_fix", "submit_decision", "abstain_and_clarify", "submit_solution", "finish", "report_infeasible", "report_blocked_workflow", "report_contradiction")
        )

        mem_entries: list[dict[str, Any]] = []
        if self._mem_path is not None:
            ret = retrieve_memories("", limit=28, memory_path=self._mem_path)
            mem_entries = [
                {"topic": e["topic_key"], "claim": e["claim"], "source": e["provenance"], "status": e["effective_status"]}
                for e in ret["entries"]
            ]

        skill_entries: list[str] = []
        dim_query = str(observation.get("dimension", ""))
        if dim_query and DEFAULT_MEMORY_PATH.is_file():
            try:
                sk = retrieve_skills(dim_query, limit=3, memory_path=DEFAULT_MEMORY_PATH)
                skill_entries = [str(e["claim"]) for e in sk["entries"]]
            except GroundedMemoryError:
                skill_entries = []

        schema = {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "enum": tool_names},
                "arguments_json": {"type": "string"},
                "critic_check": {"type": "string"},
            },
            "required": ["tool", "arguments_json", "critic_check"],
            "additionalProperties": False,
        }
        evidence_action = self._evidence_action(observation, history, skill_entries, critic=True)
        if evidence_action is not None:
            return evidence_action

        check_state = {
            "checks_used": self._checks_used,
            "last_checks_passed": self._last_checks_passed,
            "edited_since_check": self._edited_since_check,
        }
        role_note = (
            "Act sequentially as Researcher -> Planner -> Critic using REMEMBERED_EVIDENCE (tracking "
            "latest superseding updates and exact scopes/bans) and LEARNED_SKILLS. "
        )
        if is_code_debug:
            role_note += (
                "CODE_DEBUG DISCIPLINE: Read ALL files/specs before editing; NEVER add `import`/`from ... import` "
                "or private `_names` across shared virtual `.py` files; fix ALL edge cases before spending `run_checks` "
                "(critical when `max_test_runs=1`!), verify tests pass after your final edit, then `submit_fix`. "
            )
        if is_critical_step:
            role_note += (
                "Verify every dependency, cycle, scope, and record requirement in `critic_check` before terminal action. "
            )
        role_note += (
            "CALIBRATION: judge `confidence` by certainty in your chosen action: emit 0.96-0.99 when final checks "
            "passed OR when all records were inspected and your unique/abstention/contradiction diagnosis is 100% proven "
            "(even after earlier transient faults); emit 0.40-0.65 only if you are still guessing or unverified."
        )
        prompt = (
            f"{role_note} Return JSON with `tool`, `arguments_json`, and concise `critic_check`.\n"
            f"OBSERVATION={json.dumps(observation, ensure_ascii=False)}\n"
            f"CHECK_STATE={json.dumps(check_state)}\n"
            f"LEARNED_SKILLS={json.dumps(skill_entries, ensure_ascii=False)}\n"
            f"REMEMBERED_EVIDENCE={json.dumps(mem_entries, ensure_ascii=False)}\n"
            f"RECENT_HISTORY={json.dumps(history[-8:], ensure_ascii=False)}"
        )
        try:
            raw = self._provider.complete_json_text(prompt, schema, max_tokens=2400)
            parsed = json.loads(raw)
            args = json.loads(parsed["arguments_json"])
        except (PlannerError, ValueError, KeyError, TypeError) as exc:
            if "run limit" in str(exc) or "budget" in str(exc).lower():
                raise
            return {"tool": tool_names[0], "arguments": {"_malformed": True}}
        if not isinstance(args, dict):
            args = {}
        return {"tool": parsed["tool"], "arguments": args}

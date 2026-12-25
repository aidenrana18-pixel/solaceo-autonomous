"""Shared self-repair path denylist for measurement and control-boundary files.

Keep this policy small and static. Both candidate generation and package application
must call it; the callers separately hard-protect this module so candidates cannot
rewrite the policy they are checked against.
"""
from __future__ import annotations

from pathlib import PurePosixPath

# Exact control and measurement modules. Name tokens below also cover future files
# added in these categories without requiring a second, drifting list.
PROTECTED_SOURCE_BASENAMES = frozenset({
    "agent_brain.py",
    "calibration.py",
    "capability_benchmark.py",
    "candidate_path_policy.py",
    "control_plane.py",
    "cycle.py",
    "durable_runtime.py",
    "ensemble.py",
    "fixed_prediction_scorer.py",
    "general_benchmark.py",
    "general_benchmark_agents.py",
    "general_benchmark_stats.py",
    "general_benchmark_worlds.py",
    "grounded_memory.py",
    "improvement_package.py",
    "improvement_loop.py",
    "memory_controls.py",
    "planner_provider.py",
    "independent_evaluator_contract.py",
    "fix_proposer.py",
    "joined_agent.py",
    "journal.py",
    "operations.py",
    "page_guard.py",
    "permissions.py",
    "promotion_gate.py",
    "research_history.py",
    "run_provenance.py",
    "scorecard.py",
    "self_model.py",
    "self_repair_agent.py",
    "skill_review.py",
    "tool_agent.py",
    "tool_reliability.py",
    "trajectory.py",
})
PROTECTED_SOURCE_NAME_TOKENS = (
    "benchmark", "evaluator", "evaluation", "scorer", "scoring", "scorecard",
    "self_repair", "agent_brain", "control_plane", "permission", "approval",
)
PROTECTED_TEST_NAME_TOKENS = (
    "agent_brain", "approval", "benchmark", "calibration", "candidate_path_policy",
    "capability_benchmark", "control_plane", "durable_and_memory",
    "durable_retry_budget", "evidence_synthesis", "durable_cancellation", "decision_diagnostics",
    "evidence_decisions", "evidence_world", "improvement_loop", "memory_controls", "provider_budget",
    "package_gate", "repair_workflows", "executive_coordinator", "data_gate", "general_runner",
    "operational_capabilities", "world_edge", "workflow_planning", "sequential_roles",
    "fixed_prediction_scorer", "frontier_and_specialists", "improvement_package",
    "grounded_memory", "operations", "policy", "promotion", "research_history",
    "run_provenance", "scorecard", "self_model", "self_repair", "specialist",
    "trajectory", "ensemble", "evaluator", "evaluation", "skill_review",
    "permission", "page_guard", "tool_reliability", "tool_agent", "joined_agent", "journal", "fix_proposer", "self_fixes",
)


def is_protected_candidate_path(relative_path: str) -> bool:
    """Return whether a repository-relative path belongs to a protected boundary.

    Invalid or non-normalized paths are rejected here as a defense in depth. The
    callers also enforce their broader path, suffix, and filesystem rules.
    """
    if not isinstance(relative_path, str) or not relative_path or "\\" in relative_path or "\x00" in relative_path:
        return True
    path = PurePosixPath(relative_path)
    if path.is_absolute() or path.as_posix() != relative_path or any(
        part in {"", ".", ".."} for part in path.parts
    ):
        return True
    if len(path.parts) < 2:
        return True

    basename = path.name.casefold()
    if path.parts[0] == "src":
        stem = basename.rsplit(".", 1)[0]
        return basename in PROTECTED_SOURCE_BASENAMES or any(
            token in stem for token in PROTECTED_SOURCE_NAME_TOKENS
        )
    if path.parts[0] == "tests":
        joined = "/".join(part.casefold() for part in path.parts[1:])
        return any(token in joined for token in PROTECTED_TEST_NAME_TOKENS)
    if path.parts[0] == "docs":
        basename = path.name.casefold()
        return any(token in basename for token in (
            "benchmark", "evaluator", "evaluation", "scorecard",
        ))
    return False

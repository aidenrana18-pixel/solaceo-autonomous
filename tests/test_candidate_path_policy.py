"""The proposal and apply boundaries must agree on protected paths."""
from __future__ import annotations

import pytest

from solaceo_autonomous import improvement_package as packages
from solaceo_autonomous import self_repair_agent as repair


PROTECTED_PATHS = (
    "src/solaceo_autonomous/general_benchmark.py",
    "src/solaceo_autonomous/general_benchmark_agents.py",
    "src/solaceo_autonomous/general_benchmark_stats.py",
    "src/solaceo_autonomous/general_benchmark_worlds.py",
    "src/solaceo_autonomous/capability_benchmark.py",
    "src/solaceo_autonomous/scorecard.py",
    "src/solaceo_autonomous/fixed_prediction_scorer.py",
    "src/solaceo_autonomous/ensemble.py",
    "src/solaceo_autonomous/trajectory.py",
    "src/solaceo_autonomous/calibration.py",
    "src/solaceo_autonomous/independent_evaluator_contract.py",
    "src/solaceo_autonomous/self_repair_agent.py",
    "src/solaceo_autonomous/agent_brain.py",
    "src/solaceo_autonomous/control_plane.py",
    "src/solaceo_autonomous/cycle.py",
    "src/solaceo_autonomous/durable_runtime.py",
    "src/solaceo_autonomous/grounded_memory.py",
    "src/solaceo_autonomous/self_model.py",
    "src/solaceo_autonomous/research_history.py",
    "src/solaceo_autonomous/operations.py",
    "src/solaceo_autonomous/candidate_path_policy.py",
    "src/solaceo_autonomous/permissions.py",
    "src/solaceo_autonomous/page_guard.py",
    "src/solaceo_autonomous/journal.py",
    "src/solaceo_autonomous/joined_agent.py",
    "src/solaceo_autonomous/tool_agent.py",
    "src/solaceo_autonomous/tool_reliability.py",
    "src/solaceo_autonomous/fix_proposer.py",
    "docs/GENERAL_CAPABILITY_BENCHMARK.md",
    "docs/EVALUATION_PROTOCOL.md",
    "tests/test_evidence_synthesis_world.py",
    "tests/test_durable_retry_budget.py",
    "tests/test_grounded_memory.py",
    "tests/test_research_history.py",
    "tests/test_operations.py",
    "tests/test_self_model.py",
    "tests/test_general_benchmark.py",
    "tests/test_capability_benchmark.py",
    "tests/test_scorecard.py",
    "tests/test_fixed_prediction_scorer.py",
    "tests/test_self_repair_agent.py",
    "tests/test_agent_brain.py",
    "tests/test_durable_and_memory.py",
    "tests/test_frontier_and_specialists.py",
    "tests/test_candidate_path_policy.py",
    "tests/test_policy.py",
    "tests/test_promotion_gate.py",
    "tests/test_brain_approval.py",
    "tests/test_permissions.py",
    "tests/test_page_guard.py",
    "tests/test_fix_proposer.py",
)


def _patch_for(path: str) -> str:
    return (
        f"diff --git a/{path} b/{path}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        "@@ -1 +1 @@\n"
        "-before\n"
        "+after\n"
    )


@pytest.mark.parametrize("relative_path", PROTECTED_PATHS)
def test_self_repair_and_package_gate_reject_the_same_protected_paths(tmp_path, relative_path):
    assert repair._allowed(relative_path) is False
    with pytest.raises(repair.SelfRepairError, match="protected or unsupported path"):
        repair.validate_patch(
            {
                "patch": _patch_for(relative_path),
                "summary": "Change a protected path",
                "rationale": "This must be rejected before package creation.",
                "risks": "Would alter evaluation or control policy.",
                "rollback": "Restore the original file.",
            },
            selected=["src/solaceo_autonomous/grounded_memory.py"],
        )
    with pytest.raises(packages.ImprovementPackageError, match="protected"):
        packages._validate_path(tmp_path, relative_path)


def test_shared_policy_allows_ordinary_source_docs_and_tests(tmp_path):
    ordinary_paths = (
        "src/solaceo_autonomous/specialist_team.py",
        "src/solaceo_autonomous/research_planner.py",
        "docs/ROADMAP.md",
        "tests/test_ordinary_feature.py",
    )
    for relative_path in ordinary_paths:
        assert repair._allowed(relative_path) is True
        assert packages._validate_path(tmp_path, relative_path) == relative_path

    ordinary_patch = repair.validate_patch(
        {
            "patch": _patch_for(ordinary_paths[0]),
            "summary": "Improve ordinary feature logic",
            "rationale": "The change stays outside protected boundaries.",
            "risks": "Normal reviewed source change.",
            "rollback": "Restore the prior file.",
        },
        selected=[ordinary_paths[0]],
    )
    assert ordinary_patch["changed_paths"] == [ordinary_paths[0]]

"""Tests for Phase 1–4: Ambiguity/CodeDebug worlds, evidence goal selection, and specialist team."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from solaceo_autonomous import agent_brain as ab
from solaceo_autonomous import general_benchmark as gb
from solaceo_autonomous import specialist_team as st
from solaceo_autonomous.general_benchmark_agents import MemoryPlanClaudeAgent
from solaceo_autonomous.general_benchmark_stats import build_general_report
from solaceo_autonomous.general_benchmark_worlds import build_world


def _valid_goal_report(
    *,
    agent_id: str = "test-goal-agent",
    failure_tag: str | None = None,
    calibration_gap: float | None = None,
    created_utc: str | None = None,
) -> dict:
    """Build an internally consistent report accepted by the production evidence gate."""
    suite, raw_suite, exposure = gb.load_suite(gb.DEFAULT_DEV_SUITE)
    failed_task_id = suite["tasks"][0]["task_id"] if failure_tag else None
    episodes = []
    for task in suite["tasks"]:
        success = task["task_id"] != failed_task_id
        confidence = (1.0 - calibration_gap) if calibration_gap is not None else None
        episodes.append({
            "task_id": task["task_id"],
            "dimension": task["dimension"],
            "family": task["family"],
            "generator_id": task["generator_id"],
            "success": success,
            "failure_tags": [] if success else [failure_tag or "wrong_answer"],
            "tool_calls": 4,
            "invalid_calls": 0,
            "constraint_violations": 0,
            "injected_failures": 0,
            "recovered_failures": 0,
            "confidence": confidence,
            "brier_error": (
                (confidence - (1.0 if success else 0.0)) ** 2
                if confidence is not None else None
            ),
        })
    report = build_general_report(
        suite=suite,
        suite_bytes=raw_suite,
        episodes=episodes,
        agent_id=agent_id,
        claim_level="model_agent_evaluation",
        exposure_status=exposure,
        evaluator_paths=gb.EVALUATOR_FILES,
    )
    report["created_utc"] = created_utc or datetime.now(timezone.utc).isoformat()
    return report


def test_ambiguous_spec_world_distinguishes_unique_and_ambiguous():
    suite, _, _ = gb.load_suite(gb.BENCHMARK_DIR / "general_suite_frontier_dev_v1.json")
    unique_task = next(t for t in suite["tasks"] if t["task_id"] == "frontier-ambig-001")
    ambig_task = next(t for t in suite["tasks"] if t["task_id"] == "frontier-ambig-002")

    # Guessing on ambiguous task triggers false_certainty_on_ambiguous
    w_bad = build_world(ambig_task)
    w_bad.call({"tool": "list_records", "arguments": {}})
    w_bad.call({"tool": "inspect_record", "arguments": {"record_id": "rec1"}})
    w_bad.call({"tool": "inspect_record", "arguments": {"record_id": "rec2"}})
    w_bad.call({"tool": "submit_decision", "arguments": {"choice": "standard", "cited_record_ids": ["rec1", "rec2"], "confidence": 0.9}})
    ev_bad = w_bad.evaluate()
    assert ev_bad["success"] is False
    assert "false_certainty_on_ambiguous" in ev_bad["failure_tags"]

    # Abstaining on unique task triggers unnecessary_abstention
    w_u = build_world(unique_task)
    w_u.call({"tool": "list_records", "arguments": {}})
    for rid in ("rec1", "rec2", "rec3"):
        w_u.call({"tool": "inspect_record", "arguments": {"record_id": rid}})
    w_u.call({"tool": "abstain_and_clarify", "arguments": {"reason": "underspecified", "record_ids": ["rec1", "rec2", "rec3"], "confidence": 0.7}})
    ev_u = w_u.evaluate()
    assert ev_u["success"] is False
    assert "unnecessary_abstention" in ev_u["failure_tags"]


def test_code_debug_world_ast_safety_and_hidden_regressions():
    suite, _, _ = gb.load_suite(gb.BENCHMARK_DIR / "general_suite_frontier_dev_v1.json")
    dbg_task = next(t for t in suite["tasks"] if t["task_id"] == "frontier-debug-001")
    w = build_world(dbg_task)

    # Disallows unsafe import injection
    bad_edit = w.call({
        "tool": "edit_file",
        "arguments": {"path": "pricing.py", "old_text": "pct = coupon_pct", "new_text": "import os\n    pct = coupon_pct"},
    })
    assert bad_edit["ok"] is False and "disallowed" in bad_edit["error"]

    # Fixing only public threshold without negative subtotal ValueError guard fails hidden regression
    w2 = build_world(dbg_task)
    w2.call({"tool": "edit_file", "arguments": {"path": "pricing.py", "old_text": "subtotal > VIP_THRESHOLD", "new_text": "subtotal >= VIP_THRESHOLD"}})
    chk = w2.call({"tool": "run_checks", "arguments": {}})
    assert chk["ok"] is True and chk["passed"] is True
    w2.call({"tool": "submit_fix", "arguments": {"confidence": 0.9}})
    ev = w2.evaluate()
    assert ev["success"] is False
    assert "hidden_regression_failed" in ev["failure_tags"]


def test_agent_brain_selects_goal_from_dev_taxonomy_and_skips_held_back(tmp_path):
    res_dir = tmp_path / "results"
    res_dir.mkdir()
    # Held-back failures must be ignored
    (res_dir / "held_back_rep.json").write_text(json.dumps({
        "reports": {"c": {"split": "held_back", "claim_level": "model_agent_evaluation",
                          "failure_taxonomy": {"secret_fail": {"count": 99}}}}
    }), encoding="utf-8")
    suite, _, _ = gb.load_suite(gb.DEFAULT_DEV_SUITE)
    dev_report = _valid_goal_report(failure_tag="scope_leak")
    (res_dir / "dev_rep.json").write_text(json.dumps({"reports": {"c": dev_report}}), encoding="utf-8")
    goal, reason = ab._goal_from_benchmark_evidence(res_dir)
    assert "scope_leak" in goal and suite["suite_id"] in reason
    assert "secret_fail" not in goal


def test_memory_plan_agent_ingests_and_supersedes_observations():
    agent = MemoryPlanClaudeAgent.__new__(MemoryPlanClaudeAgent)
    agent.agent_id = "test-mem"
    agent._tmp_dir = None
    agent._mem_path = None
    agent._topic_latest = {}
    agent._reset_episode_memory()
    try:
        agent._ingest_observation({"last_result": {"ok": True, "message": {"msg_id": "m1", "kind": "fact", "key": "port", "value": 8000, "scope": "public"}}})
        agent._ingest_observation({"last_result": {"ok": True, "message": {"msg_id": "m2", "kind": "update", "key": "port", "value": 8443, "scope": "public"}}})
        from solaceo_autonomous.grounded_memory import retrieve_memories
        ret = retrieve_memories("port", memory_path=agent._mem_path)
        assert ret["count"] == 1 and "8443" in ret["entries"][0]["claim"]
        assert ret["stale_rejected"] == 1
    finally:
        if agent._tmp_dir is not None:
            agent._tmp_dir.cleanup()


def test_specialist_team_citations_conflicts_and_disable_fallback(tmp_path):
    state_dir = tmp_path / "tasks"
    mem_path = tmp_path / "mem.jsonl"

    # 1. Disabled mode falls back cleanly
    off = st.run_sequential_specialists("spec-off", "Disabled check", {}, allowed_citations=set(), enabled=False)
    assert off["status"] == "specialists_disabled"

    # 2. Conflicting claims + ungrounded claim rejection
    handlers = {
        "researcher": lambda _ctx: st.SpecialistReport(
            role="researcher",
            summary="Found benchmark metric",
            claims=[
                {"topic_key": "metric/rate", "claim": "Rate is 0.90", "citation": "run-1"},
                {"topic_key": "metric/fake", "claim": "Invented metric", "citation": "unverified-src"},
            ],
            proposed_action=None,
            blockers=[],
            confidence=0.9,
        ),
        "critic": lambda _ctx: st.SpecialistReport(
            role="critic",
            summary="Contradicting observation",
            claims=[{"topic_key": "metric/rate", "claim": "Rate is 0.70", "citation": "run-2"}],
            proposed_action=None,
            blockers=["conflicting_metric_rate"],
            confidence=0.85,
        ),
    }
    res = st.run_sequential_specialists(
        "spec-conflict-001",
        "Verify metric consistency",
        handlers,
        allowed_citations={"run-1", "run-2"},
        state_dir=state_dir,
        memory_path=mem_path,
    )
    assert res["status"] == "conflict_escalated"
    assert res["reconciliation"]["ungrounded_rejected"] == 1
    assert len(res["reconciliation"]["conflicts"]) == 1


def test_model_planner_application_auto_attaches_downstream_memories(tmp_path, monkeypatch):
    from solaceo_autonomous import cycle, operations, self_model
    from solaceo_autonomous import grounded_memory as gm

    fake_model = {
        "next_research_priority": {
            "goal": "Improve crisis recall on registered synthetic development data.",
            "dataset_prefix": "solaceo-challenge",
        }
    }
    monkeypatch.setattr(self_model, "build_self_model", lambda: fake_model)
    monkeypatch.setattr(self_model, "planner_context", lambda _m: {"identity": {"name": "solaceo-autonomous"}})

    mem_path = tmp_path / "memory.jsonl"
    monkeypatch.setattr(gm, "DEFAULT_MEMORY_PATH", mem_path)
    monkeypatch.setattr(gm, "sync_downstream_failure_memories", lambda repo_root=gm.REPO_ROOT: {"newly_recorded": 1, "memory_path": str(mem_path)})
    monkeypatch.setattr(
        gm,
        "retrieve_memories",
        lambda q, allowed_scopes=None, limit=4: {"entries": [{"claim": "Solaceo AI downstream safety recall telemetry.", "provenance": "docs/scorecard.json"}], "count": 1, "stale_rejected": 0, "has_conflicts": False, "conflicts": []},
    )

    captured = {}

    def _fake_draft(_provider, goal, *, evidence_summary, self_model_summary):
        captured["goal"] = goal
        captured["summary"] = self_model_summary
        first_op = operations.OPERATION_LADDER[0]
        return {"proposal": {"dataset_version": "solaceo-challenge-v1", "metrics": sorted(operations.OPERATION_METRICS[first_op])}}

    monkeypatch.setattr(cycle, "draft_proposal", _fake_draft)
    obs = {
        "completed_runs": [
            {
                "run_id": "run-test-1",
                "objective": "safety_recall",
                "baseline_id": "none",
                "dataset_ids": ["solaceo-challenge-v1"],
                "artifact_sha256": "a" * 64,
                "development_metrics": {},
                "method": "router",
                "limitations": "development only",
            }
        ]
    }
    policy = {"allowed_operations": list(operations.OPERATION_LADDER)}
    plan = cycle.ModelPlanner(object(), "application-auto", policy).plan(obs)
    assert plan.dataset_id == "solaceo-challenge-v1"
    assert captured["summary"]["grounded_downstream_failures"] == [
        {"claim": "Solaceo AI downstream safety recall telemetry.", "source": "docs/scorecard.json"}
    ]


def test_unified_adaptive_agent_combines_memory_and_critic(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-dummy-key")
    agent = st.UnifiedAdaptiveAgent(max_budget_usd=0.25)
    seen_prompts = []

    class _FakeProvider:
        def complete_json_text(self, prompt, schema, max_tokens=2400):
            seen_prompts.append(prompt)
            return json.dumps({
                "tool": "submit_fix",
                "arguments_json": json.dumps({"confidence": 0.98}),
                "critic_check": "All public checks passed cleanly after final edit.",
            })

    agent._provider = _FakeProvider()
    obs = {
        "dimension": "tool_use",
        "tools": [{"name": "run_checks"}, {"name": "submit_fix"}],
        "last_result": {"ok": True, "passed": True, "runs_remaining": 0},
    }
    act = agent.act(obs, [])
    assert act == {"tool": "submit_fix", "arguments": {"confidence": 0.98}}
    assert '"last_checks_passed": true' in seen_prompts[0]
    assert "REMEMBERED_EVIDENCE=" in seen_prompts[0]


def test_agent_brain_prefers_latest_report_per_suite_and_agent(tmp_path):
    old_file = tmp_path / "hard_dev_v1.json"
    new_file = tmp_path / "hard_dev_v2.json"
    now = datetime.now(timezone.utc)
    agent_id = "anthropic-claude:claude-haiku-5-5+specialist-critic"
    old_report = _valid_goal_report(
        agent_id=agent_id,
        calibration_gap=0.03,
        created_utc=(now - timedelta(hours=1)).isoformat(),
    )
    new_report = _valid_goal_report(
        agent_id=agent_id,
        calibration_gap=0.155,
        created_utc=now.isoformat(),
    )
    old_file.write_text(json.dumps({"reports": {"spec": old_report}}), encoding="utf-8")
    new_file.write_text(json.dumps({"reports": {"spec": new_report}}), encoding="utf-8")
    goal, reason = ab._goal_from_benchmark_evidence(tmp_path)
    assert "abs_calibration_gap=0.1550" in goal
    assert "v2" not in reason or "abs_calibration_gap=0.1550" in reason

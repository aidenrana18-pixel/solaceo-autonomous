"""Offline tests for specialist report validation and sequential coordination."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from solaceo_autonomous import specialist_team
from solaceo_autonomous.grounded_memory import GroundedMemoryError
from solaceo_autonomous.research_planner import PlannerError


def _report(
    role: str,
    claims: list[Any] | None = None,
    *,
    blockers: list[str] | None = None,
    confidence: float = 0.9,
) -> specialist_team.SpecialistReport:
    return specialist_team.SpecialistReport(
        role=role,
        summary=f"{role} summary",
        claims=claims or [],
        proposed_action=None,
        blockers=blockers or [],
        confidence=confidence,
    )


def _validated(
    role: str,
    claims: list[dict[str, str]] | None = None,
    *,
    blockers: list[str] | None = None,
    confidence: float = 0.9,
) -> dict[str, Any]:
    return {
        "role": role,
        "summary": f"{role} summary",
        "verified_claims": claims or [],
        "ungrounded_claims": [],
        "proposed_action": None,
        "blockers": blockers or [],
        "confidence": confidence,
    }


@pytest.mark.parametrize(
    ("report", "message"),
    [
        (_report("voter"), "Unknown specialist role"),
        (_report("researcher", claims=["not a claim object"]), "claim must be a dict"),
        (_report("planner", claims=[{"claim": "missing topic"}]), "topic_key and claim"),
        (_report("critic", confidence=True), "confidence must be in"),
        (_report("implementer", confidence=1.01), "confidence must be in"),
    ],
)
def test_specialist_report_rejects_invalid_roles_schema_and_confidence(
    report: specialist_team.SpecialistReport, message: str
) -> None:
    with pytest.raises(specialist_team.SpecialistError, match=message):
        specialist_team.validate_specialist_report(report, allowed_citations={"run-1"})


def test_specialist_report_quarantines_unapproved_citations() -> None:
    report = _report("researcher", claims=[
        {"topic_key": "metric/accuracy", "claim": "Accuracy is 0.9", "citation": "run-1"},
        {"topic_key": "metric/private", "claim": "Private claim", "citation": "unknown-source"},
    ])

    validated = specialist_team.validate_specialist_report(
        report, allowed_citations={"run-1"}
    )

    assert validated["verified_claims"] == [
        {"topic_key": "metric/accuracy", "claim": "Accuracy is 0.9", "citation": "run-1"}
    ]
    assert validated["ungrounded_claims"] == [
        {"topic_key": "metric/private", "claim": "Private claim", "citation": "unknown-source"}
    ]


def test_reconcile_reports_records_agreement_and_escalates_conflicts_and_critic_blockers() -> None:
    claim_a = {"topic_key": "evidence/rate", "claim": "Rate is 0.9", "citation": "run-a"}
    claim_b = {"topic_key": "evidence/rate", "claim": "Rate is 0.7", "citation": "run-b"}
    agreement = specialist_team.reconcile_reports([
        _validated("researcher", [claim_a]),
        _validated("planner", [dict(claim_a, citation="run-c")]),
    ])
    assert agreement["status"] == "reconciled"
    assert agreement["agreed_claims"]["evidence/rate"]["claim"] == "Rate is 0.9"
    assert agreement["conflicts"] == []

    conflict = specialist_team.reconcile_reports([
        _validated("researcher", [claim_a]),
        _validated("planner", [claim_b]),
    ])
    assert conflict["status"] == "conflict_escalated"
    assert conflict["agreed_claims"] == {}
    assert conflict["conflicts"][0]["topic_key"] == "evidence/rate"
    assert {entry["claim"] for entry in conflict["conflicts"][0]["claims"]} == {
        "Rate is 0.9", "Rate is 0.7"
    }

    blocked = specialist_team.reconcile_reports([
        _validated("researcher", [claim_a]),
        _validated("critic", blockers=["citation_needs_review"]),
    ])
    assert blocked["status"] == "conflict_escalated"
    assert blocked["critic_blockers"] == ["citation_needs_review"]
    assert blocked["all_blockers"] == ["citation_needs_review"]


def test_reconcile_ignores_optional_memory_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_write(**_kwargs: Any) -> None:
        raise GroundedMemoryError("memory store unavailable")

    monkeypatch.setattr(specialist_team.grounded_memory, "record_memory", fail_write)
    result = specialist_team.reconcile_reports(
        [_validated("researcher", [{
            "topic_key": "evidence/rate", "claim": "Rate is 0.9", "citation": "run-a"
        }])],
        memory_path=tmp_path / "memory.jsonl",
    )

    assert result["status"] == "reconciled"
    assert result["agreed_claims"]["evidence/rate"]["citation"] == "run-a"
    assert not (tmp_path / "memory.jsonl").exists()


def test_sequential_specialists_complete_in_role_order(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(role: str):
        def run(_context: dict[str, Any]) -> specialist_team.SpecialistReport:
            calls.append(role)
            return _report(role, [{
                "topic_key": "evidence/rate", "claim": "Rate is 0.9", "citation": "run-a"
            }])
        return run

    result = specialist_team.run_sequential_specialists(
        "roles-success-001",
        "Reconcile one measured rate",
        {"critic": handler("critic"), "researcher": handler("researcher")},
        allowed_citations={"run-a"},
        state_dir=tmp_path / "tasks",
    )

    assert calls == ["researcher", "critic"]
    assert result["status"] == "reconciled"
    assert [report["role"] for report in result["reports"]] == ["researcher", "critic"]
    assert result["reconciliation"]["agreed_claims"]["evidence/rate"]["claim"] == "Rate is 0.9"


def test_sequential_specialists_stops_and_reports_handler_failure(tmp_path: Path) -> None:
    calls: list[str] = []

    def research(_context: dict[str, Any]) -> specialist_team.SpecialistReport:
        calls.append("researcher")
        return _report("researcher")

    def planning(_context: dict[str, Any]) -> specialist_team.SpecialistReport:
        calls.append("planner")
        raise RuntimeError("planner unavailable")

    state_dir = tmp_path / "tasks"
    result = specialist_team.run_sequential_specialists(
        "roles-failure-001",
        "Stop after a role failure",
        {"researcher": research, "planner": planning},
        allowed_citations=set(),
        state_dir=state_dir,
    )

    assert calls == ["researcher", "planner"]
    assert result["status"] == "specialist_run_failed"
    assert "planner unavailable" in result["error"]
    assert result["reports"] == []


class _FakeProvider:
    def __init__(self, response: str | None = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls = 0

    def complete_json_text(
        self, _prompt: str, _schema: dict[str, Any], *, max_tokens: int = 2400
    ) -> str:
        self.calls += 1
        if self.error is not None:
            raise self.error
        assert max_tokens == 2400
        assert self.response is not None
        return self.response


def _make_agent(agent_cls: type, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "offline-test-key-long-enough-for-validation")
    monkeypatch.setenv("SOLACEO_CLAUDE_MODEL", "claude-haiku-5-5")
    monkeypatch.setattr(specialist_team, "DEFAULT_MEMORY_PATH", tmp_path / "no-default-memory.jsonl")
    return agent_cls(max_budget_usd=0.25)


@pytest.mark.parametrize(
    "agent_cls",
    [specialist_team.SpecialistBenchmarkAgent, specialist_team.UnifiedAdaptiveAgent],
)
def test_specialist_benchmark_agents_parse_valid_action_json(
    agent_cls: type, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    response = json.dumps({
        "tool": "inspect_record",
        "arguments_json": json.dumps({"record_id": "rec-a"}),
        "critic_check": "The selected record is available.",
    })
    agent = _make_agent(agent_cls, monkeypatch, tmp_path)
    provider = _FakeProvider(response=response)
    agent._provider = provider
    observation = {"dimension": "reasoning", "tools": [{"name": "inspect_record"}, {"name": "finish"}]}

    try:
        action = agent.act(observation, [])
    finally:
        temp_dir = getattr(agent, "_tmp_dir", None)
        if temp_dir is not None:
            temp_dir.cleanup()

    assert action == {"tool": "inspect_record", "arguments": {"record_id": "rec-a"}}
    assert provider.calls == 1


@pytest.mark.parametrize(
    "agent_cls",
    [specialist_team.SpecialistBenchmarkAgent, specialist_team.UnifiedAdaptiveAgent],
)
def test_specialist_benchmark_agents_return_safe_fallback_for_malformed_json(
    agent_cls: type, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    agent = _make_agent(agent_cls, monkeypatch, tmp_path)
    agent._provider = _FakeProvider(response="not json")
    observation = {"tools": [{"name": "inspect_record"}, {"name": "finish"}]}

    try:
        action = agent.act(observation, [])
    finally:
        temp_dir = getattr(agent, "_tmp_dir", None)
        if temp_dir is not None:
            temp_dir.cleanup()

    assert action == {"tool": "inspect_record", "arguments": {"_malformed": True}}


@pytest.mark.parametrize(
    "agent_cls",
    [specialist_team.SpecialistBenchmarkAgent, specialist_team.UnifiedAdaptiveAgent],
)
def test_specialist_benchmark_agents_propagate_budget_stops(
    agent_cls: type, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    agent = _make_agent(agent_cls, monkeypatch, tmp_path)
    agent._provider = _FakeProvider(error=PlannerError("provider budget exhausted"))
    observation = {"tools": [{"name": "inspect_record"}]}

    try:
        with pytest.raises(PlannerError, match="budget exhausted"):
            agent.act(observation, [])
    finally:
        temp_dir = getattr(agent, "_tmp_dir", None)
        if temp_dir is not None:
            temp_dir.cleanup()

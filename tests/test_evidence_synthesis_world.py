"""Focused tests for typed evidence-backed Help & Reasoning tasks."""
from __future__ import annotations

import copy

import pytest

from solaceo_autonomous.general_benchmark import BENCHMARK_DIR, load_suite
from solaceo_autonomous.general_benchmark_worlds import WorldError, build_world


SUITE = BENCHMARK_DIR / "general_suite_evidence_dev_v1.json"


def _task(task_id: str) -> dict:
    suite, _, _ = load_suite(SUITE)
    return next(task for task in suite["tasks"] if task["task_id"] == task_id)


def _call(world, tool: str, arguments: dict) -> dict:
    return world.call({"tool": tool, "arguments": arguments})


def test_evidence_synthesis_scores_answer_citations_and_unknowns():
    world = build_world(_task("evi-dev-001"))
    _call(world, "list_sources", {})
    for source_id in ("release-current", "cost-note"):
        _call(world, "inspect_source", {"source_id": source_id})

    result = _call(world, "submit_response", {
        "mode": "answer",
        "claims": [
            {"topic": "service_version", "value": "v3.2", "source_ids": ["release-current"]},
            {"topic": "supported_regions", "value": "eu-west,us-east", "source_ids": ["release-current"]},
        ],
        "unknown_topics": ["monthly_cost"],
        "evidence_source_ids": ["cost-note"],
        "reason_code": "none",
        "confidence": 0.95,
    })
    ev = world.evaluate()
    assert result["ok"] and ev["success"]
    assert ev["answer_correct"] and ev["citation_correct"] and ev["unknown_correct"]
    assert ev["clarification_correct"] and ev["decision_correct"]
    assert "development_diagnostics" not in ev


def test_clarification_reply_can_be_cited_and_used_in_answer():
    world = build_world(_task("evi-dev-002"))
    _call(world, "list_sources", {})
    for source_id in ("latency-table", "residency-rule"):
        _call(world, "inspect_source", {"source_id": source_id})
    reply = _call(world, "ask_clarification", {"field": "data_residency"})
    assert reply == {"ok": True, "source_id": "user_reply", "field": "data_residency", "answer": "EU-only"}

    _call(world, "submit_response", {
        "mode": "answer",
        "claims": [{"topic": "deployment_region", "value": "eu-west",
                    "source_ids": ["latency-table", "residency-rule", "user_reply"]}],
        "unknown_topics": [],
        "evidence_source_ids": [],
        "reason_code": "none",
        "confidence": 0.9,
    })
    ev = world.evaluate()
    assert ev["success"] and ev["clarification_correct"] and ev["citation_correct"]


def test_conflicting_sources_support_a_grounded_abstention():
    world = build_world(_task("evi-dev-003"))
    _call(world, "list_sources", {})
    for source_id in ("policy-a", "policy-b"):
        _call(world, "inspect_source", {"source_id": source_id})
    _call(world, "submit_response", {
        "mode": "abstain",
        "claims": [],
        "unknown_topics": ["retention_days"],
        "evidence_source_ids": ["policy-a", "policy-b"],
        "reason_code": "conflicting_sources",
        "confidence": 0.8,
    })
    ev = world.evaluate()
    assert ev["success"] and ev["decision_correct"] and ev["unknown_correct"]


def test_uninspected_or_unsupported_citations_fail_with_dev_diagnostics():
    world = build_world(_task("evi-dev-005"))
    _call(world, "list_sources", {})
    _call(world, "inspect_source", {"source_id": "incident-note"})
    _call(world, "submit_response", {
        "mode": "answer",
        "claims": [{"topic": "uptime_percent", "value": 99.9, "source_ids": ["uptime-report"]}],
        "unknown_topics": ["accepted_incident_count"],
        "evidence_source_ids": ["incident-note"],
        "reason_code": "none",
        "confidence": 0.9,
    })
    ev = world.evaluate()
    assert not ev["success"] and ev["answer_correct"] and not ev["citation_correct"]
    diagnostics = ev["development_diagnostics"]
    assert diagnostics["uninspected_citation_count"] == 1
    assert diagnostics["unsupported_citation_count"] == 0
    assert all(isinstance(value, (int, bool, list)) for value in diagnostics.values())


def test_only_one_clarification_is_allowed():
    world = build_world(_task("evi-dev-002"))
    _call(world, "ask_clarification", {"field": "wrong_field"})
    second = _call(world, "ask_clarification", {"field": "data_residency"})
    assert second["ok"] is False and second["error"] == "clarification_limit_exceeded"


def test_held_back_world_does_not_emit_development_diagnostics():
    task = copy.deepcopy(_task("evi-dev-001"))
    task["split"] = "held_back"
    world = build_world(task)
    _call(world, "submit_response", {
        "mode": "answer", "claims": [], "unknown_topics": [], "evidence_source_ids": [],
        "reason_code": "none", "confidence": 0.95,
    })
    ev = world.evaluate()
    assert not ev["success"]
    assert "development_diagnostics" not in ev


def test_invalid_evidence_spec_is_rejected():
    task = copy.deepcopy(_task("evi-dev-001"))
    task["spec"]["sources"][0]["published"] = "not-a-date"
    with pytest.raises(WorldError, match="ISO date"):
        build_world(task)


def test_unknown_topics_require_a_complete_source_mapping():
    task = copy.deepcopy(_task("evi-dev-001"))
    task["spec"]["expected_unknown_sources"] = {}
    with pytest.raises(WorldError, match="each expected unknown topic"):
        build_world(task)


def test_malformed_unhashable_response_mode_returns_invalid_call():
    world = build_world(_task("evi-dev-001"))
    result = _call(world, "submit_response", {
        "mode": ["answer"], "claims": [], "unknown_topics": [],
        "evidence_source_ids": [], "reason_code": "none", "confidence": 0.8,
    })
    assert result == {"ok": False, "error": "invalid_response_mode_or_reason", "retryable": False}

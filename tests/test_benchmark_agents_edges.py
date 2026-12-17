"""Model-backed benchmark agents with a stubbed provider: parsing, budget errors and memory ingest."""
from __future__ import annotations

import json

import pytest

from solaceo_autonomous import general_benchmark_agents as ga
from solaceo_autonomous.grounded_memory import retrieve_memories
from solaceo_autonomous.research_planner import PlannerError

OBS = {"dimension": "tool_use", "tools": [{"name": "inspect_stock"}, {"name": "finish"}]}


class _Provider:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.prompts = reply, error, []

    def complete_json_text(self, prompt, schema, max_tokens=2400):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.reply


@pytest.fixture(params=[ga.ClaudeBenchmarkAgent, ga.MemoryPlanClaudeAgent])
def agent(request, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-dummy-key-000000")
    return request.param(max_budget_usd=0.1)


def test_agents_parse_or_fall_back(agent) -> None:
    agent._provider = _Provider(json.dumps({"tool": "finish", "arguments_json": json.dumps({"confidence": 0.9})}))
    assert agent.act(OBS, []) == {"tool": "finish", "arguments": {"confidence": 0.9}}
    agent._provider = _Provider(json.dumps({"tool": "finish", "arguments_json": "[1]"}))
    assert agent.act(OBS, []) == {"tool": "finish", "arguments": {}}
    agent._provider = _Provider("not json")
    assert agent.act(OBS, []) == {"tool": "inspect_stock", "arguments": {"_malformed": True}}
    agent._provider = _Provider(error=PlannerError("provider budget exhausted"))
    with pytest.raises(PlannerError, match="budget"):
        agent.act(OBS, [])


def test_budget_report_comes_from_the_provider(agent) -> None:
    report = agent.budget_report()
    assert isinstance(report, dict) and report


def test_memory_agent_ingests_each_observation_kind(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-dummy-key-000000")
    agent = ga.MemoryPlanClaudeAgent(max_budget_usd=0.1)
    agent._reset_episode_memory()
    agent._ingest_observation({"last_result": "text"})
    for last in (
        {"ok": True, "memo": {"kind": "budget_update", "value": 40, "memo_id": "m1"}},
        {"ok": True, "clue_id": "C1", "text": "red is left of blue"},
        {"ok": True, "record_id": "R1", "content": "supplier moved"},
        {"ok": True, "stock": 1, "budget": 10, "order_limit": 5},
        {"ok": True, "path": "a.py"},
        {"ok": True, "passed": True, "runs_remaining": 2},
        {"ok": False, "error": "x"},
    ):
        agent._ingest_observation({"last_result": last})
    topics = {e["topic_key"] for e in retrieve_memories("", limit=50, memory_path=agent._mem_path)["entries"]}
    assert {"memo/budget_update/40", "clue/c1", "record/r1", "world/inventory"} <= topics
    assert agent._checks_used == 1 and agent._last_checks_passed is True and agent._edited_since_check is False
    agent._mem_path = None
    agent._ingest_observation({"last_result": {"ok": True, "clue_id": "C2", "text": "ignored"}})


def test_source_response_rejects_bad_citations() -> None:
    with pytest.raises(ValueError, match="Invalid evidence arguments"):
        ga._source_response({"tool": "submit_response", "arguments_json": "[1]"}, set(), False)
    with pytest.raises(ValueError, match="Invalid clarification"):
        ga._source_response({"tool": "ask_clarification", "field": ""}, set(), True)
    with pytest.raises(ValueError, match="Invalid claims"):
        ga._source_response({"tool": "submit_response", "claims": "x", "evidence_source_ids": []}, set(), False)
    uninspected = {"tool": "submit_response", "claims": [{"topic": "t", "source_ids": ["s9"]}],
                   "evidence_source_ids": [], "unknown_topics": []}
    with pytest.raises(ValueError, match="Uninspected"):
        ga._source_response(uninspected, {"s1"}, False)
    missing = {"tool": "submit_response", "claims": [{"topic": "t", "source_ids": []}],
               "evidence_source_ids": [], "unknown_topics": []}
    with pytest.raises(ValueError, match="Missing claim citations"):
        ga._source_response(missing, {"s1"}, False)

"""Observation-only evidence decisions with synthetic catalogs and scripted model reports."""
from __future__ import annotations

import json

import pytest

from solaceo_autonomous import general_benchmark_agents as agents
from solaceo_autonomous import specialist_team
from solaceo_autonomous.general_benchmark import run_episode
from solaceo_autonomous.research_planner import PlannerError


class Provider:
    def __init__(self):
        self.messages = []
        self.replies = []

    def complete_json_text(self, prompt, schema, *, max_tokens):
        self.messages.append((prompt, schema))
        assert max_tokens == 2400
        assert self.replies, "unexpected provider call"
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return json.dumps(reply)


@pytest.fixture(params=[agents.MemoryPlanClaudeAgent, specialist_team.UnifiedAdaptiveAgent])
def agent(request, tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "offline-fixture-no-real-key")
    for module in (agents, specialist_team):
        monkeypatch.setattr(module, "DEFAULT_MEMORY_PATH", tmp_path / "skills.jsonl")
    instance = request.param(max_budget_usd=0.25)
    instance._provider = Provider()
    yield instance
    if instance._tmp_dir is not None:
        instance._tmp_dir.cleanup()


def _review(roles, *, decision="unique", viable=None):
    return {
        "decision": decision, "confidence": 0.97,
        "viable_candidates": ["oak"] if viable is None else viable,
        "records": [{"id": key, "role": role} for key, role in roles.items()],
    }


def test_long_history_uses_inspected_support_exclusions_and_supersessions(agent):
    records = {
        "Code-A": ("Current charter excludes pine.", "exclusion"),
        **{f"old_{i}": (f"Archive entry number {i}.", "historical") for i in range(10)},
        "z": ("The operations board approved oak.", "support"),
        "correction": ("The earlier exception for pine is withdrawn.", "supersession"),
        "travel": ("The canteen is upstairs.", "irrelevant"),
    }
    provider = agent._provider
    provider.replies.append(_review({key: role for key, (_, role) in records.items()}))
    task = {
        "task_id": "record-review-1", "split": "development", "dimension": "reasoning",
        "world_type": "ambiguous_spec", "family": "local", "generator_id": "offline",
        "prompt": "Pick the single approved name or abstain.",
        "spec": {
            "candidates": ["oak", "pine"], "expected_choice": "oak", "expected_outcome": "unique",
            "required_record_ids": ["Code-A", "z", "correction"],
            "records": [{"record_id": key, "content": content} for key, (content, _) in records.items()],
        },
    }
    episode = run_episode(task, agent)
    assert episode["success"] and episode["tool_calls"] == len(records) + 2
    assert len(provider.messages) == 1
    prompt, schema = provider.messages[0]
    assert "Current charter" in prompt and "Code-A" in prompt and "correction" in prompt
    assert "expected_choice" not in prompt and "required_record_ids" not in prompt
    assert schema["properties"]["viable_candidates"]["items"]["enum"] == ["oak", "pine"]
    directly = agents._record_decision(
        _review({key: role for key, (_, role) in records.items()}), list(records), ["oak", "pine"]
    )
    assert directly["arguments"]["cited_record_ids"] == ["Code-A", "z", "correction"]


@pytest.mark.parametrize(("roles", "viable", "reason"), [
    ({"A": "support", "B": "unresolved_conflict"}, ["oak"], "conflicting_records"),
    ({"A": "support", "B": "missing_constraint"}, ["oak"], "underspecified"),
    ({"A": "support", "B": "support"}, ["oak", "pine"], "underspecified"),
    ({"A": "historical", "B": "irrelevant"}, ["oak"], "underspecified"),
])
def test_inconsistent_unique_choice_does_not_inherit_overconfidence(roles, viable, reason):
    action = agents._record_decision(_review(roles, viable=viable), list(roles), ["oak", "pine"])
    assert action["tool"] == "abstain_and_clarify"
    assert action["arguments"]["reason"] == reason and action["arguments"]["confidence"] <= 0.5


def test_explicit_abstention_preserved_and_incomplete_or_fabricated_roles_refused():
    review = _review({"A": "support", "B": "missing_constraint"}, decision="underspecified")
    result = agents._record_decision(review, ["A", "B"], ["oak"])
    assert result["arguments"] == {"reason": "underspecified", "record_ids": ["A", "B"], "confidence": 0.97}
    for ids in (["A", "B", "C"], ["A"], ["A", "C"]):
        with pytest.raises(ValueError):
            agents._record_decision(review, ids, ["oak"])
    with pytest.raises(ValueError):
        agents._record_decision(review, ["A", "B"], ["pine"])


def _event(tool, args, **result):
    return {"action": {"tool": tool, "arguments": args}, "result": result}


def test_invalid_inspection_is_not_proof_and_budget_stops_propagate(agent):
    obs = {"tools": [{"name": tool} for tool in (
        "list_records", "inspect_record", "submit_decision", "abstain_and_clarify",
    )]}
    history = [
        _event("list_records", {}, ok=True, record_ids=["A"], candidates=["oak"]),
        _event("inspect_record", {"record_id": "A"}, ok=False, record_id="A", content="bad"),
        _event("inspect_record", {"record_id": "B"}, ok=True, record_id="A", content="bad"),
    ]
    assert agent.act(obs, history) == {"tool": "inspect_record", "arguments": {"record_id": "A"}}
    history.append(_event("inspect_record", {"record_id": "A"}, ok=True, record_id="A", content="good"))
    agent._provider.replies.append(PlannerError("provider budget exhausted"))
    with pytest.raises(PlannerError, match="budget"):
        agent.act(obs, history)
    assert len(agent._provider.messages) == 1


def test_claim_citations_require_inspection_or_successful_clarification(agent):
    obs = {"tools": [{"name": tool} for tool in (
        "list_sources", "inspect_source", "ask_clarification", "submit_response",
    )]}
    history = [
        _event("list_sources", {}, ok=True, source_ids=["guide"]),
        _event("inspect_source", {"source_id": "guide"}, ok=True, source_id="guide",
               published="2026-08-21", authority=4, content="Route to the nearest office."),
    ]
    args = {
        "mode": "answer", "claims": [{"topic": "office", "value": "north", "source_ids": ["guide", "user_reply"]}],
        "evidence_source_ids": [], "unknown_topics": [], "reason_code": "none", "confidence": 0.8,
    }
    reply = {"tool": "submit_response", "arguments_json": json.dumps(args)}
    agent._provider.replies.extend([
        {"tool": "ask_clarification", "arguments_json": json.dumps({"field": "area"})}, reply, reply,
    ])
    assert agent.act(obs, history) == {"tool": "ask_clarification", "arguments": {"field": "area"}}
    unresolved = _event("ask_clarification", {"field": "area"}, ok=True, field="area", answer=None)
    assert agent.act(obs, [*history, unresolved])["arguments"] == {"_malformed": True}
    resolved = _event("ask_clarification", {"field": "area"}, ok=True, field="area",
                      answer="north", source_id="user_reply")
    assert agent.act(obs, [*history, resolved]) == {"tool": "submit_response", "arguments": args}
    prompt, schema = agent._provider.messages[-1]
    assert schema["properties"]["tool"]["enum"] == ["submit_response"]
    assert "2026-08-21" in prompt and "north" in prompt
    args["evidence_source_ids"] = ["uninspected"]
    with pytest.raises(ValueError):
        agents._source_response({"tool": "submit_response", "arguments_json": json.dumps(args)},
                                {"user_reply", "guide"}, False)


def test_unknown_placeholder_does_not_require_a_fabricated_claim_citation():
    reply = {"tool": "submit_response", "claims": [
        {"topic": "price", "value": None, "source_ids": []},
        {"topic": "city", "value": "Perth", "source_ids": ["notice"]}],
        "unknown_topics": ["price"], "evidence_source_ids": ["notice"]}
    decision = agents._source_response(reply, {"notice"}, False)
    assert decision["arguments"]["claims"] == [reply["claims"][1]]
    assert decision["arguments"]["unknown_topics"] == ["price"]
    with pytest.raises(ValueError, match="Missing claim"):
        agents._source_response({**reply, "unknown_topics": []}, {"notice"}, False)


def test_malformed_responses_have_a_bounded_stop(agent):
    obs = {"tools": [{"name": name} for name in ["list_sources", "inspect_source", "submit_response"]]}
    history = [_event("list_sources", {}, ok=True, source_ids=["one"]),
               _event("inspect_source", {"source_id": "one"}, ok=True, source_id="one", content="Data")]
    agent._provider.replies.extend([{}, {}])
    for _ in range(2):
        action = agent.act(obs, history)
        history.append({"action": action, "result": {"ok": False}})
    assert agent.act(obs, history)["arguments"]["mode"] == "abstain"
    assert len(agent._provider.messages) == 2

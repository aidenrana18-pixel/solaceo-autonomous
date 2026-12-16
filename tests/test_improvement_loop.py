"""Offline contracts for the bounded self-improvement coordinator."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from solaceo_autonomous import improvement_loop as loop


GOAL = "Improve evidence retrieval on development tasks."
RAW_OUTPUT = "sensitive output from the candidate process"


def _rejected(digit="a"):
    return {
        "status": "candidate_rejected",
        "result": {
            "status": "candidate_rejected",
            "patch_sha256": digit * 64,
            "validation": {
                "status": "failed",
                "checks": [
                    {"name": "compileall", "status": "passed", "details": "ok"},
                    {"name": "pytest", "status": "failed", "details": RAW_OUTPUT},
                ],
            },
        },
    }


@pytest.fixture
def harness(monkeypatch):
    def decide(*, goal=None):
        return {
            "status": "ready_to_work",
            "action": "prepare_and_validate_candidate",
            "reason": "Observed a verified development gap.",
            "goal": goal or GOAL,
            "packages": [],
        }

    provider = SimpleNamespace(provider_id="offline")
    state = SimpleNamespace(
        decide=Mock(side_effect=decide),
        configure=Mock(return_value=provider),
        execute=Mock(side_effect=AssertionError("Unexpected cycle")),
        stopped=False,
        provider=provider,
    )
    monkeypatch.setattr(loop, "kill_switch_engaged", lambda: state.stopped)
    monkeypatch.setattr(loop, "configured_provider", state.configure)
    monkeypatch.setattr(loop.brain, "build_decision", state.decide)
    monkeypatch.setattr(loop.brain, "execute_one_cycle", state.execute)
    return state


@pytest.mark.parametrize("limit", [False, True, 0, -1, 4, 1.0, "2", None])
def test_cycle_limit_rejected_before_work(harness, limit):
    with pytest.raises(ValueError):
        loop.run_loop(max_cycles=limit)
    harness.configure.assert_not_called()
    harness.execute.assert_not_called()


@pytest.mark.parametrize("status", [
    "owner_review_required", "owner_review_required_package_stale", "blocked_incomplete_system",
])
def test_blocked_decision_prevents_dispatch(harness, status):
    harness.decide.side_effect = [{"status": status, "goal": None, "action": "review_candidate_package"}]
    result = loop.run_loop()
    harness.execute.assert_not_called()
    assert result["cycles"] == []
    assert result["stop_reason"]


def test_kill_switch_prevents_dispatch(harness):
    harness.stopped = True
    result = loop.run_loop()
    harness.execute.assert_not_called()
    assert result["cycles"] == []
    assert result["stop_reason"]


def test_switch_engaged_by_first_cycle_stops_replanning(harness):
    def stop_after_work(*args, **kwargs):
        harness.stopped = True
        return _rejected()

    harness.execute.side_effect = stop_after_work
    result = loop.run_loop(max_cycles=3)
    assert harness.execute.call_count == len(result["cycles"]) == 1
    assert result["stop_reason"]


@pytest.mark.parametrize("status", ["work_failed", "awaiting_owner_approval"])
def test_terminal_cycle_never_generates_another_candidate(harness, status):
    harness.execute.side_effect = [{"status": status, "result": {"status": status}}]
    result = loop.run_loop(goal=GOAL, max_cycles=3)
    assert harness.execute.call_count == len(result["cycles"]) == 1
    assert result["status"] == status
    assert result["stop_reason"]


def test_retry_reuses_provider_and_carries_only_structured_feedback(harness):
    harness.execute.side_effect = [_rejected(), {"status": "awaiting_owner_approval"}]
    result = loop.run_loop(goal=GOAL, provider_choice="claude")
    assert result["status"] == "awaiting_owner_approval"
    assert len(result["cycles"]) == harness.decide.call_count == 2
    harness.configure.assert_called_once_with("claude")
    first, second = harness.execute.call_args_list
    assert first.kwargs["provider"] is second.kwargs["provider"] is harness.provider
    assert first.args[0]["goal"] == GOAL
    next_goal = second.args[0]["goal"]
    assert GOAL in next_goal and "pytest" in next_goal
    assert RAW_OUTPUT not in next_goal


def test_pending_review_arriving_between_cycles_takes_priority(harness):
    harness.decide.side_effect = [
        {"status": "ready_to_work", "goal": GOAL, "action": "prepare_and_validate_candidate"},
        {"status": "owner_review_required", "goal": None, "action": "review_candidate_package"},
    ]
    harness.execute.side_effect = [_rejected()]
    result = loop.run_loop(max_cycles=3)
    assert harness.decide.call_count == 2
    assert harness.execute.call_count == len(result["cycles"]) == 1
    assert result["stop_reason"]


def test_same_rejected_patch_stops_before_third_attempt(harness):
    harness.execute.side_effect = [_rejected(), _rejected()]
    result = loop.run_loop(max_cycles=3)
    assert harness.execute.call_count == len(result["cycles"]) == 2
    assert result["stop_reason"]


@pytest.mark.parametrize("missing", ["patch_sha256", "validation"])
def test_rejection_with_incomplete_evidence_cannot_trigger_retry(harness, missing):
    rejection = _rejected()
    del rejection["result"][missing]
    harness.execute.side_effect = [rejection]
    result = loop.run_loop(max_cycles=3)
    assert harness.execute.call_count == len(result["cycles"]) == 1
    assert result["stop_reason"]


@pytest.mark.parametrize("limit", [1, 2, 3])
def test_distinct_rejections_stop_at_configured_limit(harness, limit):
    harness.execute.side_effect = [_rejected(digit) for digit in "abc"]
    result = loop.run_loop(max_cycles=limit)
    assert harness.execute.call_count == len(result["cycles"]) == limit
    assert result["stop_reason"]
    harness.configure.assert_called_once_with("auto")

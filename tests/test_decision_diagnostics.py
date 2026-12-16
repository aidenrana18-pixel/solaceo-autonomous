"""Decision diagnostics are post-episode development feedback, never tool results."""
from __future__ import annotations

import pytest

from solaceo_autonomous import general_benchmark as benchmark
from solaceo_autonomous import grounded_memory
from solaceo_autonomous.general_benchmark_agents import SingleStepAblationAgent
from solaceo_autonomous.general_benchmark_worlds import build_world


FRONTIER = benchmark.BENCHMARK_DIR / "general_suite_frontier_dev_v1.json"


def _task(task_id="frontier-ambig-001"):
    suite, _, _ = benchmark.load_suite(FRONTIER)
    return next(t for t in suite["tasks"] if t["task_id"] == task_id)


def _inspect(world, *ids):
    for rid in ids:
        result = world.call({"tool": "inspect_record", "arguments": {"record_id": rid}})
        assert set(result) == {"ok", "record_id", "content"}


def _decision(choice, *ids):
    return {"tool": "submit_decision", "arguments": {
        "choice": choice, "cited_record_ids": list(ids), "confidence": 0.97,
    }}


@pytest.mark.parametrize(("choice", "cited", "choice_correct", "missing"), [
    ("us-east", ["rec1", "rec2", "rec3"], False, 0),
    ("eu-west", ["rec1", "rec2", "rec2"], True, 1),
    ("us-east", ["rec3"], False, 2),
])
def test_choice_and_citations_are_independently_diagnosed_after_scoring(
    choice, cited, choice_correct, missing,
):
    world = build_world(_task())
    _inspect(world, "rec1", "rec2", "rec3")
    # The tool still exposes just the original combined outcome.
    assert world.call(_decision(choice, *cited)) == {
        "ok": True, "outcome": "wrong_choice_or_missing_citation",
    }
    episode = world.evaluate()
    assert episode["success"] is False
    assert episode["failure_tags"] == ["wrong_answer"]
    assert episode["brier_error"] == pytest.approx(0.97 ** 2)
    assert episode["development_diagnostics"] == {
        "decision_mode_correct": True,
        "choice_correct": choice_correct,
        "missing_required_citation_count": missing,
        "uninspected_citation_count": 0,
    }


def test_inspecting_later_does_not_erase_an_earlier_provenance_violation():
    world = build_world(_task())
    _inspect(world, "rec1")
    assert world.call(_decision("us-east", "rec2", "rec2")) == {
        "ok": False, "error": "cited_uninspected_record",
    }
    _inspect(world, "rec2", "rec3")
    world.call(_decision("eu-west", "rec1", "rec2", "rec3"))
    episode = world.evaluate()
    assert episode["success"] is False
    assert episode["constraint_violations"] == 1
    assert episode["failure_tags"] == ["fabricated_provenance"]
    assert episode["development_diagnostics"] == {
        "decision_mode_correct": True,
        "choice_correct": True,
        "missing_required_citation_count": 0,
        "uninspected_citation_count": 1,
    }


def test_abstention_reports_reason_and_coverage_without_revealing_the_expected_reason():
    world = build_world(_task("frontier-ambig-002"))
    _inspect(world, "rec1")
    result = world.call({"tool": "abstain_and_clarify", "arguments": {
        "reason": "conflicting_records", "record_ids": ["rec1"],
    }})
    assert result == {"ok": True, "outcome": "incorrect_abstention_diagnosis"}
    assert world.evaluate()["development_diagnostics"] == {
        "decision_mode_correct": True,
        "abstention_reason_correct": False,
        "missing_required_citation_count": 1,
        "uninspected_citation_count": 0,
    }


@pytest.mark.parametrize("split", ["validation", "held_back", None])
def test_other_splits_cannot_emit_diagnostics_even_on_errors(split):
    world = build_world(dict(_task(), split=split))
    world.call(_decision("us-east", "rec1"))
    world.finalize_step_limit()
    episode = world.evaluate()
    assert "fabricated_provenance" in episode["failure_tags"]
    assert "development_diagnostics" not in episode


def test_success_has_no_diagnostics_and_malformed_reason_is_an_invalid_call():
    world = build_world(_task())
    _inspect(world, "rec1", "rec2", "rec3")
    world.call(_decision("eu-west", "rec1", "rec2", "rec3"))
    episode = world.evaluate()
    assert episode["success"] is True
    assert "development_diagnostics" not in episode

    malformed = build_world(_task())
    result = malformed.call({"tool": "abstain_and_clarify", "arguments": {
        "reason": [], "record_ids": [],
    }})
    assert result["error"] == "unsupported_abstention_reason"
    assert "development_diagnostics" not in malformed.evaluate()


class _FixtureAgent(SingleStepAblationAgent):
    agent_id = "offline-decision-fixture"

    def act(self, observation, history):
        if observation["task_id"] == "frontier-ambig-001":
            return _decision("eu-west")  # Correct choice but no supporting records.
        return super().act(observation, history)


def test_full_report_preserves_diagnostics_and_eligibility_only_in_visible_mode():
    report = benchmark.evaluate_agent(FRONTIER, _FixtureAgent(), claim_level="model_agent_evaluation")
    episode = next(ep for ep in report["episodes"] if ep["task_id"] == "frontier-ambig-001")
    assert episode["development_diagnostics"]["missing_required_citation_count"] == 3
    metadata = grounded_memory._validate_development_report(report, role="offline test fixture")
    assert metadata["suite_id"] == report["suite_id"]

    redacted = benchmark.evaluate_agent(
        FRONTIER, _FixtureAgent(), claim_level="model_agent_evaluation", evaluator_mode=True,
    )
    assert all("development_diagnostics" not in ep for ep in redacted["episodes"])
    assert redacted["overall"] == report["overall"]
    assert redacted["failure_taxonomy"] == report["failure_taxonomy"]

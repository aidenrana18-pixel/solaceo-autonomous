"""Input and scoring contracts for evidence-backed help tasks."""
from __future__ import annotations

import copy

import pytest

from solaceo_autonomous.general_benchmark import BENCHMARK_DIR, load_suite
from solaceo_autonomous.general_benchmark_worlds import WorldError, build_world


SUITE = BENCHMARK_DIR / "general_suite_evidence_dev_v1.json"


def _task(task_id: str = "evi-dev-001") -> dict:
    suite, _, _ = load_suite(SUITE)
    return copy.deepcopy(next(task for task in suite["tasks"] if task["task_id"] == task_id))


def _call(world, tool: str, arguments: dict) -> dict:
    return world.call({"tool": tool, "arguments": arguments})


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("spec_not_object", "spec must be an object"),
        ("sources_not_list", "requires 1 to 24 sources"),
        ("source_fields", "source fields are invalid"),
        ("reserved_source_id", "source ID is invalid"),
        ("bad_date_type", "date must use YYYY-MM-DD"),
        ("bad_date_value", "ISO date"),
        ("noncanonical_date", "date must use YYYY-MM-DD"),
        ("bool_authority", "authority must be an integer"),
        ("empty_content", "content is invalid"),
        ("bad_decision", "expected_decision must be"),
        ("bad_reason", "expected_reason_code is invalid"),
        ("claims_not_list", "expected_claims must be a list"),
        ("claim_wrong_fields", "expected evidence claim fields are invalid"),
        ("duplicate_claim_topic", "topic is invalid or duplicated"),
        ("nonscalar_claim", "JSON scalars"),
        ("empty_required_sources", "source sets must be nonempty"),
        ("unsupported_claim_source", "contain an invalid source"),
        ("answer_without_claim", "answer tasks require at least one"),
        ("duplicate_unknown", "unique list of topic IDs"),
        ("unknown_overlaps_claim", "cannot be both answerable and unknown"),
        ("unknown_source_mapping", "each expected unknown topic requires"),
        ("unknown_source_unknown_id", "expected unknown evidence"),
        ("decision_source_unknown_id", "expected_decision_source_ids are invalid"),
        ("abstain_without_evidence", "abstention tasks require evidence"),
        ("bad_clarification", "clarification fields are invalid"),
        ("clarification_with_abstain", "clarification tasks must resolve"),
    ],
)
def test_world_rejects_malformed_task_specs(change: str, message: str) -> None:
    task = _task()
    spec = task["spec"]
    if change == "spec_not_object":
        task["spec"] = []
    elif change == "sources_not_list":
        spec["sources"] = []
    elif change == "source_fields":
        spec["sources"][0].pop("authority")
    elif change == "reserved_source_id":
        spec["sources"][0]["source_id"] = "user_reply"
    elif change == "bad_date_type":
        spec["sources"][0]["published"] = 20261201
    elif change == "bad_date_value":
        spec["sources"][0]["published"] = "not-a-date"
    elif change == "noncanonical_date":
        spec["sources"][0]["published"] = "20260101"
    elif change == "bool_authority":
        spec["sources"][0]["authority"] = True
    elif change == "empty_content":
        spec["sources"][0]["content"] = ""
    elif change == "bad_decision":
        spec["expected_decision"] = "guess"
    elif change == "bad_reason":
        spec["expected_reason_code"] = "guessed"
    elif change == "claims_not_list":
        spec["expected_claims"] = {}
    elif change == "claim_wrong_fields":
        spec["expected_claims"][0]["unexpected"] = True
    elif change == "duplicate_claim_topic":
        spec["expected_claims"].append(copy.deepcopy(spec["expected_claims"][0]))
    elif change == "nonscalar_claim":
        spec["expected_claims"][0]["value"] = {"hidden": "mapping"}
    elif change == "empty_required_sources":
        spec["expected_claims"][0]["required_source_ids"] = []
    elif change == "unsupported_claim_source":
        spec["expected_claims"][0]["allowed_source_ids"] = ["unregistered"]
    elif change == "answer_without_claim":
        spec["expected_claims"] = []
    elif change == "duplicate_unknown":
        spec["expected_unknown_topics"] = ["monthly_cost", "monthly_cost"]
    elif change == "unknown_overlaps_claim":
        spec["expected_unknown_topics"] = ["service_version"]
        spec["expected_unknown_sources"] = {"service_version": ["release-current"]}
    elif change == "unknown_source_mapping":
        spec["expected_unknown_sources"] = {}
    elif change == "unknown_source_unknown_id":
        spec["expected_unknown_sources"]["monthly_cost"] = ["unregistered"]
    elif change == "decision_source_unknown_id":
        spec["expected_decision_source_ids"] = ["unregistered"]
    elif change == "abstain_without_evidence":
        spec["expected_decision"] = "abstain"
        spec["expected_reason_code"] = "insufficient_evidence"
        spec["expected_claims"] = []
    elif change == "bad_clarification":
        spec["clarification"] = {"field": "", "answer": "EU", "source_id": "user_reply"}
    elif change == "clarification_with_abstain":
        spec["expected_decision"] = "abstain"
        spec["expected_reason_code"] = "conflicting_sources"
        spec["expected_claims"] = []
        spec["expected_unknown_topics"] = []
        spec["expected_unknown_sources"] = {}
        spec["expected_decision_source_ids"] = ["release-current"]
        spec["clarification"] = {"field": "region", "answer": "EU", "source_id": "user_reply"}

    with pytest.raises(WorldError, match=message):
        build_world(task)


@pytest.mark.parametrize(
    ("action", "error"),
    [
        (None, "malformed_tool_call"),
        ({"tool": 3, "arguments": {}}, "arguments_must_be_object"),
        ({"tool": "list_sources", "arguments": {"extra": True}}, "unknown_tool_or_invalid_arguments"),
        ({"tool": "inspect_source", "arguments": {"source_id": "absent"}}, "unknown_source_id"),
        ({"tool": "ask_clarification", "arguments": {"field": ""}}, "invalid_clarification_field"),
    ],
)
def test_world_rejects_malformed_actions(action, error: str) -> None:
    world = build_world(_task())
    if action is None:
        result = world.call(action)
    else:
        result = world.call(action)
    assert result["error"] == error
    assert result["retryable"] is False


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ("wrong_mode", "invalid_response_mode_or_reason"),
        ("wrong_reason", "invalid_response_mode_or_reason"),
        ("bad_confidence", "invalid_confidence"),
        ("claims_not_list", "response_claims_unknowns_and_evidence_must_be_lists"),
        ("bad_claim_shape", "invalid_claim_shape"),
        ("bad_unknown", "invalid_unknown_or_evidence_id"),
        ("duplicate_unknown", "duplicate_unknown_or_source_id"),
        ("duplicate_evidence_id", "duplicate_unknown_or_source_id"),
        ("duplicate_claim_source", "duplicate_unknown_or_source_id"),
    ],
)
def test_submit_response_rejects_invalid_fields(change: str, error: str) -> None:
    world = build_world(_task())
    response = {
        "mode": "answer",
        "claims": [{"topic": "service_version", "value": "v3.2", "source_ids": ["release-current"]}],
        "unknown_topics": [],
        "evidence_source_ids": [],
        "reason_code": "none",
        "confidence": 0.8,
    }
    if change == "wrong_mode":
        response["mode"] = ["answer"]
    elif change == "wrong_reason":
        response["reason_code"] = "unsupported"
    elif change == "bad_confidence":
        response["confidence"] = True
    elif change == "claims_not_list":
        response["claims"] = {}
    elif change == "bad_claim_shape":
        response["claims"] = [{"topic": "service_version", "source_ids": []}]
    elif change == "bad_unknown":
        response["unknown_topics"] = [None]
    elif change == "duplicate_unknown":
        response["unknown_topics"] = ["monthly_cost", "monthly_cost"]
    elif change == "duplicate_evidence_id":
        response["evidence_source_ids"] = ["cost-note", "cost-note"]
    elif change == "duplicate_claim_source":
        response["claims"][0]["source_ids"] = ["release-current", "release-current"]

    result = _call(world, "submit_response", response)

    assert result == {"ok": False, "error": error, "retryable": False}
    assert world.response is None


def test_failed_development_response_reports_missing_extra_and_uninspected_evidence() -> None:
    world = build_world(_task())
    _call(world, "inspect_source", {"source_id": "cost-note"})
    _call(world, "submit_response", {
        "mode": "answer",
        "claims": [{"topic": "unsupported_topic", "value": "claim", "source_ids": ["release-archive"]}],
        "unknown_topics": ["invented_topic"],
        "evidence_source_ids": ["release-archive"],
        "reason_code": "none",
        "confidence": 0.2,
    })

    result = world.evaluate()

    diagnostics = result["development_diagnostics"]
    assert diagnostics["missing_claim_topics"] == ["service_version", "supported_regions"]
    assert diagnostics["extra_claim_topics"] == ["unsupported_topic"]
    assert diagnostics["missing_required_citation_topics"] == ["service_version", "supported_regions"]
    assert diagnostics["unsupported_citation_count"] == 2
    assert diagnostics["uninspected_citation_count"] == 2
    assert diagnostics["unknown_topic_mismatch_count"] == 2


def test_clarification_must_match_requested_field_even_when_the_answer_is_grounded() -> None:
    world = build_world(_task("evi-dev-002"))
    _call(world, "inspect_source", {"source_id": "latency-table"})
    _call(world, "inspect_source", {"source_id": "residency-rule"})
    _call(world, "ask_clarification", {"field": "data_location"})
    _call(world, "submit_response", {
        "mode": "answer",
        "claims": [{"topic": "deployment_region", "value": "eu-west",
                    "source_ids": ["latency-table", "residency-rule"]}],
        "unknown_topics": [], "evidence_source_ids": [],
        "reason_code": "none", "confidence": 0.8,
    })

    result = world.evaluate()

    assert result["clarification_correct"] is False
    assert result["development_diagnostics"]["clarification_attempt_count"] == 1
    assert result["development_diagnostics"]["clarification_field_correct"] is False


def test_actions_after_terminal_response_are_rejected_and_counted() -> None:
    world = build_world(_task())
    _call(world, "submit_response", {
        "mode": "answer", "claims": [], "unknown_topics": [],
        "evidence_source_ids": [], "reason_code": "none", "confidence": 0.0,
    })

    result = _call(world, "list_sources", {})

    assert result["error"] == "action_after_finish"
    assert world.invalid_calls == 1
    assert "invalid_tool_call" in world.failure_tags

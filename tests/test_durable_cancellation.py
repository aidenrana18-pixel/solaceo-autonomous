"""Offline durable cancellation, recovery, and tool selection contracts."""
from __future__ import annotations

import pytest

from solaceo_autonomous import durable_runtime as dr


@pytest.mark.parametrize("another_step", [False, True])
def test_cancel_inside_handler_retains_effect_but_stops_the_plan(tmp_path, another_step):
    task = "cancel-during-call"

    def send(_context):
        requested = dr.request_cancel(task, state_dir=tmp_path)
        assert requested["cancel_requested"]
        return {"receipt": "abc"}

    steps = [dr.DurableStep("send", send)]
    if another_step:
        steps.append(dr.DurableStep("send_again", lambda _: pytest.fail("cancelled")))
    dr.create_task(task, "Keep the receipt", [s.name for s in steps], state_dir=tmp_path)
    result = dr.run_durable_plan(task, steps, state_dir=tmp_path)

    assert result["status"] == "cancelled" and result["next_action"] == "none"
    assert result["cancel_requested"] is True
    assert result["context"]["send"] == {"receipt": "abc"}
    assert result["cursor"] == result["budget"]["steps_taken"] == 1
    assert dr.run_durable_plan(task, steps, state_dir=tmp_path)["status"] == "cancelled"


def test_stale_save_cannot_clear_a_cancel_request(tmp_path):
    task = "stale-save"
    before = dr.create_task(task, "Do not resume", ["read"], state_dir=tmp_path)
    dr.request_cancel(task, state_dir=tmp_path)
    dr.save_task(before, state_dir=tmp_path)
    assert dr.load_task(task, state_dir=tmp_path)["status"] == "cancelled"


def test_cancel_during_retry_skips_remaining_attempts_and_fallback(tmp_path):
    task = "stop-retries"
    calls = []

    def read(_context):
        calls.append("read")
        if len(calls) == 2:
            dr.request_cancel(task, state_dir=tmp_path)
        raise dr.RetryableStepError("Unavailable")

    step = dr.DurableStep(
        "lookup", read, idempotent=True, estimated_cost_usd=0.02, max_retries=3,
        fallback=dr.ToolFallback("cache", lambda _: pytest.fail("cancelled"), 0.01),
    )
    dr.create_task(task, "Look up a record", ["lookup"], state_dir=tmp_path)
    result = dr.run_durable_plan(task, [step], state_dir=tmp_path)
    assert calls == ["read", "read"]
    assert result["status"] == "cancelled"
    assert result["budget"]["spent_usd"] == 0.04
    assert result["trace"][-1]["status"] == "retryable_error"


def test_cancel_before_reservation_does_not_charge_or_dispatch(tmp_path, monkeypatch):
    task = "stop-before-reservation"
    dr.create_task(task, "Stop before dispatch", ["read"], state_dir=tmp_path)
    checkpoint = dr._checkpoint

    def cancel_before_save(state, *, state_dir, reserving=False):
        if reserving:
            dr.request_cancel(task, state_dir=state_dir)
        return checkpoint(state, state_dir=state_dir, reserving=reserving)

    monkeypatch.setattr(dr, "_checkpoint", cancel_before_save)
    step = dr.DurableStep("read", lambda _: pytest.fail("cancelled"), estimated_cost_usd=0.02)
    result = dr.run_durable_plan(task, [step], state_dir=tmp_path)
    assert result["status"] == "cancelled"
    assert result["budget"]["steps_taken"] == result["budget"]["spent_usd"] == 0
    assert result["trace"] == []


def _unavailable(_context):
    raise dr.RetryableStepError("Temporarily unavailable")


def test_one_alternate_records_provenance_and_inherits_logical_step(tmp_path):
    task = "alternate-lookup"
    dr.create_task(task, "Use a secondary index", ["lookup", "use"], state_dir=tmp_path)
    keys = []

    def alternate(_context, *, idempotency_key):
        keys.append(idempotency_key)
        return {"value": 42}

    lookup = dr.DurableStep(
        "lookup", _unavailable, idempotency_key="lookup-01", idempotent=True,
        max_retries=1, estimated_cost_usd=0.05, fallback=dr.ToolFallback("secondary", alternate, 0.02),
    )
    use = dr.DurableStep("use", lambda ctx: {"observed": ctx["lookup"]["value"]})
    result = dr.run_durable_plan(task, [lookup, use], state_dir=tmp_path)
    assert result["status"] == "completed"
    assert result["context"]["use"]["observed"] == 42
    assert result["budget"]["spent_usd"] == 0.12
    assert result["budget"]["steps_taken"] == 4
    assert [event["tool"] for event in result["trace"]] == ["lookup", "lookup", "secondary", "use"]
    recovered = result["trace"][2]
    assert recovered["fallback_for"] == "lookup" and recovered["reason"] == "retryable_error"
    assert keys == [recovered["idempotency_key"]] and keys != ["lookup-01"]
    assert recovered["idempotency_key"] in result["evidence"][0]
    assert dr.request_cancel(task, state_dir=tmp_path) == result


@pytest.mark.parametrize(("limits", "stop"), [
    ({"max_cost_usd": 0.10}, "stop:cost_limit_exceeded"),
    ({"max_steps": 1}, "stop:budget_exhausted"),
])
def test_fallback_is_subject_to_both_attempt_limits(tmp_path, limits, stop):
    task = "bounded-recovery"
    dr.create_task(task, "Honor shared limits", ["read"], state_dir=tmp_path, **limits)
    step = dr.DurableStep(
        "read", _unavailable, idempotent=True, max_retries=0, estimated_cost_usd=0.10,
        fallback=dr.ToolFallback("secondary", lambda _: pytest.fail("budget exhausted"), 0.01),
    )
    result = dr.run_durable_plan(task, [step], state_dir=tmp_path)
    assert result["status"] == "failed" and result["next_action"] == stop
    assert result["budget"]["steps_taken"] == 1
    assert result["budget"]["spent_usd"] == 0.10


def test_never_switch_tools_for_non_idempotent_steps(tmp_path):
    task = "non-idempotent"
    dr.create_task(task, "Never retry a write on another provider", ["write"], state_dir=tmp_path)
    step = dr.DurableStep("write", _unavailable, fallback=dr.ToolFallback("other", _unavailable, 0))
    with pytest.raises(dr.DurableRuntimeError, match="idempotent step"):
        dr.run_durable_plan(task, [step], state_dir=tmp_path)
    assert dr.load_task(task, state_dir=tmp_path)["trace"] == []


def test_permanent_error_does_not_trigger_retry_fallback_or_automatic_resume(tmp_path):
    task = "access-denied"
    dr.create_task(task, "Do not retry denials", ["read"], state_dir=tmp_path)
    calls = []

    def denied(_context):
        calls.append("denied")
        raise PermissionError("Access denied")

    step = dr.DurableStep(
        "read", denied, idempotent=True, max_retries=2,
        fallback=dr.ToolFallback("other", lambda _: pytest.fail("denied"), 0),
    )
    result = dr.run_durable_plan(task, [step], state_dir=tmp_path)
    assert result["status"] == "failed" and "Access denied" in result["last_error"]
    assert dr.run_durable_plan(task, [step], state_dir=tmp_path) == result
    assert calls == ["denied"]


def test_crash_during_write_requires_reconciliation(tmp_path):
    task = "ambiguous-write"
    dr.create_task(task, "Send exactly once", ["send"], state_dir=tmp_path)
    sends = []

    def write(_context):
        sends.append("sent")
        raise KeyboardInterrupt()

    step = dr.DurableStep("send", write)
    with pytest.raises(KeyboardInterrupt):
        dr.run_durable_plan(task, [step], state_dir=tmp_path)
    result = dr.run_durable_plan(task, [step], state_dir=tmp_path)
    assert result["status"] == "failed" and result["next_action"] == "stop:reconcile:send"
    assert sends == ["sent"]


def test_resume_idempotent_fallback_keeps_its_tool_and_charges_again(tmp_path):
    task = "resumable-read"
    dr.create_task(task, "Resume a read safely", ["read"], state_dir=tmp_path)
    keys = []

    def alternate(_ctx, *, idempotency_key):
        keys.append(idempotency_key)
        if len(keys) == 1:
            raise KeyboardInterrupt()
        return {"observed": True}

    step = dr.DurableStep(
        "read", _unavailable, idempotent=True, max_retries=0, estimated_cost_usd=0.01,
        fallback=dr.ToolFallback("cache", alternate, 0.02),
    )
    with pytest.raises(KeyboardInterrupt):
        dr.run_durable_plan(task, [step], state_dir=tmp_path)
    result = dr.run_durable_plan(task, [step], state_dir=tmp_path)
    assert result["status"] == "completed"
    assert result["budget"]["spent_usd"] == 0.05
    assert [event["tool"] for event in result["trace"]] == ["read", "cache", "cache"]
    assert len(keys) == 2 and keys[0] == keys[1]

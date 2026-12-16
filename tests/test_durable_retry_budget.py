"""Focused tests for durable retry budgets and opt-in idempotency metadata."""
from __future__ import annotations

import pytest

from solaceo_autonomous import durable_runtime as dr


def test_retry_is_blocked_before_cost_cap_is_exceeded(tmp_path):
    state_dir = tmp_path / "tasks"
    calls = 0
    received_keys: list[str] = []

    def flaky(_context, *, idempotency_key: str):
        nonlocal calls
        calls += 1
        received_keys.append(idempotency_key)
        raise dr.RetryableStepError("temporary failure")

    task_id = "task-cost-retry-001"
    step = dr.DurableStep(
        "flaky",
        flaky,
        estimated_cost_usd=0.10,
        max_retries=2,
    )
    dr.create_task(
        task_id,
        "Retry only within the configured cost cap",
        ["flaky"],
        max_steps=5,
        max_cost_usd=0.15,
        state_dir=state_dir,
    )

    result = dr.run_durable_plan(task_id, [step], state_dir=state_dir)

    assert calls == 1
    assert received_keys == [dr._step_key(task_id, 0, step)]
    assert result["status"] == "failed"
    assert result["last_error"] == "Dollar budget limit would be exceeded."
    assert result["next_action"] == "stop:cost_limit_exceeded"
    assert result["budget"]["steps_taken"] == 1
    assert result["budget"]["spent_usd"] == 0.10
    assert result["budget"]["spent_usd"] <= result["budget"]["max_cost_usd"]


def test_opted_in_handler_receives_stable_key_on_each_retry(tmp_path):
    state_dir = tmp_path / "tasks"
    calls = 0
    received_keys: list[str] = []

    def retry_once(_context, *, idempotency_key: str):
        nonlocal calls
        calls += 1
        received_keys.append(idempotency_key)
        if calls == 1:
            raise dr.RetryableStepError("temporary failure")
        return {"ok": True}

    task_id = "task-key-retry-001"
    step = dr.DurableStep("work", retry_once, estimated_cost_usd=0.10, max_retries=1)
    dr.create_task(
        task_id,
        "Pass a stable key through retries",
        ["work"],
        max_steps=3,
        max_cost_usd=0.25,
        state_dir=state_dir,
    )

    result = dr.run_durable_plan(task_id, [step], state_dir=state_dir)

    expected_key = dr._step_key(task_id, 0, step)
    assert result["status"] == "completed"
    assert calls == 2
    assert received_keys == [expected_key, expected_key]
    assert result["budget"]["spent_usd"] == 0.20


def test_budget_reservation_is_checkpointed_before_handler_dispatch(tmp_path):
    state_dir = tmp_path / "tasks"
    task_id = "task-reservation-before-dispatch-001"
    dr.create_task(
        task_id,
        "Persist the attempt reservation before the handler runs",
        ["work"],
        max_steps=2,
        max_cost_usd=0.25,
        state_dir=state_dir,
    )
    observed: list[dict] = []

    def handler(_context):
        observed.append(dr.load_task(task_id, state_dir=state_dir))
        raise KeyboardInterrupt("simulate process interruption during a handler")

    step = dr.DurableStep("work", handler, estimated_cost_usd=0.10)
    with pytest.raises(KeyboardInterrupt, match="simulate process interruption"):
        dr.run_durable_plan(task_id, [step], state_dir=state_dir)

    checkpoint = dr.load_task(task_id, state_dir=state_dir)
    assert observed[0]["budget"]["steps_taken"] == 1
    assert observed[0]["budget"]["spent_usd"] == 0.10
    assert checkpoint["budget"]["steps_taken"] == 1
    assert checkpoint["budget"]["spent_usd"] == 0.10
    assert checkpoint["trace"][0]["status"] == "attempt_reserved"


def test_legacy_handler_signature_remains_unchanged(tmp_path):
    state_dir = tmp_path / "tasks"
    seen_context: list[dict] = []

    def legacy(context):
        seen_context.append(dict(context))
        return {"ok": True}

    task_id = "task-legacy-handler-001"
    dr.create_task(task_id, "Keep a legacy handler working", ["legacy"], state_dir=state_dir)

    result = dr.run_durable_plan(
        task_id,
        [dr.DurableStep("legacy", legacy)],
        state_dir=state_dir,
    )

    assert result["status"] == "completed"
    assert seen_context == [{}]


def test_handler_with_generic_kwargs_does_not_receive_unrequested_key(tmp_path):
    state_dir = tmp_path / "tasks"
    received_kwargs: list[dict] = []

    def generic_kwargs(context, **kwargs):
        received_kwargs.append(kwargs)
        return {"context": dict(context)}

    task_id = "task-generic-kwargs-001"
    dr.create_task(task_id, "Preserve generic kwargs behavior", ["work"], state_dir=state_dir)

    result = dr.run_durable_plan(
        task_id,
        [dr.DurableStep("work", generic_kwargs)],
        state_dir=state_dir,
    )

    assert result["status"] == "completed"
    assert received_kwargs == [{}]


@pytest.mark.parametrize("estimate", [float("nan"), float("inf"), -0.01, True])
def test_invalid_step_cost_estimates_are_rejected(tmp_path, estimate):
    state_dir = tmp_path / "tasks"
    task_id = "task-invalid-cost-001"
    dr.create_task(task_id, "Reject invalid cost estimates", ["work"], state_dir=state_dir)

    with pytest.raises(dr.DurableRuntimeError, match="finite non-negative"):
        dr.run_durable_plan(
            task_id,
            [dr.DurableStep("work", lambda _context: {}, estimated_cost_usd=estimate)],
            state_dir=state_dir,
        )


def test_nonfinite_task_cost_budget_is_rejected(tmp_path):
    with pytest.raises(dr.DurableRuntimeError, match="Budget limits must be positive"):
        dr.create_task(
            "task-invalid-budget-001",
            "Reject a nonfinite task budget",
            ["work"],
            max_cost_usd=float("nan"),
            state_dir=tmp_path / "tasks",
        )

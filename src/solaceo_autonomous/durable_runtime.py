"""Durable checkpointed task state machine for Solaceo Autonomous.

Implements Milestone 3 of the roadmap: explicit task state (goal, assumptions,
plan, current step, evidence, stop conditions, next action), atomic checkpoints,
idempotent resume without repeating side effects, bounded transient retries,
cost/step budget enforcement, and cancellation.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STATE_DIR = REPO_ROOT / "runtime_state" / "tasks"
TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,80}$")
VALID_STATUSES = {"pending", "running", "interrupted", "completed", "failed", "cancelled"}


class DurableRuntimeError(ValueError):
    """Raised when a durable task violates scope, budget, or checkpoint integrity."""


class RetryableStepError(RuntimeError):
    """Raised by a step handler when a transient failure may safely be retried."""


@dataclass(frozen=True)
class DurableStep:
    """One declarative step in a durable task plan."""

    name: str
    handler: Callable[[dict[str, Any]], dict[str, Any]]
    idempotency_key: str | None = None
    idempotent: bool = False
    estimated_cost_usd: float = 0.0
    max_retries: int = 1


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _validate_task_id(task_id: str) -> str:
    if not isinstance(task_id, str) or not TASK_ID_RE.fullmatch(task_id):
        raise DurableRuntimeError("Invalid durable task_id.")
    return task_id


def _task_path(state_dir: Path, task_id: str) -> Path:
    _validate_task_id(task_id)
    if state_dir.exists() and state_dir.is_symlink():
        raise DurableRuntimeError("State directory must not be a symlink.")
    path = state_dir / f"{task_id}.json"
    if path.exists() and path.is_symlink():
        raise DurableRuntimeError("Task checkpoint file must not be a symlink.")
    return path


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".tmp.{os.getpid()}")
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def create_task(
    task_id: str,
    goal: str,
    plan: list[str],
    *,
    assumptions: list[str] | None = None,
    stop_conditions: list[str] | None = None,
    max_steps: int = 32,
    max_cost_usd: float = 5.0,
    state_dir: Path = DEFAULT_STATE_DIR,
) -> dict[str, Any]:
    """Create and persist a new durable task state machine."""
    _validate_task_id(task_id)
    if not isinstance(goal, str) or not 4 <= len(goal.strip()) <= 2000:
        raise DurableRuntimeError("Task goal must contain 4 to 2000 characters.")
    if not plan or any(not isinstance(step, str) or not step for step in plan):
        raise DurableRuntimeError("Plan must be a non-empty list of step names.")
    if max_steps < 1 or max_cost_usd <= 0.0:
        raise DurableRuntimeError("Budget limits must be positive.")

    path = _task_path(state_dir, task_id)
    if path.exists():
        raise DurableRuntimeError(f"Task {task_id!r} already exists.")

    state: dict[str, Any] = {
        "schema_version": "solaceo-durable-task-v1",
        "task_id": task_id,
        "goal": goal.strip(),
        "assumptions": list(assumptions or []),
        "plan": list(plan),
        "cursor": 0,
        "current_step": plan[0],
        "next_action": f"execute:{plan[0]}",
        "status": "pending",
        "cancel_requested": False,
        "stop_conditions": list(stop_conditions or ["max_steps_reached", "budget_exceeded", "cancelled"]),
        "budget": {
            "max_steps": int(max_steps),
            "steps_taken": 0,
            "max_cost_usd": float(max_cost_usd),
            "spent_usd": 0.0,
        },
        "idempotency_results": {},
        "context": {},
        "evidence": [],
        "trace": [],
        "created_utc": _utc_now(),
        "updated_utc": _utc_now(),
        "last_error": None,
    }
    _atomic_write_json(path, state)
    return state


def load_task(task_id: str, *, state_dir: Path = DEFAULT_STATE_DIR) -> dict[str, Any]:
    path = _task_path(state_dir, task_id)
    if not path.is_file():
        raise DurableRuntimeError(f"Task {task_id!r} does not exist.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise DurableRuntimeError(f"Task {task_id!r} checkpoint is corrupted.") from None
    if not isinstance(data, dict) or data.get("task_id") != task_id:
        raise DurableRuntimeError(f"Task {task_id!r} checkpoint failed validation.")
    return data


def save_task(state: dict[str, Any], *, state_dir: Path = DEFAULT_STATE_DIR) -> dict[str, Any]:
    task_id = _validate_task_id(str(state.get("task_id", "")))
    if state.get("status") not in VALID_STATUSES:
        raise DurableRuntimeError("Invalid task status.")
    updated = {**state, "updated_utc": _utc_now()}
    _atomic_write_json(_task_path(state_dir, task_id), updated)
    return updated


def request_cancel(task_id: str, *, state_dir: Path = DEFAULT_STATE_DIR) -> dict[str, Any]:
    state = load_task(task_id, state_dir=state_dir)
    state["cancel_requested"] = True
    if state["status"] in {"pending", "interrupted"}:
        state["status"] = "cancelled"
        state["next_action"] = "none"
    return save_task(state, state_dir=state_dir)


def list_tasks(*, state_dir: Path = DEFAULT_STATE_DIR) -> list[dict[str, Any]]:
    if not state_dir.is_dir() or state_dir.is_symlink():
        return []
    rows: list[dict[str, Any]] = []
    for path in sorted(state_dir.glob("*.json")):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and "task_id" in data:
            rows.append({
                "task_id": data["task_id"],
                "goal": data.get("goal"),
                "status": data.get("status"),
                "cursor": data.get("cursor"),
                "plan_length": len(data.get("plan", [])),
                "updated_utc": data.get("updated_utc"),
            })
    return rows


def _step_key(task_id: str, index: int, step: DurableStep) -> str:
    if step.idempotency_key:
        return step.idempotency_key
    raw = f"{task_id}:{index}:{step.name}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def run_durable_plan(
    task_id: str,
    steps: list[DurableStep],
    *,
    state_dir: Path = DEFAULT_STATE_DIR,
    stop_after_steps: int | None = None,
) -> dict[str, Any]:
    """Execute or resume a durable step plan with checkpointing and idempotency."""
    state = load_task(task_id, state_dir=state_dir)
    if state["status"] == "completed":
        return state
    if state["status"] == "cancelled" or state.get("cancel_requested"):
        state["status"] = "cancelled"
        state["next_action"] = "none"
        return save_task(state, state_dir=state_dir)
    if [s.name for s in steps] != state["plan"]:
        raise DurableRuntimeError("Step list does not match persisted task plan.")

    state["status"] = "running"
    state["last_error"] = None
    state = save_task(state, state_dir=state_dir)

    executed_this_call = 0
    while state["cursor"] < len(steps):
        if state.get("cancel_requested"):
            state["status"] = "cancelled"
            state["next_action"] = "none"
            return save_task(state, state_dir=state_dir)
        if stop_after_steps is not None and executed_this_call >= stop_after_steps:
            state["status"] = "interrupted"
            state["next_action"] = f"resume:{steps[state['cursor']].name}"
            return save_task(state, state_dir=state_dir)

        idx = int(state["cursor"])
        step = steps[idx]
        state["current_step"] = step.name
        budget = state["budget"]
        if budget["steps_taken"] >= budget["max_steps"]:
            state["status"] = "failed"
            state["last_error"] = "Step budget exhausted."
            state["next_action"] = "stop:budget_exhausted"
            return save_task(state, state_dir=state_dir)
        if budget["spent_usd"] + step.estimated_cost_usd > budget["max_cost_usd"] + 1e-12:
            state["status"] = "failed"
            state["last_error"] = "Dollar budget limit would be exceeded."
            state["next_action"] = "stop:cost_limit_exceeded"
            return save_task(state, state_dir=state_dir)

        idem_key = _step_key(task_id, idx, step)
        cached = state["idempotency_results"].get(idem_key)
        if cached is not None and not step.idempotent:
            # Side-effecting step already completed before interruption: reuse result.
            state["trace"].append({
                "step_index": idx,
                "step_name": step.name,
                "idempotency_key": idem_key,
                "attempt": 0,
                "status": "reused_idempotent_checkpoint",
                "duration_ms": 0,
                "timestamp_utc": _utc_now(),
            })
            state["context"][step.name] = cached
            state["cursor"] = idx + 1
            state["next_action"] = f"execute:{steps[idx + 1].name}" if idx + 1 < len(steps) else "complete"
            state = save_task(state, state_dir=state_dir)
            continue

        attempts = max(1, 1 + step.max_retries)
        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            budget["steps_taken"] += 1
            budget["spent_usd"] = round(budget["spent_usd"] + step.estimated_cost_usd, 8)
            started = time.monotonic()
            try:
                output = step.handler(dict(state["context"]))
                if not isinstance(output, dict):
                    raise DurableRuntimeError(f"Step {step.name!r} must return a dict result.")
                elapsed_ms = int((time.monotonic() - started) * 1000)
                state["idempotency_results"][idem_key] = output
                state["context"][step.name] = output
                state["evidence"].append(f"{step.name}:ok(key={idem_key})")
                state["trace"].append({
                    "step_index": idx,
                    "step_name": step.name,
                    "idempotency_key": idem_key,
                    "attempt": attempt,
                    "status": "succeeded",
                    "duration_ms": elapsed_ms,
                    "timestamp_utc": _utc_now(),
                })
                state["cursor"] = idx + 1
                state["next_action"] = (
                    f"execute:{steps[idx + 1].name}" if idx + 1 < len(steps) else "complete"
                )
                state = save_task(state, state_dir=state_dir)
                executed_this_call += 1
                last_exc = None
                break
            except RetryableStepError as exc:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                last_exc = exc
                state["trace"].append({
                    "step_index": idx,
                    "step_name": step.name,
                    "idempotency_key": idem_key,
                    "attempt": attempt,
                    "status": "retryable_error",
                    "error": str(exc)[:300],
                    "duration_ms": elapsed_ms,
                    "timestamp_utc": _utc_now(),
                })
                state = save_task(state, state_dir=state_dir)
                if budget["steps_taken"] >= budget["max_steps"]:
                    break
            except Exception as exc:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                last_exc = exc
                state["trace"].append({
                    "step_index": idx,
                    "step_name": step.name,
                    "idempotency_key": idem_key,
                    "attempt": attempt,
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                    "duration_ms": elapsed_ms,
                    "timestamp_utc": _utc_now(),
                })
                break

        if last_exc is not None:
            state["status"] = "failed"
            state["last_error"] = f"{type(last_exc).__name__}: {str(last_exc)[:300]}"
            state["next_action"] = f"repair_or_retry:{step.name}"
            return save_task(state, state_dir=state_dir)

    state["status"] = "completed"
    state["current_step"] = "done"
    state["next_action"] = "none"
    return save_task(state, state_dir=state_dir)

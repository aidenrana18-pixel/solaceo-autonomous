"""Durable checkpointed task state machine for Solaceo Autonomous.

Implements Milestone 3 of the roadmap: explicit task state (goal, assumptions,
plan, current step, evidence, stop conditions, next action), atomic checkpoints,
checkpointed result reuse, bounded transient retries, estimated cost/step budget
enforcement, and cancellation. External handlers must enforce the supplied idempotency
key to deduplicate effects across a crash before the result is checkpointed.
"""
from __future__ import annotations

import fcntl
import hashlib
import inspect
import json
import math
import os
import re
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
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
class ToolFallback:
    """One equivalent, idempotent tool permitted after safe transient failures."""

    name: str
    handler: Callable[..., dict[str, Any]]
    estimated_cost_usd: float


@dataclass(frozen=True)
class DurableStep:
    """One declarative step in a durable task plan."""

    name: str
    # Existing one-argument handlers remain valid. A handler can opt in to the
    # stable step key with an explicit `idempotency_key` keyword parameter.
    handler: Callable[..., dict[str, Any]]
    idempotency_key: str | None = None
    idempotent: bool = False
    estimated_cost_usd: float = 0.0
    max_retries: int = 1
    fallback: ToolFallback | None = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _validate_task_id(task_id: str) -> str:
    if not isinstance(task_id, str) or not TASK_ID_RE.fullmatch(task_id):
        raise DurableRuntimeError("Invalid durable task_id.")
    return task_id


def _task_path(state_dir: Path, task_id: str) -> Path:
    _validate_task_id(task_id)
    if state_dir.is_symlink():
        raise DurableRuntimeError("State directory must not be a symlink.")
    path = state_dir / f"{task_id}.json"
    if path.is_symlink():
        raise DurableRuntimeError("Task checkpoint file must not be a symlink.")
    return path


@contextmanager
def _task_lock(path: Path, *, worker: bool = False) -> Iterator[None]:
    """Serialize writers, and admit at most one worker per task.

    Use a stable sidecar because the checkpoint inode changes on every replace.
    Cancellation takes only the short checkpoint lock, never the worker lock.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    prefix = ".worker-" if worker else ".checkpoint-"
    lock = path.with_name(f"{prefix}{path.name}.lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (fcntl.LOCK_NB if worker else 0))
        except BlockingIOError:
            raise DurableRuntimeError("Task already has an active worker.") from None
        yield
    finally:
        os.close(fd)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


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
    if (
        max_steps < 1
        or isinstance(max_cost_usd, bool)
        or not isinstance(max_cost_usd, (int, float))
        or not math.isfinite(float(max_cost_usd))
        or max_cost_usd <= 0.0
    ):
        raise DurableRuntimeError("Budget limits must be positive.")

    path = _task_path(state_dir, task_id)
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
        "pause_requested": False,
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
    with _task_lock(path):
        if path.exists():
            raise DurableRuntimeError(f"Task {task_id!r} already exists.")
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
    return _checkpoint(state, state_dir=state_dir)


def _checkpoint(
    state: dict[str, Any], *, state_dir: Path, reserving: bool = False
) -> dict[str, Any]:
    task_id = _validate_task_id(str(state.get("task_id", "")))
    if state.get("status") not in VALID_STATUSES:
        raise DurableRuntimeError("Invalid task status.")
    clear_pause = bool(state.get("_durable_clear_pause"))
    if "_durable_clear_pause" in state:
        state = {k: v for k, v in state.items() if k != "_durable_clear_pause"}
    path = _task_path(state_dir, task_id)
    with _task_lock(path):
        current = load_task(task_id, state_dir=state_dir)
        if current.get("cancel_requested") or current["status"] == "cancelled":
            # Keep completed effects, but discard any unissued reservation.
            if reserving or current["status"] == "cancelled":
                state = current
            state = {
                **state,
                "cancel_requested": True,
                "pause_requested": False,
                "status": "cancelled",
                "next_action": "none",
            }
        elif current.get("pause_requested") and not clear_pause and state.get("status") == "running":
            state = {**state, "pause_requested": True}
        updated = {**state, "updated_utc": _utc_now()}
        _atomic_write_json(path, updated)
        return updated


def request_cancel(task_id: str, *, state_dir: Path = DEFAULT_STATE_DIR) -> dict[str, Any]:
    path = _task_path(state_dir, task_id)
    with _task_lock(path):
        state = load_task(task_id, state_dir=state_dir)
        if state["status"] in {"completed", "cancelled", "failed"}:
            return state
        state.update(cancel_requested=True, updated_utc=_utc_now())
        if state["status"] in {"pending", "interrupted"}:
            state.update(status="cancelled", pause_requested=False, next_action="none")
        _atomic_write_json(path, state)
        return state


def request_pause(task_id: str, *, state_dir: Path = DEFAULT_STATE_DIR) -> dict[str, Any]:
    path = _task_path(state_dir, task_id)
    with _task_lock(path):
        state = load_task(task_id, state_dir=state_dir)
        status = state.get("status")
        if status in {"completed", "cancelled", "failed"}:
            return state
        if status == "pending":
            plan = state.get("plan") if isinstance(state.get("plan"), list) else []
            cursor = int(state.get("cursor", 0))
            step_name = plan[cursor] if 0 <= cursor < len(plan) else "done"
            state.update(
                status="interrupted",
                pause_requested=False,
                next_action=f"resume:{step_name}",
                updated_utc=_utc_now(),
            )
            _atomic_write_json(path, state)
            return state
        if status == "running":
            state.update(pause_requested=True, updated_utc=_utc_now())
            _atomic_write_json(path, state)
            return state
        if state.get("pause_requested"):
            state.update(pause_requested=False, updated_utc=_utc_now())
            _atomic_write_json(path, state)
        return state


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
            plan = list(data["plan"]) if isinstance(data.get("plan"), list) else []
            budget = dict(data["budget"]) if isinstance(data.get("budget"), dict) else {}
            task_id = str(data["task_id"])
            rows.append({
                "task_id": data["task_id"],
                "goal": data.get("goal"),
                "status": data.get("status"),
                "cursor": data.get("cursor"),
                "plan_length": len(plan),
                "updated_utc": data.get("updated_utc"),
                "assumptions": list(data["assumptions"]) if isinstance(data.get("assumptions"), list) else [],
                "plan": plan,
                "current_step": data.get("current_step"),
                "next_action": data.get("next_action"),
                "stop_conditions": (
                    list(data["stop_conditions"]) if isinstance(data.get("stop_conditions"), list) else []
                ),
                "budget": budget,
                "evidence": list(data["evidence"]) if isinstance(data.get("evidence"), list) else [],
                "last_error": data.get("last_error"),
                "can_resume": (
                    data.get("status") == "interrupted"
                    and task_id.startswith("brain-")
                ),
            })
    return rows


def _step_key(task_id: str, index: int, step: DurableStep) -> str:
    if step.idempotency_key:
        return step.idempotency_key
    raw = f"{task_id}:{index}:{step.name}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def _run_step_handler(
    step: DurableStep | ToolFallback,
    context: dict[str, Any],
    idempotency_key: str,
) -> dict[str, Any]:
    """Call a legacy handler, or pass the stable key to an opted-in handler.

    Only an explicit keyword-capable `idempotency_key` parameter opts a handler
    in. This leaves existing one-argument handlers and handlers accepting
    unrelated `**kwargs` unchanged.
    """
    try:
        parameter = inspect.signature(step.handler).parameters.get("idempotency_key")
    except (TypeError, ValueError):
        parameter = None
    if parameter is not None and parameter.kind in {
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        inspect.Parameter.KEYWORD_ONLY,
    }:
        return step.handler(context, idempotency_key=idempotency_key)
    return step.handler(context)


def run_durable_plan(
    task_id: str,
    steps: list[DurableStep],
    *,
    state_dir: Path = DEFAULT_STATE_DIR,
    stop_after_steps: int | None = None,
) -> dict[str, Any]:
    """Execute or resume a plan, stopping before dispatch after any accepted cancellation."""
    with _task_lock(_task_path(state_dir, task_id), worker=True):
        return _execute_plan(task_id, steps, state_dir, stop_after_steps)


def _execute_plan(
    task_id: str,
    steps: list[DurableStep],
    state_dir: Path,
    stop_after_steps: int | None,
) -> dict[str, Any]:
    state = load_task(task_id, state_dir=state_dir)
    if state["status"] in {"completed", "failed"}:
        return state
    if state["status"] == "cancelled" or state.get("cancel_requested"):
        state["status"] = "cancelled"
        state["next_action"] = "none"
        return save_task(state, state_dir=state_dir)
    if [s.name for s in steps] != state["plan"]:
        raise DurableRuntimeError("Step list does not match persisted task plan.")
    for step in steps:
        if type(step.max_retries) is not int or step.max_retries < 0:
            raise DurableRuntimeError("Step retries must be a non-negative integer.")
        alternate = step.fallback
        if alternate is not None and (
            step.idempotent is not True or not isinstance(alternate, ToolFallback)
            or not isinstance(alternate.name, str) or not alternate.name.strip()
            or alternate.name == step.name or not callable(alternate.handler)
        ):
            raise DurableRuntimeError("A fallback requires an idempotent step and a named alternative tool.")
        for tool in (step, alternate) if alternate is not None else (step,):
            estimate = tool.estimated_cost_usd
            if (
                isinstance(estimate, bool)
                or not isinstance(estimate, (int, float))
                or not math.isfinite(float(estimate))
                or estimate < 0.0
            ):
                raise DurableRuntimeError("Step cost estimate must be a finite non-negative number.")

    state["status"] = "running"
    state["pause_requested"] = False
    state["last_error"] = None
    state = save_task({**state, "_durable_clear_pause": True}, state_dir=state_dir)

    executed_this_call = 0
    while state["cursor"] < len(steps):
        if state.get("cancel_requested"):
            state["status"] = "cancelled"
            state["pause_requested"] = False
            state["next_action"] = "none"
            return save_task(state, state_dir=state_dir)
        if state.get("pause_requested"):
            state["pause_requested"] = False
            state["status"] = "interrupted"
            state["next_action"] = f"resume:{steps[state['cursor']].name}"
            return save_task(state, state_dir=state_dir)
        if stop_after_steps is not None and executed_this_call >= stop_after_steps:
            state["pause_requested"] = False
            state["status"] = "interrupted"
            state["next_action"] = f"resume:{steps[state['cursor']].name}"
            return save_task(state, state_dir=state_dir)

        idx = int(state["cursor"])
        step = steps[idx]
        state["current_step"] = step.name
        budget = state["budget"]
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

        prior = state["trace"][-1] if state["trace"] else {}
        same_step = prior.get("step_index") == idx
        reserved = same_step and prior["status"] == "attempt_reserved"
        if same_step and (prior["status"] == "failed" or (
            reserved and not (prior.get("idempotent") is True and step.idempotent is True)
        )):
            # A process exited during a write or after recording a permanent
            # failure. A new run cannot infer whether an effect took place.
            state.update(status="failed", pause_requested=False,
                         last_error="Prior attempt requires reconciliation.",
                         next_action=f"stop:reconcile:{step.name}")
            return save_task(state, state_dir=state_dir)

        attempts = 1 + step.max_retries
        # Resume transient retries with their original count. In-flight reads
        # use the same tool and key, with a fresh budget reservation.
        first_attempt = 1
        if same_step and prior["status"] in {"retryable_error", "attempt_reserved"}:
            first_attempt = prior["attempt"] + int(prior["status"] == "retryable_error")
        last_exc: Exception | None = None
        blocked_by_budget: tuple[str, str] | None = None
        last_attempt = attempts + int(step.fallback is not None)
        if first_attempt > last_attempt:
            last_exc = RetryableStepError("Retry limit reached.")
        for attempt in range(first_attempt, last_attempt + 1):
            tool = step if attempt <= attempts else step.fallback
            assert tool is not None
            tool_key = idem_key if tool is step else f"{idem_key}:fallback:{tool.name}"
            if reserved and attempt == first_attempt and (
                tool.name != prior.get("tool") or tool_key != prior["idempotency_key"]
            ):
                raise DurableRuntimeError("Reserved tool and idempotency key must match on resume.")
            # Charge an estimated attempt before dispatch, and check the shared
            # budget again before every retry. A retry that cannot fit is never
            # sent to the handler.
            if budget["steps_taken"] >= budget["max_steps"]:
                blocked_by_budget = ("Step budget exhausted.", "budget_exhausted")
                break
            if (
                (budget["spent_usd"] > 0.0 and budget["spent_usd"] >= budget["max_cost_usd"] - 1e-12)
                or budget["spent_usd"] + tool.estimated_cost_usd > budget["max_cost_usd"] + 1e-12
            ):
                blocked_by_budget = ("Dollar budget limit would be exceeded.", "cost_limit_exceeded")
                break
            budget["steps_taken"] += 1
            budget["spent_usd"] = round(budget["spent_usd"] + tool.estimated_cost_usd, 8)
            started = time.monotonic()
            attempt_trace = {
                "step_index": idx,
                "step_name": step.name,
                "tool": tool.name,
                "idempotent": step.idempotent,
                "estimated_cost_usd": tool.estimated_cost_usd,
                "idempotency_key": tool_key,
                "attempt": attempt,
                "status": "attempt_reserved",
                "duration_ms": 0,
                "timestamp_utc": _utc_now(),
            }
            if tool is not step:
                attempt_trace.update(fallback_for=step.name, reason="retryable_error")
            state["trace"].append(attempt_trace)
            # Persist the budget reservation before dispatch: a process crash
            # inside a handler must not make the attempt disappear on resume.
            state = _checkpoint(state, state_dir=state_dir, reserving=True)
            if state.get("cancel_requested"):
                return state
            try:
                raw_output = _run_step_handler(tool, dict(state["context"]), tool_key)
                if not isinstance(raw_output, dict):
                    raise DurableRuntimeError(f"Step {step.name!r} must return a dict result.")
                output = dict(raw_output)
                if "_durable_actual_cost_usd" in output:
                    actual_cost = output.pop("_durable_actual_cost_usd")
                    if (
                        isinstance(actual_cost, bool)
                        or not isinstance(actual_cost, (int, float))
                        or not math.isfinite(float(actual_cost))
                        or float(actual_cost) < 0.0
                    ):
                        raise DurableRuntimeError("Step actual cost must be a finite non-negative number.")
                    actual_cost_usd = round(float(actual_cost), 8)
                    budget["spent_usd"] = round(
                        max(0.0, float(budget["spent_usd"]) - float(tool.estimated_cost_usd) + float(actual_cost)),
                        8,
                    )
                    attempt_trace["actual_cost_usd"] = actual_cost_usd
                elapsed_ms = int((time.monotonic() - started) * 1000)
                state["idempotency_results"][idem_key] = output
                state["context"][step.name] = output
                state["evidence"].append(f"{step.name}:ok(key={tool_key})")
                attempt_trace.update(status="succeeded", duration_ms=elapsed_ms)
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
                attempt_trace.update(
                    status="retryable_error", error=str(exc)[:300], duration_ms=elapsed_ms
                )
                state = save_task(state, state_dir=state_dir)
                if state.get("cancel_requested"):
                    return state
            except Exception as exc:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                last_exc = exc
                attempt_trace.update(
                    status="failed",
                    error=f"{type(exc).__name__}: {str(exc)[:300]}",
                    duration_ms=elapsed_ms,
                )
                state = save_task(state, state_dir=state_dir)
                break

        if blocked_by_budget is not None:
            message, reason = blocked_by_budget
            state["status"] = "failed"
            state["pause_requested"] = False
            state["last_error"] = message
            state["next_action"] = f"stop:{reason}"
            return save_task(state, state_dir=state_dir)

        if last_exc is not None:
            state["status"] = "failed"
            state["pause_requested"] = False
            state["last_error"] = f"{type(last_exc).__name__}: {str(last_exc)[:300]}"
            state["next_action"] = f"review_failure:{step.name}"
            return save_task(state, state_dir=state_dir)

    state["status"] = "completed"
    state["pause_requested"] = False
    state["current_step"] = "done"
    state["next_action"] = "none"
    return save_task(state, state_dir=state_dir)

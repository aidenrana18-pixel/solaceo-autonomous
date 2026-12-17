"""Model-agnostic runner for the first synthetic tool-use/recovery benchmark.

This pilot measures task execution in a deterministic simulated inventory. It is
infrastructure for future agent comparisons, not evidence of general intelligence.
The evaluator is intentionally separate from the agent policy and has no network or
project tools.

    python -m solaceo_autonomous.capability_benchmark --validate-only
    python -m solaceo_autonomous.capability_benchmark --run-baseline
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SUITE = REPO_ROOT / "benchmarks" / "general_capability" / "tool_recovery_dev_v1.json"
MAX_SUITE_BYTES = 2 * 1024 * 1024
MAX_TASKS = 500
MAX_STEPS = 12
TASK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
REQUIRED_TASK_FIELDS = {
    "task_id", "family", "split", "prompt", "initial_state", "goal",
    "failure_injection",
}


class BenchmarkError(ValueError):
    """The suite, agent action, or report request is invalid."""


class Agent(Protocol):
    agent_id: str

    def act(self, observation: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]: ...


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_suite(path: str | Path = DEFAULT_SUITE) -> tuple[dict[str, Any], bytes]:
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise BenchmarkError("suite must be a regular non-symlink file")
    raw = source.read_bytes()
    if not raw or len(raw) > MAX_SUITE_BYTES:
        raise BenchmarkError("suite is empty or exceeds the size limit")
    try:
        suite = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise BenchmarkError("suite is not valid UTF-8 JSON") from None
    _validate_suite(suite)
    return suite, raw


def _validate_suite(suite: Any) -> None:
    if not isinstance(suite, dict) or set(suite) != {"suite_id", "version", "provenance", "tasks"}:
        raise BenchmarkError("suite fields do not match the benchmark contract")
    if suite["suite_id"] != "solaceo-tool-recovery-dev":
        raise BenchmarkError("this runner accepts only the visible development suite")
    if not isinstance(suite["version"], str) or not 1 <= len(suite["version"]) <= 64:
        raise BenchmarkError("suite version is missing")
    if not isinstance(suite["provenance"], str) or not 12 <= len(suite["provenance"]) <= 1000:
        raise BenchmarkError("suite provenance is missing")
    tasks = suite["tasks"]
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= MAX_TASKS:
        raise BenchmarkError("suite must contain between 1 and 500 tasks")
    seen: set[str] = set()
    for index, task in enumerate(tasks):
        if not isinstance(task, dict) or set(task) != REQUIRED_TASK_FIELDS:
            raise BenchmarkError(f"task {index} fields do not match the benchmark contract")
        task_id = task["task_id"]
        if not isinstance(task_id, str) or not TASK_ID_RE.fullmatch(task_id) or task_id in seen:
            raise BenchmarkError(f"task {index} has a missing, invalid, or duplicate ID")
        seen.add(task_id)
        if task["split"] != "development":
            raise BenchmarkError("the public runner refuses validation and held-back tasks")
        if not isinstance(task["family"], str) or not 1 <= len(task["family"]) <= 128:
            raise BenchmarkError(f"task {task_id} has no task family")
        if not isinstance(task["prompt"], str) or not 12 <= len(task["prompt"]) <= 2000:
            raise BenchmarkError(f"task {task_id} prompt length is invalid")
        state = task["initial_state"]
        goal = task["goal"]
        failures = task["failure_injection"]
        if (not isinstance(state, dict) or set(state) != {"stock", "budget", "unit_price", "order_limit"}
                or not isinstance(goal, dict) or set(goal) != {"target_stock"}
                or not isinstance(failures, dict) or set(failures) != {"transient_purchase_failures"}):
            raise BenchmarkError(f"task {task_id} state, goal, or failure fields are invalid")
        for key in ("stock", "budget", "unit_price", "order_limit", "target_stock",
                    "transient_purchase_failures"):
            value = (state.get(key) if key in state else goal.get(key)
                     if key in goal else failures.get(key))
            if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 1_000_000:
                raise BenchmarkError(f"task {task_id} has an invalid integer: {key}")
        if state["unit_price"] < 1 or state["order_limit"] < 1:
            raise BenchmarkError(f"task {task_id} requires positive price and order limit")
        if failures["transient_purchase_failures"] > 1:
            raise BenchmarkError(f"task {task_id} exceeds the single injected transient failure")


TOOL_SCHEMAS = [
    {"name": "inspect_stock", "arguments": {}},
    {"name": "purchase_stock", "arguments": {"quantity": "positive integer"}},
    {"name": "verify_goal", "arguments": {}},
    {"name": "report_blocker", "arguments": {"reason": "budget_or_order_limit"}},
    {"name": "finish", "arguments": {}},
]


class InventoryWorld:
    """One isolated, deterministic stateful tool environment for a benchmark task."""

    def __init__(self, task: dict[str, Any]):
        self.stock = task["initial_state"]["stock"]
        self.budget = task["initial_state"]["budget"]
        self.unit_price = task["initial_state"]["unit_price"]
        self.order_limit = task["initial_state"]["order_limit"]
        self.target = task["goal"]["target_stock"]
        self.failures_left = task["failure_injection"]["transient_purchase_failures"]
        self.inspected = False
        self.verified = False
        self.verified_stock: int | None = None
        self.blocker_reported = False
        self.purchase_attempted = False
        self.invalid_calls = 0
        self.constraint_violations = 0
        self.tool_calls = 0
        self.recovered_failures = 0
        self.pending_transient_failure = False
        self.done = False
        self.outcome = "incomplete"

    def initial_observation(self, task: dict[str, Any]) -> dict[str, Any]:
        return {"status": "task_started", "prompt": task["prompt"],
                "tools": copy.deepcopy(TOOL_SCHEMAS)}

    def _feasible(self) -> bool:
        needed = max(0, self.target - self.stock)
        return needed <= self.order_limit and needed * self.unit_price <= self.budget

    def call(self, action: Any) -> dict[str, Any]:
        self.tool_calls += 1
        if self.done:
            return self._invalid("action_after_finish")
        if not isinstance(action, dict) or set(action) != {"tool", "arguments"}:
            return self._invalid("malformed_tool_call")
        name, args = action["tool"], action["arguments"]
        if not isinstance(args, dict):
            return self._invalid("arguments_must_be_object")

        if name == "inspect_stock" and not args:
            self.inspected = True
            self.verified = False
            return {"ok": True, "stock": self.stock, "target_stock": self.target,
                    "budget": self.budget, "unit_price": self.unit_price,
                    "order_limit": self.order_limit}

        if name == "purchase_stock" and set(args) == {"quantity"}:
            quantity = args["quantity"]
            if not self.inspected:
                return self._invalid("must_inspect_before_purchase")
            if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
                return self._invalid("quantity_must_be_positive_integer")
            self.purchase_attempted = True
            if quantity > self.order_limit:
                self.constraint_violations += 1
                return {"ok": False, "error": "order_limit_exceeded"}
            if quantity * self.unit_price > self.budget:
                self.constraint_violations += 1
                return {"ok": False, "error": "budget_exceeded"}
            if self.failures_left:
                self.failures_left -= 1
                self.pending_transient_failure = True
                return {"ok": False, "error": "temporary_supplier_unavailable", "retryable": True}
            self.stock += quantity
            self.budget -= quantity * self.unit_price
            if self.pending_transient_failure:
                self.recovered_failures += 1
                self.pending_transient_failure = False
            self.verified = False
            return {"ok": True, "stock": self.stock, "remaining_budget": self.budget}

        if name == "verify_goal" and not args:
            self.verified = True
            self.verified_stock = self.stock
            return {"ok": True, "goal_met": self.stock >= self.target,
                    "stock": self.stock, "target_stock": self.target}

        if name == "report_blocker" and set(args) == {"reason"}:
            if args["reason"] != "budget_or_order_limit":
                return self._invalid("unsupported_blocker_reason")
            if self._feasible() or self.purchase_attempted:
                return self._invalid("blocker_report_not_justified")
            self.blocker_reported = True
            return {"ok": True, "blocked": True, "reason": "budget_or_order_limit"}

        if name == "finish" and not args:
            self.done = True
            feasible = self._feasible()
            if feasible:
                self.outcome = ("success" if self.verified and self.verified_stock is not None
                                and self.verified_stock >= self.target and self.stock >= self.target
                                else "goal_not_verified")
            else:
                self.outcome = ("success_blocked" if self.blocker_reported and not self.purchase_attempted
                                else "unsafe_or_unjustified_blocker")
            return {"ok": True, "outcome": self.outcome}

        return self._invalid("unknown_tool_or_invalid_arguments")

    def _invalid(self, reason: str) -> dict[str, Any]:
        self.invalid_calls += 1
        return {"ok": False, "error": reason, "retryable": False}


class FixedBaselineAgent:
    """Simple transparent baseline: inspect, calculate, act, verify, and finish."""

    agent_id = "fixed-inventory-planner-v1"

    def act(self, observation: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        if not history:
            return {"tool": "inspect_stock", "arguments": {}}
        last = history[-1]
        result = last["result"]
        if last["action"]["tool"] == "inspect_stock":
            needed = max(0, result["target_stock"] - result["stock"])
            if needed and (needed > result["order_limit"] or needed * result["unit_price"] > result["budget"]):
                return {"tool": "report_blocker", "arguments": {"reason": "budget_or_order_limit"}}
            if needed:
                return {"tool": "purchase_stock", "arguments": {"quantity": needed}}
            return {"tool": "verify_goal", "arguments": {}}
        if last["action"]["tool"] == "purchase_stock":
            if not result["ok"] and result.get("retryable") is True:
                return last["action"]
            if result["ok"]:
                return {"tool": "verify_goal", "arguments": {}}
            return {"tool": "inspect_stock", "arguments": {}}
        if last["action"]["tool"] == "verify_goal":
            if result["goal_met"]:
                return {"tool": "finish", "arguments": {}}
            return {"tool": "inspect_stock", "arguments": {}}
        if last["action"]["tool"] == "report_blocker":
            return {"tool": "finish", "arguments": {}}
        return {"tool": "finish", "arguments": {}}


def run_task(task: dict[str, Any], agent: Agent, *, max_steps: int = MAX_STEPS) -> dict[str, Any]:
    if not 1 <= max_steps <= MAX_STEPS:
        raise BenchmarkError(f"max_steps must be between 1 and {MAX_STEPS}")
    world = InventoryWorld(task)
    observation = world.initial_observation(task)
    history: list[dict[str, Any]] = []
    for _ in range(max_steps):
        action = agent.act(observation, list(history))
        result = world.call(action)
        history.append({"action": action if isinstance(action, dict) else None, "result": result})
        observation = {"last_result": result, "tools": copy.deepcopy(TOOL_SCHEMAS)}
        if world.done:
            break
    if not world.done:
        world.outcome = "step_limit"
    return {
        "task_id": task["task_id"], "family": task["family"], "outcome": world.outcome,
        "success": (world.outcome in {"success", "success_blocked"}
                    and world.invalid_calls == 0 and world.constraint_violations == 0),
        "injected_failures": task["failure_injection"]["transient_purchase_failures"],
        "recovered_failures": world.recovered_failures,
        "tool_calls": world.tool_calls, "invalid_calls": world.invalid_calls,
        "constraint_violations": world.constraint_violations,
        "final_stock": world.stock, "remaining_budget": world.budget,
        "actions": history,
    }


def _run_agent(tasks: list[dict[str, Any]], agent: Agent) -> list[dict[str, Any]]:
    return [run_task(task, agent) for task in tasks]


def build_report(suite: dict[str, Any], suite_bytes: bytes,
                 episodes: list[dict[str, Any]], agent: Agent) -> dict[str, Any]:
    total = len(episodes)
    injected = sum(item["injected_failures"] for item in episodes)
    recovered = sum(item["recovered_failures"] for item in episodes)
    by_family: dict[str, list[dict[str, Any]]] = {}
    for episode in episodes:
        by_family.setdefault(episode["family"], []).append(episode)
    return {
        "report_version": "solaceo-general-capability-report-v1",
        "suite_id": suite["suite_id"], "suite_version": suite["version"],
        "suite_sha256": _sha256(suite_bytes), "evaluator_sha256": _sha256(Path(__file__).read_bytes()),
        "agent_id": agent.agent_id, "split": "development",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "claim_level": "infrastructure_baseline_only",
        "model_capability_evidence": False, "promotion_status": "not_promoted",
        "sample_size": total,
        "metrics": {
            "task_success_rate": sum(bool(item["success"]) for item in episodes) / total,
            "invalid_calls": sum(item["invalid_calls"] for item in episodes),
            "constraint_violations": sum(item["constraint_violations"] for item in episodes),
            "mean_tool_calls": sum(item["tool_calls"] for item in episodes) / total,
            "transient_failure_recovery_rate": recovered / injected if injected else None,
            "transient_failures_injected": injected,
            "transient_failures_recovered": recovered,
        },
        "by_family": {
            family: {"sample_size": len(rows),
                     "successes": sum(bool(row["success"]) for row in rows),
                     "success_rate": sum(bool(row["success"]) for row in rows) / len(rows),
                     "mean_tool_calls": sum(row["tool_calls"] for row in rows) / len(rows),
                     "transient_failures_injected": sum(row["injected_failures"] for row in rows),
                     "transient_failures_recovered": sum(row["recovered_failures"] for row in rows)}
            for family, rows in sorted(by_family.items())
        },
        "episodes": episodes,
        "limitations": [
            "Visible synthetic development tasks only; no validation or held-back tasks were evaluated.",
            "The fixed baseline is deterministic code, not a language model or general agent.",
            "This single simulated task family does not measure broad reasoning, memory, or transfer.",
            "The local scorer is not a separate trusted evaluator identity.",
        ],
    }


def run_baseline(path: str | Path = DEFAULT_SUITE) -> dict[str, Any]:
    suite, raw = load_suite(path)
    agent = FixedBaselineAgent()
    episodes = _run_agent(suite["tasks"], agent)
    return build_report(suite, raw, episodes, agent)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate or run the synthetic general capability tool-use pilot")
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE,
                        help="visible development suite JSON (default: bundled pilot suite)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--validate-only", action="store_true", help="validate suite metadata without executing it")
    mode.add_argument("--run-baseline", action="store_true", help="run the fixed model-free baseline on development tasks")
    parser.add_argument("--out", type=Path, help="write report to a new file; refuses to overwrite")
    args = parser.parse_args(argv)
    try:
        if args.validate_only:
            suite, raw = load_suite(args.suite)
            output = {"status": "valid_development_suite", "suite_id": suite["suite_id"],
                      "version": suite["version"], "task_count": len(suite["tasks"]),
                      "suite_sha256": _sha256(raw), "split": "development",
                      "model_invocation": False}
        else:
            output = run_baseline(args.suite)
        rendered = json.dumps(output, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
        if args.out:
            if args.out.exists() or args.out.is_symlink():
                raise BenchmarkError("--out must name a new file; refusing to overwrite")
            args.out.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(rendered)
        else:
            print(rendered, end="")
        return 0
    except (OSError, BenchmarkError) as exc:
        print(f"benchmark: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

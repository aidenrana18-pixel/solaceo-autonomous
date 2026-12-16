"""Run bounded improvement cycles with a shared provider and a mandatory review stop.

The default CLI previews the next decision. Only --execute can start paid work.
"""
from __future__ import annotations

import argparse
import json
import re
from typing import Any

from . import agent_brain as brain
from .continuous import kill_switch_engaged
from .self_repair_agent import configured_provider


def _feedback(result: dict[str, Any]) -> tuple[str, list[str]] | None:
    """Trust only validator check names for replanning, never candidate stdout."""
    validation = result.get("validation")
    digest = result.get("patch_sha256")
    if (not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)
            or not isinstance(validation, dict) or validation.get("status") != "failed"
            or not isinstance(validation.get("checks"), list)):
        return None
    failures = []
    for item in validation["checks"]:
        if (not isinstance(item, dict) or item.get("name") not in
                ("git_apply_check", "git_apply", "compileall", "pytest")
                or item.get("status") not in ("passed", "failed")):
            return None
        if item["status"] == "failed":
            failures.append(item["name"])
    return (digest, failures) if failures else None


def run_loop(*, goal: str | None = None, provider_choice: str = "auto",
             max_cycles: int = 2) -> dict[str, Any]:
    """Replan after measured rejections only. A successful proposal ends this run."""
    if type(max_cycles) is not int or not 1 <= max_cycles <= 3:
        raise ValueError("max_cycles must be an integer from 1 to 3.")
    cycles: list[dict[str, Any]] = []
    rejected: set[str] = set()
    provider = None
    feedback = ""

    def stop(status: str, reason: str, **details: Any) -> dict[str, Any]:
        usage = provider.budget_report() if hasattr(provider, "budget_report") else None
        return {"status": status, "stop_reason": reason, "cycles": cycles,
                "provider_usage": usage, "applied": False, **details}

    for _ in range(max_cycles):
        if kill_switch_engaged():
            return stop("stopped", "kill_switch_engaged")
        decision = brain.build_decision(goal=goal)
        if decision["status"] != "ready_to_work" or decision["action"] != "prepare_and_validate_candidate":
            return stop(decision["status"], "coordinator_blocked", decision=decision)
        if feedback:
            revised = decision["goal"] + feedback
            if len(revised) > 1000:
                return stop("candidate_rejected", "replan_exceeds_goal_limit")
            decision = {**decision, "goal": revised}
        if provider is None:
            provider = configured_provider(provider_choice)
        outcome = brain.execute_one_cycle(decision, provider=provider)
        status = outcome["status"]
        result = outcome.get("result", {})
        row = {"task_id": outcome.get("durable_task_id"), "status": status,
               "goal": decision["goal"], "reason": decision.get("reason"),
               "attempts": len(result.get("attempts", []))}
        cycles.append(row)
        if status == "awaiting_owner_approval":
            return stop(status, "review_required", package=result.get("package"),
                        summary=result.get("summary"), risks=result.get("risks"))
        if status != "candidate_rejected":
            return stop(status, "work_stopped", detail=outcome.get("reason"))
        receipt = _feedback(result)
        if receipt is None:
            return stop(status, "missing_validation_evidence")
        digest, failures = receipt
        row.update(patch_sha256=digest, failed_checks=failures)
        if digest in rejected:
            return stop(status, "repeated_rejected_patch")
        rejected.add(digest)
        # Keep the original objective and reconsider file selection on a new cycle.
        strategy = (
            "Choose a smaller edit with exact context from the selected source."
            if any(name.startswith("git_") for name in failures)
            else "Simplify the implementation and check syntax and imports."
            if "compileall" in failures
            else "Review the existing tests and callers and preserve their contracts."
        )
        feedback = (f" Prior candidate failed {', '.join(failures)}. {strategy} "
                    "Use a different approach without weakening validation.")
    return stop("candidate_rejected", "cycle_limit")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--goal")
    parser.add_argument("--provider", choices=("auto", "claude", "local"), default="auto")
    parser.add_argument("--max-cycles", type=int, choices=(1, 2, 3), default=2)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true")
    mode.add_argument("--history", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.history:
            tasks = sorted(brain.durable_runtime.list_tasks(),
                           key=lambda item: str(item.get("updated_utc", "")), reverse=True)
            payload = {"status": "history", "cycles": brain.improvement_history(tasks)}
        elif args.execute:
            payload = run_loop(goal=args.goal, provider_choice=args.provider, max_cycles=args.max_cycles)
        else:
            payload = {**brain.build_decision(goal=args.goal), "max_cycles": args.max_cycles,
                       "kill_switch_engaged": kill_switch_engaged(), "preview": True}
    except (ValueError, OSError) as exc:
        parser.error(f"Improvement loop could not proceed ({type(exc).__name__}).")
    print(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False))
    return 0 if payload["status"] in (
        "history", "ready_to_work", "awaiting_owner_approval", "owner_review_required"
    ) else 2


if __name__ == "__main__":
    raise SystemExit(main())

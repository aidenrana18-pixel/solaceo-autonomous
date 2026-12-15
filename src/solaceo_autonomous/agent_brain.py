"""Executive coordinator for Solaceo Autonomous.

The brain turns verified self-model state into one next action, routes that action to
an existing subsystem, and stops at the exact-package owner-approval boundary. It is
an operational coordinator, not a claim of consciousness or a new policy authority.

    python -m solaceo_autonomous.agent_brain                 # inspect next action
    python -m solaceo_autonomous.agent_brain --execute       # do one bounded work cycle
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import durable_runtime, grounded_memory, improvement_package
from .planner_provider import ClaudeCodingProvider, OllamaProposalProvider, _setting
from .self_model import REPO_ROOT, build_self_model
from .self_repair_agent import SelfRepairError, prepare_validated

APPROVAL_DIR = REPO_ROOT / improvement_package.APPROVAL_DIR_NAME
PACKAGE_DIR = REPO_ROOT / "improvement_packages"


def _pending_packages(model: dict[str, Any]) -> list[dict[str, Any]]:
    """Find passed packages that have not already been applied; never choose between them."""
    pending: list[dict[str, Any]] = []
    components = model["architecture"]["self_repair_components"]
    for record in components.get("passed_candidate_packages", []):
        package_id = record["package_id"]
        approval_record = APPROVAL_DIR / f"{package_id}.json"
        rejection_record = APPROVAL_DIR / f"{package_id}.rejected.json"
        if ((approval_record.is_file() and not approval_record.is_symlink())
                or (rejection_record.is_file() and not rejection_record.is_symlink())):
            continue
        package_path = PACKAGE_DIR / f"{package_id}.json"
        if package_path.is_symlink() or not package_path.is_file():
            pending.append({"package_id": package_id, "applicable": False,
                            "reason": "The recorded package file is missing or is a symlink."})
            continue
        try:
            report = improvement_package.validate_package(REPO_ROOT, package_path)
        except (OSError, ValueError) as exc:
            pending.append({"package_id": package_id, "applicable": False,
                            "reason": f"Package integrity/applicability could not be verified ({type(exc).__name__})."})
            continue
        pending.append({"package_id": package_id, "applicable": report.get("applicable") is True,
                        "patch_sha256": report.get("patch_sha256"),
                        "changed_paths": report.get("changed_paths", [])})
    return pending


def pending_approval_details() -> list[dict[str, Any]]:
    """Return rich read-only package details for the JARVIS approval UI."""
    model = build_self_model()
    items: list[dict[str, Any]] = []
    for entry in _pending_packages(model):
        package_id = entry["package_id"]
        package_path = PACKAGE_DIR / f"{package_id}.json"
        detail: dict[str, Any] = dict(entry)
        if package_path.is_file() and not package_path.is_symlink():
            try:
                raw = json.loads(package_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                raw = {}
            if isinstance(raw, dict):
                val = raw.get("validation") if isinstance(raw.get("validation"), dict) else {}
                checks = val.get("checks") if isinstance(val.get("checks"), list) else []
                detail.update({
                    "summary": raw.get("summary", ""),
                    "rationale": raw.get("rationale", ""),
                    "risks": raw.get("risks", []),
                    "rollback": raw.get("rollback", ""),
                    "patch": str(raw.get("patch", ""))[:32_768],
                    "created_utc": raw.get("created_utc", ""),
                    "validation_status": val.get("status", "unknown"),
                    "validation_runner": val.get("runner", ""),
                    "validation_checks": [
                        {"name": c.get("name"), "status": c.get("status")}
                        for c in checks if isinstance(c, dict)
                    ],
                })
        items.append(detail)
    return items


def build_decision(*, goal: str | None = None) -> dict[str, Any]:
    """Choose one program-level action from current evidence, without side effects."""
    model = build_self_model()
    pending = _pending_packages(model)
    if pending:
        stale = [item["package_id"] for item in pending if not item["applicable"]]
        return {
            "brain_version": "executive-coordinator-v1",
            "status": "owner_review_required" if not stale else "owner_review_required_package_stale",
            "action": "review_candidate_package",
            "reason": ("A validated candidate is waiting for the single owner decision to apply it."
                       if not stale else "A previously validated package is no longer applicable; review or archive it before generating another candidate."),
            "packages": pending,
            "goal": None,
            "owner_approval_point": "Apply one exact package by approving its displayed patch SHA-256.",
        }

    components = model["architecture"]["self_repair_components"]
    if not all(components.get(key) for key in
               ("candidate_agent", "restricted_modal_runner", "owner_approval_package")):
        return {
            "brain_version": "executive-coordinator-v1", "status": "blocked_incomplete_system",
            "action": "complete_self_repair_foundation",
            "reason": "A required candidate, isolated validator, or approval-package component is missing.",
            "goal": None, "packages": [],
        }

    if isinstance(goal, str):
        selected_goal = goal.strip()
    elif components.get("first_end_to_end_run_verified"):
        selected_goal = (
            "Expand the visible synthetic tool-recovery pilot into a reproducible, "
            "independently scored general-capability benchmark for reasoning, planning, "
            "memory, transfer, and tool use; report baselines, uncertainty, failure cases, "
            "and limits without using held-back Solaceo AI data."
        )
    else:
        selected_goal = model["program_level_priority"]["goal"]
    if not 12 <= len(selected_goal) <= 1000:
        raise ValueError("Goal must contain 12 to 1000 characters.")
    provider_setting = _setting("SOLACEO_LLM_PROVIDER", "auto").lower()
    model_backend = ("Claude API configured" if provider_setting == "claude"
                    or (provider_setting == "auto" and _setting("ANTHROPIC_API_KEY"))
                    else "loopback Ollama; availability is checked when work is run")
    return {
        "brain_version": "executive-coordinator-v1",
        "status": "ready_to_work",
        "action": "prepare_and_validate_candidate",
        "reason": ("The self-model has no integrity-checked successful self-repair package yet; the brain is prioritizing a first isolated candidate run."
                   if not components.get("first_end_to_end_run_verified")
                   else "The first self-repair package has passed validation; the next gap is a broad, independent general-capability benchmark beyond the visible tool-recovery pilot."),
        "goal": selected_goal,
        "packages": [],
        "model_backend": model_backend,
        "owner_approval_point": "No approval is requested for this bounded candidate run. A separate approval is required only to apply a resulting package.",
    }


def execute_one_cycle(decision: dict[str, Any], *, provider_choice: str = "auto") -> dict[str, Any]:
    """Perform one bounded candidate cycle with durable checkpointing and memory logging."""
    if decision.get("action") != "prepare_and_validate_candidate":
        return decision
    provider: Any | None = None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    task_id = f"brain-{stamp}"
    try:
        if provider_choice == "claude" or (provider_choice == "auto" and _setting("ANTHROPIC_API_KEY")):
            provider = ClaudeCodingProvider.from_project_config()
        else:
            provider = OllamaProposalProvider.from_project_config()
            health = provider.health()
            if health.get("model_available") is not True:
                return {**decision, "status": "blocked_model_unavailable",
                        "reason": "The configured loopback Ollama model is not available."}
        durable_runtime.create_task(
            task_id,
            decision["goal"],
            ["prepare_and_validate"],
            assumptions=[f"provider={getattr(provider, 'provider_id', provider_choice)}"],
            max_steps=4,
            max_cost_usd=5.0,
        )
        final_state = durable_runtime.run_durable_plan(
            task_id,
            [
                durable_runtime.DurableStep(
                    name="prepare_and_validate",
                    handler=lambda _ctx: prepare_validated(decision["goal"], provider=provider),
                    idempotency_key=f"{task_id}-prepare",
                    idempotent=False,
                    max_retries=0,
                )
            ],
        )
        if final_state["status"] != "completed":
            raise ValueError(final_state.get("last_error") or "Durable task did not complete.")
        outcome = final_state["context"]["prepare_and_validate"]
        grounded_memory.record_memory(
            kind="episode" if outcome.get("status") == "awaiting_owner_approval" else "failure",
            topic_key=f"brain-cycle/{stamp.lower()}",
            claim=f"Cycle {task_id} for goal '{decision['goal'][:120]}' finished with status={outcome.get('status')}.",
            provenance=f"runtime_state/tasks/{task_id}.json",
            confidence=0.98,
            scope="research_public",
        )
    except (OSError, ValueError) as exc:
        detail = " ".join(str(exc).split())
        api_key = _setting("ANTHROPIC_API_KEY")
        if api_key:
            detail = detail.replace(api_key, "[redacted]")
        try:
            grounded_memory.record_memory(
                kind="failure",
                topic_key=f"brain-cycle/{stamp.lower()}",
                claim=f"Cycle {task_id} stopped safely ({type(exc).__name__}): {detail[:240]}",
                provenance=f"runtime_state/tasks/{task_id}.json",
                confidence=0.95,
                scope="research_public",
            )
        except ValueError:
            pass
        failed = {**decision, "status": "work_failed", "durable_task_id": task_id,
                  "reason": f"Candidate work stopped safely ({type(exc).__name__}): {detail[:400]}"}
        if provider is not None and hasattr(provider, "budget_report"):
            failed["claude_api_usage"] = provider.budget_report()
        return failed
    return {**decision, "status": outcome.get("status", "work_finished"),
            "durable_task_id": task_id, "result": outcome}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Solaceo Autonomous central brain: choose or run one bounded next action")
    parser.add_argument("--goal", help="Optional program-level goal for this one candidate cycle")
    parser.add_argument("--execute", action="store_true",
                        help="Run one bounded candidate cycle; never apply a package")
    parser.add_argument("--provider", choices=("auto", "claude", "local"), default="auto",
                        help="Model provider for candidate work (default: Claude when configured, otherwise local Ollama)")
    parser.add_argument("--out", type=Path, help="Optional new JSON decision file; refuses to overwrite")
    args = parser.parse_args(argv)
    try:
        decision = build_decision(goal=args.goal)
        if args.execute:
            decision = execute_one_cycle(decision, provider_choice=args.provider)
    except (OSError, ValueError) as exc:
        parser.error(f"Brain could not build a safe decision: {type(exc).__name__}.")
    rendered = json.dumps(decision, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if args.out:
        if args.out.exists() or args.out.is_symlink():
            parser.error("--out must be a new path; refusing to overwrite.")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(rendered)
    print(rendered, end="")
    return 0 if decision.get("status") in {"ready_to_work", "owner_review_required"} else 2


if __name__ == "__main__":
    raise SystemExit(main())

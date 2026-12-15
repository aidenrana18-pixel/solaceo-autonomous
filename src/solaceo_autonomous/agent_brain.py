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
from .self_repair_agent import SelfRepairError, prepare_validated, prepare_validated_durable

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


def cancel_brain_task(task_id: str) -> dict[str, Any]:
    """Request cooperative cancellation of a durable brain task by ID."""
    return durable_runtime.request_cancel(task_id)


def brain_telemetry() -> dict[str, Any]:
    """Return read-only pending approvals, durable tasks, and grounded memory telemetry."""
    mem = grounded_memory.retrieve_memories(
        "",
        allowed_scopes={"research_public", "research_internal"},
        limit=12,
    )
    skills = grounded_memory.retrieve_skills("", limit=8)
    tasks = durable_runtime.list_tasks()[:10]
    return {
        "approvals": pending_approval_details(),
        "tasks": tasks,
        "memory": {
            "count": mem["count"],
            "stale_rejected": mem["stale_rejected"],
            "has_conflicts": mem["has_conflicts"],
            "conflicts": mem["conflicts"],
            "skills_count": skills["count"],
            "recent": [
                {
                    "memory_id": e["memory_id"],
                    "kind": e["kind"],
                    "topic_key": e["topic_key"],
                    "claim": e["claim"][:200],
                    "provenance": e["provenance"],
                    "scope": e["scope"],
                    "status": e["effective_status"],
                }
                for e in mem["entries"][:8]
            ],
        },
    }


def _goal_from_benchmark_evidence(results_dir: Path = REPO_ROOT / "benchmarks" / "results") -> tuple[str, str]:
    """Select a targeted goal from development-only benchmark reports (never held_back)."""
    top_failure: tuple[int, str, str] | None = None
    worst_cal: tuple[float, str] | None = None
    highest_calls: tuple[float, str] | None = None

    if results_dir.is_dir() and not results_dir.is_symlink():
        for path in sorted(results_dir.glob("*.json")):
            if path.is_symlink() or not path.is_file() or "held_back" in path.name:
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            reports = data.get("reports") if isinstance(data.get("reports"), dict) else {}
            for key, rep in reports.items():
                if not isinstance(rep, dict) or rep.get("split") != "development":
                    continue
                if rep.get("claim_level") != "model_agent_evaluation":
                    continue
                suite_id = str(rep.get("suite_id", key))
                taxonomy = rep.get("failure_taxonomy") if isinstance(rep.get("failure_taxonomy"), dict) else {}
                for tag, info in taxonomy.items():
                    cnt = int(info.get("count", 0)) if isinstance(info, dict) else 0
                    if cnt > 0 and (top_failure is None or cnt > top_failure[0]):
                        top_failure = (cnt, str(tag), suite_id)
                cal = rep.get("calibration") if isinstance(rep.get("calibration"), dict) else {}
                gap = cal.get("abs_calibration_gap")
                if isinstance(gap, (int, float)) and (worst_cal is None or float(gap) > worst_cal[0]):
                    worst_cal = (float(gap), suite_id)
                mean_calls = rep.get("overall", {}).get("mean_tool_calls")
                if isinstance(mean_calls, (int, float)) and (highest_calls is None or float(mean_calls) > highest_calls[0]):
                    highest_calls = (float(mean_calls), suite_id)

    if top_failure is not None:
        cnt, tag, suite_id = top_failure
        return (
            f"Reduce {tag} failures ({cnt} observed) in development suite {suite_id} while preserving task success and held-back isolation.",
            f"Selected from development failure_taxonomy in {suite_id} (top failure tag: {tag}, count={cnt}).",
        )
    if worst_cal is not None and worst_cal[0] > 0.05:
        gap, suite_id = worst_cal
        return (
            f"Improve confidence calibration (current abs_calibration_gap={gap:.4f} on {suite_id}) and step efficiency in the agent benchmark adapters without touching held-back data.",
            f"Selected from development calibration telemetry on {suite_id} (abs_calibration_gap={gap:.4f}).",
        )
    if highest_calls is not None and highest_calls[0] > 10.0:
        calls, suite_id = highest_calls
        return (
            f"Reduce mean tool calls on long-horizon development tasks (currently {calls:.2f} on {suite_id}) via grounded memory retrieval without regressing accuracy.",
            f"Selected from development efficiency telemetry on {suite_id} (mean_tool_calls={calls:.2f}).",
        )
    return (
        "Improve agent efficiency, confidence calibration, and memory-backed planning across general benchmark development suites without touching held-back data.",
        "First self-repair package is verified and general benchmark suites exist; targeting efficiency and calibration improvements.",
    )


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

    selection_reason = (
        "The self-model has no integrity-checked successful self-repair package yet; the brain is prioritizing a first isolated candidate run."
    )
    if isinstance(goal, str):
        selected_goal = goal.strip()
        selection_reason = "Using explicitly supplied program-level goal."
    elif components.get("first_end_to_end_run_verified"):
        selected_goal, selection_reason = _goal_from_benchmark_evidence()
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
        "reason": selection_reason,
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
        outcome = prepare_validated_durable(decision["goal"], task_id=task_id, provider=provider)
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

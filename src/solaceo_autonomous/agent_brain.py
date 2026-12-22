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
import math
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import claim_schema, durable_runtime, grounded_memory, improvement_package, run_provenance
from .continuous import kill_switch_engaged
from .planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider, OllamaProposalProvider, _setting
from .self_model import REPO_ROOT, build_self_model
from .self_repair_agent import SelfRepairError, prepare_validated, prepare_validated_durable

RAW_AGENT_ID = f"anthropic-claude:{CHEAPEST_CLAUDE_MODEL}"
UNIFIED_AGENT_ID = f"{RAW_AGENT_ID}+unified-adaptive"
APPROVAL_DIR = REPO_ROOT / improvement_package.APPROVAL_DIR_NAME
PACKAGE_DIR = REPO_ROOT / "improvement_packages"
_SUITE_VERSION_RE = re.compile(r"^(?P<base>.+)-v(?P<version>[1-9]\d*)$")
_DEFAULT_BENCHMARK_GOAL = (
    "Improve agent efficiency, confidence calibration, and memory-backed planning across general benchmark development suites without touching held-back data."
)
_NO_SIGNAL_REASON = (
    "No current verified development model report provides a stronger targeted signal; using the general capability program priority."
)


def claim_verification_enabled() -> bool:
    """Reasoning-claim verification is off unless SOLACEO_VERIFY_CLAIMS is on/1/true."""
    return _setting("SOLACEO_VERIFY_CLAIMS", "off").strip().lower() in {"on", "1", "true"}


# Only modes backed by a gain on tasks we did not write (BIG-Bench Hard logic, 120 fresh
# items, 104 -> 120, 0 wrong claims accepted) are allowed through. Posterior and network
# claims stay out: the network trial showed no gain, because the checker cannot see a
# model mis-copying the problem into its tables.
# Elimination is left out: it was only tried on 8 hand-written problems. Every BBH item
# used entailment claims; contradiction shares the same truth-table checker.
LOGIC_MODES = frozenset({"entailment", "contradiction"})


def verify_claim(claim: Any, *, enabled: bool | None = None) -> dict[str, Any] | None:
    """Optional check of a model's structured logic claim (Phase 2, off by default).

    Returns None when disabled, so callers cannot mistake "not checked" for "passed".
    When enabled, a claim outside LOGIC_MODES gets status "not_checked", never "verified".
    Cycles call it through `verify_logic_claims`.
    """
    if not (claim_verification_enabled() if enabled is None else enabled):
        return None
    mode = claim.get("mode") if isinstance(claim, dict) else None
    if mode not in LOGIC_MODES:
        return {"schema": claim_schema.SCHEMA_VERSION, "status": "not_checked",
                "reason": f"mode {mode!r} is outside the measured logic modes", "witness": None}
    verdict = claim_schema.verify_claim(claim)
    return {"schema": claim_schema.SCHEMA_VERSION, "status": verdict.status,
            "reason": verdict.reason, "witness": verdict.witness}


def checked_logic_answer(call: Any, problem: str, *, enabled: bool | None = None, retries: int = 1) -> dict[str, Any] | None:
    """Ask a model for a logic claim, verify it, retry once on a refutation.

    `call(prompt)` returns the model's raw JSON text. Returns None when disabled.
    Otherwise {"accepted": bool, "claim": ..., "attempts": n, "status": ..., "reason": ...};
    `accepted` is True only for a verified claim in LOGIC_MODES. Nothing in the cycle calls
    this yet: no cycle step produces a reasoning problem. It is the entry point for one.
    """
    if not (claim_verification_enabled() if enabled is None else enabled):
        return None
    from . import claim_prompt
    result = claim_prompt.solve(call, problem, None, retries=retries)
    final = result["final"]
    verdict = verify_claim(final["claim"], enabled=True) if final["claim"] else None
    accepted = bool(verdict and verdict["status"] == "verified")
    return {"accepted": accepted, "claim": final["claim"], "attempts": len(result["attempts"]),
            "status": verdict["status"] if verdict else final["status"],
            "reason": verdict["reason"] if verdict else final["reason"]}


LOGIC_CLAIM_MODES = LOGIC_MODES  # one list: the modes with an external measured gain


def verify_logic_claims(claims: Any, *, enabled: bool | None = None) -> list[dict[str, Any]] | None:
    """Check the logic claims a cycle produced. None when disabled or when there are none.

    Each entry carries the claim's mode and verdict. Claims in other modes are reported as
    `skipped_mode`, never as passed. A malformed list is one `unverifiable` entry.
    """
    if not (claim_verification_enabled() if enabled is None else enabled) or claims in (None, []):
        return None
    if not isinstance(claims, list):
        return [{"mode": None, "status": "unverifiable", "reason": "reasoning_claims must be a list"}]
    out = []
    for claim in claims[:20]:
        mode = claim.get("mode") if isinstance(claim, dict) else None
        if mode not in LOGIC_CLAIM_MODES:
            out.append({"mode": mode, "status": "skipped_mode", "reason": "only logic claims are checked"})
            continue
        checked = verify_claim(claim, enabled=True)
        out.append({"mode": mode, **{k: checked[k] for k in ("status", "reason")}})
    return out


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
        detail: dict[str, Any] = {"changed_paths": [], **entry}
        if package_path.is_file() and not package_path.is_symlink():
            try:
                raw = json.loads(package_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                raw = {}
            if isinstance(raw, dict):
                patch = str(raw.get("patch", ""))
                detail["patch_truncated"] = len(patch) > 32_768
                if detail["patch_truncated"]:
                    detail["applicable"] = False
                    detail["reason"] = "Review the complete patch through the local package CLI."
                val = raw.get("validation") if isinstance(raw.get("validation"), dict) else {}
                checks = val.get("checks") if isinstance(val.get("checks"), list) else []
                detail.update({
                    "summary": raw.get("summary", ""),
                    "rationale": raw.get("rationale", ""),
                    "risks": raw.get("risks", []),
                    "rollback": raw.get("rollback", ""),
                    "patch": patch[:32_768],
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


def pause_brain_task(task_id: str) -> dict[str, Any]:
    """Request cooperative pause of a durable brain task by ID."""
    if not isinstance(task_id, str) or not task_id.startswith("brain-"):
        raise ValueError("Brain task pause requires a 'brain-' task ID.")
    return durable_runtime.request_pause(task_id)


def _receipt_status(package: Any) -> str:
    """Resolve the checkpoint's original pending status without exposing owner notes."""
    pending, unknown = "awaiting_owner_approval", "decision_unverified"
    package_id = package.get("package_id") if isinstance(package, dict) else None
    if not isinstance(package_id, str) or not re.fullmatch(r"improvement-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{12}", package_id):
        return pending  # Legacy checkpoints may lack a package reference.
    applied = APPROVAL_DIR / f"{package_id}.json"
    rejected = APPROVAL_DIR / f"{package_id}.rejected.json"
    try:
        if (APPROVAL_DIR.is_symlink() or applied.is_symlink() or rejected.is_symlink()
                or (APPROVAL_DIR.exists() and APPROVAL_DIR.stat().st_mode & 0o077)):
            return unknown
        decisions = [path for path in (applied, rejected) if path.exists()]
        if not decisions:
            return pending
        if len(decisions) != 1:
            return unknown
        path = decisions[0]
        if not path.is_file() or path.stat().st_size > 100_000 or path.stat().st_mode & 0o077:
            return unknown
        record = json.loads(path.read_bytes())
        if not isinstance(record, dict) or record.get("package_id") != package_id:
            return unknown
        if path == rejected:
            return "rejected_by_owner" if record.get("status") == "rejected_by_owner" else unknown
        if (record.get("schema_version") == "solaceo-improvement-approval-v1"
                and record.get("approval_method") == "explicit_cli_patch_sha256"
                and record.get("apply_status") == "approved_and_applied"
                and record.get("approved_digest") == record.get("patch_sha256")
                and all(isinstance(package.get(k), str) and re.fullmatch("[a-f0-9]{64}", package[k])
                        and record.get(k) == package[k] for k in ("patch_sha256", "package_sha256"))):
            return "approved_and_applied"
    except (OSError, ValueError, RecursionError):
        pass
    return unknown


def improvement_history(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Project the five most recent brain checkpoints onto a small receipt schema."""
    history = []
    for task in tasks:
        task_id = task.get("task_id")
        if not isinstance(task_id, str) or not task_id.startswith("brain-"):
            continue
        try:
            state = durable_runtime.load_task(task_id)
            updated = datetime.fromisoformat(state["updated_utc"])
            context = state["context"]
            first = context.get("draft_and_validate_1", {}).get("normalized", {})
            final = context.get("finalize_or_retry", {})
            failed = sorted({
                check["name"] for report in (first, final.get("validation", {}))
                for check in report.get("checks", [])
                if check.get("status") == "failed"
                and check.get("name") in {"git_apply_check", "git_apply", "compileall", "pytest"}
            })
            status = state["status"]
            if status not in durable_runtime.VALID_STATUSES or updated.tzinfo is None:
                continue
            if status == "completed" and final.get("status") in {"candidate_rejected", "awaiting_owner_approval"}:
                status = final["status"]
                if status == "awaiting_owner_approval":
                    status = _receipt_status(final.get("package"))
            # New multi-cycle providers share their budget across attempts.
            # Legacy checkpoints only contain the single-cycle provider total.
            spent = (final["cycle_spent_usd"] if "cycle_spent_usd" in final
                     else final.get("claude_api_usage", {}).get("spent_usd"))
            if type(spent) not in {int, float} or not math.isfinite(spent) or spent < 0:
                spent = None
            history.append({
                "task_id": task_id,
                "status": status,
                "updated_utc": updated.astimezone(timezone.utc).isoformat(),
                "attempts": len(final.get("attempts", [])) or int(bool(first)),
                "spent_usd": spent,
                "failed_checks": failed,
            })
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            # A damaged checkpoint must not hide unrelated receipts and approvals.
            continue
        if len(history) == 5:
            break
    return history


def brain_telemetry() -> dict[str, Any]:
    """Return read-only pending approvals, durable tasks, and grounded memory telemetry."""
    mem = grounded_memory.retrieve_memories(
        "",
        allowed_scopes={"research_public", "research_internal"},
        limit=12,
    )
    skills = grounded_memory.retrieve_skills("", limit=12)
    all_skills = grounded_memory.retrieve_memories(
        "",
        allowed_scopes={"research_public", "research_internal"},
        kinds={"skill"},
        include_stale=True,
        limit=32,
    )
    pruned_count = sum(1 for e in all_skills["entries"] if e.get("effective_status") == "superseded")
    tasks = sorted(durable_runtime.list_tasks(), key=lambda task: str(task.get("updated_utc", "")), reverse=True)
    return {
        "approvals": pending_approval_details(),
        "tasks": tasks[:10],
        "improvement_history": improvement_history(tasks),
        "memory": {
            "count": mem["count"],
            "stale_rejected": mem["stale_rejected"],
            "has_conflicts": mem["has_conflicts"],
            "conflicts": mem["conflicts"],
            "skills_count": skills["count"],
            "pruned_skills_count": pruned_count,
            "active_skills": [str(e.get("topic_key", "")) for e in skills["entries"]],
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


def _suite_base_and_version(suite_id: str) -> tuple[str, int]:
    match = _SUITE_VERSION_RE.fullmatch(suite_id)
    if match is None:
        return suite_id, 0
    return match.group("base"), int(match.group("version"))


def _goal_from_benchmark_evidence(
    results_dir: Path = REPO_ROOT / "benchmarks" / "results",
    *,
    require_signature: bool = False,
) -> tuple[str, str]:
    """Select a goal only from current, integrity-checked development model reports."""
    latest_by_key: dict[tuple[str, str], tuple[datetime, dict[str, Any]]] = {}
    now = datetime.now(timezone.utc)
    if results_dir.is_dir() and not results_dir.is_symlink():
        for path in sorted(results_dir.glob("*.json")):
            if path.is_symlink() or not path.is_file() or any(
                marker in path.name.lower() for marker in ("held_back", "held-back", "holdout")
            ):
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            try:
                if run_provenance.verify_payload(data) == "invalid":
                    continue
            except run_provenance.ProvenanceError:
                continue
            reports = data.get("reports") if isinstance(data.get("reports"), dict) else {}
            for key, rep in reports.items():
                try:
                    metadata = grounded_memory._validate_development_report(
                        rep,
                        role="program goal evidence",
                        require_signature=require_signature,
                    )
                    stamp = grounded_memory._parse_iso(rep["created_utc"])
                except (grounded_memory.GroundedMemoryError, KeyError, TypeError, ValueError):
                    continue
                if stamp > now + timedelta(minutes=5) or now - stamp > timedelta(days=90):
                    continue
                suite_id = metadata["suite_id"]
                agent_id = str(rep["agent_id"])
                pair = (suite_id, agent_id)
                if pair not in latest_by_key or stamp >= latest_by_key[pair][0]:
                    latest_by_key[pair] = (stamp, rep)

    # Versioned suites (<base>-v<N>) supersede unversioned <base> and lower <N> reports.
    max_version_by_base: dict[str, int] = {}
    for suite_id, _agent_id in latest_by_key:
        base, version = _suite_base_and_version(suite_id)
        if version > max_version_by_base.get(base, -1):
            max_version_by_base[base] = version

    active_entries = [
        (suite_id, rep)
        for (suite_id, _agent_id), (_stamp, rep) in latest_by_key.items()
        if _suite_base_and_version(suite_id)[1] == max_version_by_base[_suite_base_and_version(suite_id)[0]]
    ]

    # Direct signed goal selection toward the target strategy when it has a current report.
    # Use the signed target identity, never the bundle's free-form display keys.
    if require_signature:
        target_suites = {sid for sid, report in active_entries if report["agent_id"] == UNIFIED_AGENT_ID}
        active_entries = [
            (sid, report) for sid, report in active_entries
            if sid not in target_suites or report["agent_id"] == UNIFIED_AGENT_ID
        ]

    top_failure: tuple[int, str, str] | None = None
    worst_cal: tuple[float, str] | None = None
    highest_calls: tuple[float, str] | None = None
    for suite_id, rep in active_entries:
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
    return (_DEFAULT_BENCHMARK_GOAL, _NO_SIGNAL_REASON)


def _claim_summary(checks: Any) -> str:
    if not checks:
        return ""
    counts: dict[str, int] = {}
    for c in checks:
        counts[c.get("status", "?")] = counts.get(c.get("status", "?"), 0) + 1
    return " Logic claims: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())) + "."


def build_decision(
    *,
    goal: str | None = None,
    require_signature: bool = False,
    use_benchmark_evidence: bool | None = None,
) -> dict[str, Any]:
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

    package_evidence_available = bool(components.get("passing_package_currently_discoverable"))
    selection_reason = (
        "No currently discoverable passing package artifact is available to verify; the brain is prioritizing measured capability improvements without claiming that no earlier run passed."
    )
    if isinstance(goal, str):
        selected_goal = goal.strip()
        selection_reason = "Using explicitly supplied program-level goal."
    elif use_benchmark_evidence is False:
        selected_goal = model["program_level_priority"]["goal"]
    elif use_benchmark_evidence is True or require_signature:
        selected_goal, selection_reason = _goal_from_benchmark_evidence(require_signature=require_signature)
        if selected_goal == _DEFAULT_BENCHMARK_GOAL:
            selected_goal = model["program_level_priority"]["goal"]
            if require_signature:
                selection_reason = (
                    "No current signed development model report provides a stronger targeted signal; "
                    "using the program-level priority from the self-model."
                )
            elif not package_evidence_available:
                selection_reason = (
                    "No currently discoverable passing package artifact or targeted development benchmark "
                    "signal is available; using the program-level priority from the self-model."
                )
    elif package_evidence_available:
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


def _run_cycle_lifecycle(
    decision: dict[str, Any],
    *,
    task_id: str,
    provider_choice: str = "auto",
    provider: Any | None = None,
    resume: bool = False,
    effect_target: str | None = None,
) -> dict[str, Any]:
    if kill_switch_engaged():
        stopped = {**decision, "status": "stopped", "reason": "kill_switch_engaged"}
        if resume:
            stopped["durable_task_id"] = task_id
        return stopped
    if provider is None and provider_choice not in {"auto", "claude", "local"}:
        raise ValueError("Provider choice must be auto, claude, or local.")
    try:
        if provider is None:
            use_claude = provider_choice == "claude" or (
                provider_choice == "auto" and bool(_setting("ANTHROPIC_API_KEY"))
            )
            provider = (ClaudeCodingProvider if use_claude else OllamaProposalProvider).from_project_config()
        if hasattr(provider, "health"):
            health = provider.health()
            if health.get("model_available") is not True:
                blocked = {
                    **decision,
                    "status": "blocked_model_unavailable",
                    "reason": "The configured loopback Ollama model is not available.",
                }
                if resume:
                    blocked["durable_task_id"] = task_id
                return blocked
        extra = {"effect_target": effect_target} if effect_target is not None else {}
        outcome = prepare_validated_durable(decision["goal"], task_id=task_id, provider=provider, **extra)
        result = {
            **decision,
            "status": outcome.get("status", "work_finished"),
            "durable_task_id": task_id,
            "result": outcome,
        }
        if resume:
            result["resumed"] = True
        checks = verify_logic_claims(outcome.get("reasoning_claims") if isinstance(outcome, dict) else None)
        if checks is not None:
            result["claim_verification"] = checks
    except (OSError, ValueError) as exc:
        detail = " ".join(str(exc).split())
        api_key = _setting("ANTHROPIC_API_KEY")
        if api_key:
            detail = detail.replace(api_key, "[redacted]")
        result = {
            **decision,
            "status": "work_failed",
            "durable_task_id": task_id,
            "reason": f"Candidate work stopped safely ({type(exc).__name__}): {detail[:400]}",
        }
        if resume:
            result["resumed"] = True
        if provider is not None and hasattr(provider, "budget_report"):
            result["claude_api_usage"] = provider.budget_report()

    suffix = task_id.removeprefix("brain-").lower()[:70]
    if resume:
        resume_stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f") + "-" + secrets.token_hex(3)
        topic_key = f"brain-cycle/{suffix}-resume-{resume_stamp}"
    else:
        topic_key = f"brain-cycle/{suffix}"
    try:
        grounded_memory.record_memory(
            kind="episode" if result["status"] in {"awaiting_owner_approval", "interrupted"} else "failure",
            topic_key=topic_key,
            claim=(f"Cycle {task_id} {'resumed and ' if resume else ''}finished with status={result['status']}."
                   + _claim_summary(result.get("claim_verification"))),
            provenance=f"runtime_state/tasks/{task_id}.json",
            confidence=0.98,
            scope="research_public",
            observed_utc=datetime.now(timezone.utc).isoformat(),
        )
    except (OSError, ValueError):
        result["memory_warning"] = "The cycle receipt could not be added to research memory."
    return result


def execute_one_cycle(
    decision: dict[str, Any],
    *,
    provider_choice: str = "auto",
    provider: Any | None = None,
    effect_target: str | None = None,
) -> dict[str, Any]:
    """Perform one bounded candidate cycle with durable checkpointing and memory logging."""
    if decision.get("action") != "prepare_and_validate_candidate":
        return decision
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + secrets.token_hex(6)
    task_id = f"brain-{stamp}"
    return _run_cycle_lifecycle(
        decision,
        task_id=task_id,
        provider_choice=provider_choice,
        provider=provider,
        resume=False,
        effect_target=effect_target,
    )


def resume_brain_task(
    task_id: str,
    *,
    provider_choice: str = "auto",
    provider: Any | None = None,
) -> dict[str, Any]:
    """Resume an interrupted durable brain task with full cycle lifecycle checks."""
    if not isinstance(task_id, str) or not task_id.startswith("brain-"):
        raise ValueError("Brain task resume requires a 'brain-' task ID.")
    state = durable_runtime.load_task(task_id)
    if state.get("status") != "interrupted":
        raise ValueError(
            f"Task {task_id!r} cannot be resumed because status is {state.get('status')!r}, not 'interrupted'."
        )
    goal = state.get("goal")
    if not isinstance(goal, str) or not 4 <= len(goal.strip()) <= 2000:
        raise ValueError("Interrupted task goal must contain 4 to 2000 characters.")
    provider_setting = _setting("SOLACEO_LLM_PROVIDER", "auto").lower()
    model_backend = (
        "Claude API configured"
        if provider_choice == "claude"
        or (provider_choice == "auto" and (provider_setting == "claude" or _setting("ANTHROPIC_API_KEY")))
        else "loopback Ollama; availability is checked when work is run"
    )
    decision = {
        "brain_version": "executive-coordinator-v1",
        "status": "ready_to_work",
        "action": "prepare_and_validate_candidate",
        "reason": f"Resuming interrupted durable brain task {task_id}.",
        "goal": goal.strip(),
        "packages": [],
        "model_backend": model_backend,
        "owner_approval_point": (
            "No approval is requested for this bounded candidate run. "
            "A separate approval is required only to apply a resulting package."
        ),
    }
    return _run_cycle_lifecycle(
        decision,
        task_id=task_id,
        provider_choice=provider_choice,
        provider=provider,
        resume=True,
    )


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
    return 0 if decision.get("status") in {
        "ready_to_work", "owner_review_required", "awaiting_owner_approval",
    } else 2


if __name__ == "__main__":
    raise SystemExit(main())

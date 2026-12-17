"""Run bounded improvement cycles with a shared provider and a mandatory review stop.

The default CLI previews the next decision. Only --execute can start paid work.
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import re
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

from . import agent_brain as brain
from . import grounded_memory, run_provenance, skill_review
from .continuous import kill_switch_engaged
from .self_repair_agent import _archive_tree_sha256, build_source_archive, configured_provider

DEV_EVAL_SUITE = "benchmarks/general_capability/general_suite_dev_v1.json"
_FORBIDDEN_EVAL_MARKERS = ("held_back", "held-back", "holdout", "validation")


def _validate_eval_suite(suite: str | None) -> str:
    if suite is None:
        return DEV_EVAL_SUITE
    if not isinstance(suite, str) or not suite.strip() or suite != suite.strip():
        raise ValueError("Evaluation suite must be a valid relative path.")
    if "\\" in suite or "\x00" in suite:
        raise ValueError("Evaluation suite path contains unsafe characters.")
    rel = PurePosixPath(suite)
    if (
        rel.is_absolute()
        or rel.as_posix() != suite
        or any(part in {"", ".", ".."} for part in rel.parts)
        or rel.parts[:2] != ("benchmarks", "general_capability")
        or rel.suffix != ".json"
    ):
        raise ValueError("Evaluation suite must be a JSON suite under benchmarks/general_capability/.")
    lower = suite.casefold()
    if any(marker in lower for marker in _FORBIDDEN_EVAL_MARKERS):
        raise ValueError("evaluate_dev prohibits held-back, holdout, and validation suites.")
    return suite


def _build_decision(goal: str | None) -> dict[str, Any]:
    if goal is not None:
        return brain.build_decision(goal=goal)
    fn = brain.build_decision
    target = getattr(fn, "side_effect", None) if callable(getattr(fn, "side_effect", None)) else fn
    try:
        params = inspect.signature(target).parameters
    except (TypeError, ValueError):
        params = {}
    kwargs: dict[str, Any] = {"goal": goal}
    accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if accepts_kwargs or "require_signature" in params:
        kwargs["require_signature"] = True
    if accepts_kwargs or "use_benchmark_evidence" in params:
        kwargs["use_benchmark_evidence"] = True
    return fn(**kwargs)


def _research_stage(goal: str) -> dict[str, Any]:
    try:
        memories = grounded_memory.retrieve_memories(
            goal,
            allowed_scopes={"research_public"},
            limit=4,
        )
        skills = grounded_memory.retrieve_skills(goal, limit=4)
    except (OSError, ValueError) as exc:
        return {"memory_ids": [], "skill_topics": [], "count": 0, "warning": type(exc).__name__}

    mem_entries = memories.get("entries", []) if isinstance(memories, dict) else []
    skill_entries = skills.get("entries", []) if isinstance(skills, dict) else []
    memory_ids = [
        str(entry["memory_id"])
        for entry in mem_entries
        if isinstance(entry, dict) and isinstance(entry.get("memory_id"), str)
    ][:4]
    skill_topics = [
        str(entry["topic_key"])
        for entry in skill_entries
        if isinstance(entry, dict) and isinstance(entry.get("topic_key"), str)
    ][:4]
    return {
        "memory_ids": memory_ids,
        "skill_topics": skill_topics,
        "count": len(memory_ids) + len(skill_topics),
    }


def _extract_patch_from_package(package: Any) -> str | None:
    if not isinstance(package, dict):
        return None
    patch = package.get("patch")
    if isinstance(patch, str) and patch.strip():
        return patch
    package_path = package.get("package_path")
    if isinstance(package_path, str) and package_path:
        path = Path(package_path)
        if path.is_file() and not path.is_symlink():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                return None
            if isinstance(loaded, dict) and isinstance(loaded.get("patch"), str) and loaded["patch"].strip():
                return loaded["patch"]
    return None


def _evaluate_candidate_dev(
    package: Any,
    *,
    root: Path | None = None,
    suite: str = DEV_EVAL_SUITE,
) -> dict[str, Any]:
    validated_suite = _validate_eval_suite(suite)
    patch_text = _extract_patch_from_package(package)
    if patch_text is None:
        return {"status": "skipped", "reason": "no_staged_package"}
    repo_root = root or brain.REPO_ROOT
    runner = repo_root / "scripts" / "modal" / "solaceo_self_repair_runner.py"
    if runner.is_symlink() or not runner.is_file():
        return {
            "status": "failed",
            "ok": False,
            "suite": validated_suite,
            "reason": "The dedicated Modal self-repair validator is missing.",
        }
    try:
        snapshot, archive_sha = build_source_archive(repo_root)
        patch_sha = hashlib.sha256(patch_text.encode("utf-8")).hexdigest()
        expected_base_sha = _archive_tree_sha256(snapshot)
        with tempfile.TemporaryDirectory(prefix="solaceo-eval-dev-") as temporary:
            temp = Path(temporary)
            snapshot_path = temp / "source.zip"
            patch_path = temp / "candidate.diff"
            report_path = temp / "evaluation.json"
            snapshot_path.write_bytes(snapshot)
            patch_path.write_text(patch_text, encoding="utf-8")
            command = [
                "modal",
                "run",
                str(runner),
                "--source-archive",
                str(snapshot_path),
                "--patch-file",
                str(patch_path),
                "--out",
                str(report_path),
                "--evaluate-dev",
                "--evaluate-suite",
                validated_suite,
            ]
            completed = subprocess.run(
                command,
                cwd=repo_root,
                capture_output=True,
                text=True,
                timeout=1200,
                check=False,
                shell=False,
            )
            if not report_path.is_file() or report_path.is_symlink():
                return {
                    "status": "failed",
                    "ok": False,
                    "suite": validated_suite,
                    "reason": "Modal dev evaluation returned no report.",
                }
            report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
        return {
            "status": "failed",
            "ok": False,
            "suite": validated_suite,
            "reason": f"Modal dev evaluation stopped safely ({type(exc).__name__}).",
        }
    if not isinstance(report, dict):
        return {
            "status": "failed",
            "ok": False,
            "suite": validated_suite,
            "reason": "Modal dev evaluation report must be a JSON object.",
        }
    if (
        report.get("archive_sha256") != archive_sha
        or report.get("patch_sha256") != patch_sha
        or report.get("base_sha256") != expected_base_sha
    ):
        return {
            "status": "failed",
            "ok": False,
            "suite": validated_suite,
            "reason": "Modal dev evaluation report does not match the submitted candidate snapshot.",
        }
    dev_eval = report.get("dev_evaluation") if isinstance(report.get("dev_evaluation"), dict) else {}
    if dev_eval.get("suite") != validated_suite:
        return {
            "status": "failed", "ok": False, "suite": validated_suite,
            "reason": "Modal returned a different or missing development suite.",
        }
    cli_ok = completed.returncode == 0
    passed = bool(cli_ok and report.get("ok") is True and dev_eval.get("ok") is True)
    return {
        "status": "passed" if passed else "failed",
        "ok": passed,
        "suite": validated_suite,
        "runner": "Modal restricted function, outbound network blocked",
        "returncode": dev_eval.get("returncode"),
        "archive_sha256": archive_sha,
        "patch_sha256": patch_sha,
    }


def _read_only_skill_review(results_dir: Path | None = None) -> dict[str, Any]:
    target_dir = results_dir if results_dir is not None else (brain.REPO_ROOT / "benchmarks" / "results")
    if not target_dir.is_dir() or target_dir.is_symlink():
        return {"decision": "skipped", "reason": "insufficient_signed_pairs"}

    latest_by_key: dict[tuple[str, str], tuple[Any, dict[str, Any]]] = {}
    for path in sorted(target_dir.glob("*.json")):
        if path.is_symlink() or not path.is_file():
            continue
        lower_name = path.name.lower()
        if any(marker in lower_name for marker in _FORBIDDEN_EVAL_MARKERS):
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
            if not isinstance(rep, dict):
                continue
            try:
                if run_provenance.verify_payload(rep) != "verified":
                    continue
                metadata = grounded_memory._validate_development_report(
                    rep,
                    role=f"learn check {key}",
                    require_comparison_metrics=True,
                    require_signature=True,
                )
                stamp = grounded_memory._parse_iso(rep["created_utc"])
            except (grounded_memory.GroundedMemoryError, run_provenance.ProvenanceError, KeyError, TypeError, ValueError):
                continue
            suite_id = metadata["suite_id"]
            agent_id = str(rep["agent_id"]).strip()
            pair_key = (suite_id, agent_id)
            if pair_key not in latest_by_key or stamp >= latest_by_key[pair_key][0]:
                latest_by_key[pair_key] = (stamp, rep)

    by_suite: dict[str, dict[str, dict[str, Any]]] = {}
    for (suite_id, agent_id), (_stamp, rep) in latest_by_key.items():
        by_suite.setdefault(suite_id, {})[agent_id] = rep

    # Use the predeclared comparison whenever a signed Unified run is present.
    # Searching the reverse direction or a weaker baseline would bias eligibility.
    target = (brain.RAW_AGENT_ID, brain.UNIFIED_AGENT_ID)
    has_target = any(brain.UNIFIED_AGENT_ID in agents for agents in by_suite.values())
    pair_suites: dict[tuple[str, str], list[tuple[str, dict[str, Any], dict[str, Any]]]] = {}
    for suite_id, agents in sorted(by_suite.items()):
        agent_ids = sorted(agents)
        for base_id in agent_ids:
            for cand_id in agent_ids:
                if base_id == cand_id or (has_target and (base_id, cand_id) != target):
                    continue
                pair_suites.setdefault((base_id, cand_id), []).append(
                    (suite_id, agents[base_id], agents[cand_id])
                )

    eligible_pairs = [
        (pair, rows)
        for pair, rows in pair_suites.items()
        if len(rows) >= 2
    ]
    if not eligible_pairs:
        return {"decision": "skipped", "reason": "insufficient_signed_pairs"}

    def _pair_priority(item: tuple[tuple[str, str], list[tuple[str, dict[str, Any], dict[str, Any]]]]) -> tuple[int, int, tuple[str, str]]:
        pair, rows = item
        total_delta = sum(
            int(cand["overall"]["k"]) - int(base["overall"]["k"])
            for _sid, base, cand in rows
        )
        return (-total_delta, -len(rows), pair)

    first_review: dict[str, Any] | None = None
    for _pair, rows in sorted(eligible_pairs, key=_pair_priority):
        # Prefer newer suite versions and suites with disjoint task IDs.
        suite_ver = getattr(brain, "_suite_base_and_version", lambda sid: (sid, 0))
        ordered_rows = sorted(
            rows,
            key=lambda row: (suite_ver(row[0])[1], row[0]),
            reverse=True,
        )
        disjoint: list[tuple[dict[str, Any], dict[str, Any]]] = []
        seen_tasks: set[str] = set()
        for _sid, base_rep, cand_rep in ordered_rows:
            task_ids = {str(ep["task_id"]) for ep in cand_rep.get("episodes", []) if isinstance(ep, dict) and "task_id" in ep}
            if not task_ids or not seen_tasks.intersection(task_ids):
                disjoint.append((base_rep, cand_rep))
                seen_tasks.update(task_ids)
        comparisons = disjoint if len(disjoint) >= 2 else [(b, c) for _sid, b, c in ordered_rows]
        review = skill_review.review_evidence_skill(
            comparisons,
            activate=False,
            require_signature=True,
        )
        if first_review is None:
            first_review = review
        if review.get("decision") == "eligible":
            return review
    return first_review or {"decision": "skipped", "reason": "insufficient_signed_pairs"}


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


def run_loop(
    *,
    goal: str | None = None,
    provider_choice: str = "auto",
    max_cycles: int = 2,
    evaluate_dev: bool = False,
    evaluate_suite: str | None = None,
) -> dict[str, Any]:
    """Run the 9-stage operating loop and halt before applying any package."""
    if type(max_cycles) is not int or not 1 <= max_cycles <= 3:
        raise ValueError("max_cycles must be an integer from 1 to 3.")
    if type(evaluate_dev) is not bool:
        raise ValueError("evaluate_dev must be a boolean.")
    validated_eval_suite = _validate_eval_suite(evaluate_suite)

    cycles: list[dict[str, Any]] = []
    rejected: set[str] = set()
    provider = None
    feedback = ""
    research_context: dict[str, Any] = {"memory_ids": [], "skill_topics": [], "count": 0}
    evaluation: dict[str, Any] = {
        "status": "skipped",
        "reason": "evaluate_dev_disabled" if not evaluate_dev else "no_staged_package",
    }
    learn_review: dict[str, Any] = {"decision": "skipped", "reason": "loop_did_not_execute"}
    stages: dict[str, Any] = {
        "observe": {"status": "pending"},
        "identify": {"status": "pending"},
        "research": {"status": "pending"},
        "plan": {"status": "pending"},
        "implement": {"status": "pending"},
        "test": {"status": "pending"},
        "evaluate": dict(evaluation),
        "learn": dict(learn_review),
        "request_approval": {"status": "pending"},
    }

    def stop(status: str, reason: str, **details: Any) -> dict[str, Any]:
        usage = provider.budget_report() if hasattr(provider, "budget_report") else None
        return {
            "status": status,
            "stop_reason": reason,
            "stages": stages,
            "research_context": research_context,
            "evaluation": evaluation,
            "skill_review": learn_review,
            "cycles": cycles,
            "provider_usage": usage,
            "applied": False,
            **details,
        }

    for _ in range(max_cycles):
        if kill_switch_engaged():
            return stop("stopped", "kill_switch_engaged")
        decision = _build_decision(goal)
        stages["observe"] = {
            "status": "completed",
            "decision_status": decision.get("status"),
            "action": decision.get("action"),
        }
        stages["identify"] = {
            "status": "completed" if decision["status"] == "ready_to_work" else "blocked",
            "goal": decision.get("goal"),
            "reason": decision.get("reason"),
        }
        if decision["status"] != "ready_to_work" or decision["action"] != "prepare_and_validate_candidate":
            stages["request_approval"] = {
                "status": (
                    "owner_review_required"
                    if str(decision.get("status", "")).startswith("owner_review_required")
                    else "blocked"
                ),
                "applied": False,
            }
            return stop(decision["status"], "coordinator_blocked", decision=decision)

        research_context = _research_stage(decision["goal"])
        stages["research"] = {"status": "completed", **research_context}

        if feedback:
            revised = decision["goal"] + feedback
            if len(revised) > 1000:
                stages["plan"] = {"status": "blocked", "reason": "replan_exceeds_goal_limit"}
                return stop("candidate_rejected", "replan_exceeds_goal_limit")
            decision = {**decision, "goal": revised}
        decision = {**decision, "research_context": research_context}

        if provider is None:
            provider = configured_provider(provider_choice)
        outcome = brain.execute_one_cycle(decision, provider=provider)
        status = outcome["status"]
        result = outcome.get("result", {})
        row = {
            "task_id": outcome.get("durable_task_id"),
            "status": status,
            "goal": decision["goal"],
            "reason": decision.get("reason"),
            "attempts": len(result.get("attempts", [])),
        }
        cycles.append(row)

        if status == "awaiting_owner_approval":
            stages["plan"] = {"status": "completed"}
            stages["implement"] = {"status": "completed"}
            stages["test"] = {"status": "completed", "validation_status": "passed"}
            pkg = result.get("package")
            if evaluate_dev:
                evaluation = _evaluate_candidate_dev(pkg, suite=validated_eval_suite)
            else:
                evaluation = {"status": "skipped", "reason": "evaluate_dev_disabled"}
            stages["evaluate"] = dict(evaluation)
            learn_review = _read_only_skill_review()
            stages["learn"] = dict(learn_review)
            stages["request_approval"] = {
                "status": "awaiting_owner_approval",
                "package_id": pkg.get("package_id") if isinstance(pkg, dict) else None,
                "applied": False,
            }
            return stop(
                status,
                "review_required",
                package=pkg,
                summary=result.get("summary"),
                risks=result.get("risks"),
            )

        if status != "candidate_rejected":
            stages["plan"] = {"status": status}
            stages["implement"] = {"status": status}
            stages["test"] = {"status": status}
            learn_review = _read_only_skill_review()
            stages["learn"] = dict(learn_review)
            stages["request_approval"] = {"status": "skipped", "applied": False}
            return stop(status, "work_stopped", detail=outcome.get("reason"))

        receipt = _feedback(result)
        stages["plan"] = {"status": "completed"}
        stages["implement"] = {"status": "completed"}
        stages["test"] = {
            "status": "failed",
            "failed_checks": receipt[1] if receipt is not None else [],
        }
        if receipt is None:
            learn_review = _read_only_skill_review()
            stages["learn"] = dict(learn_review)
            stages["request_approval"] = {"status": "skipped", "applied": False}
            return stop(status, "missing_validation_evidence")
        digest, failures = receipt
        row.update(patch_sha256=digest, failed_checks=failures)
        if digest in rejected:
            learn_review = _read_only_skill_review()
            stages["learn"] = dict(learn_review)
            stages["request_approval"] = {"status": "skipped", "applied": False}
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
        feedback = (
            f" Prior candidate failed {', '.join(failures)}. {strategy} "
            "Use a different approach without weakening validation."
        )
    learn_review = _read_only_skill_review()
    stages["learn"] = dict(learn_review)
    stages["request_approval"] = {"status": "skipped", "applied": False}
    return stop("candidate_rejected", "cycle_limit")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--goal")
    parser.add_argument("--provider", choices=("auto", "claude", "local"), default="auto")
    parser.add_argument("--max-cycles", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument(
        "--evaluate-dev",
        action="store_true",
        help="Run deterministic dev baselines on staged candidates inside Modal only (CLI-only)",
    )
    parser.add_argument(
        "--evaluate-suite",
        default=None,
        help="Optional development benchmark suite path (prohibits held-back and validation suites)",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true")
    mode.add_argument("--history", action="store_true")
    args = parser.parse_args(argv)
    if args.evaluate_dev and not args.execute:
        parser.error("--evaluate-dev requires --execute.")
    if args.evaluate_suite and not args.evaluate_dev:
        parser.error("--evaluate-suite requires --evaluate-dev.")
    try:
        if args.history:
            tasks = sorted(brain.durable_runtime.list_tasks(),
                           key=lambda item: str(item.get("updated_utc", "")), reverse=True)
            payload = {"status": "history", "cycles": brain.improvement_history(tasks)}
        elif args.execute:
            payload = run_loop(
                goal=args.goal,
                provider_choice=args.provider,
                max_cycles=args.max_cycles,
                evaluate_dev=args.evaluate_dev,
                evaluate_suite=args.evaluate_suite,
            )
        else:
            payload = {
                **brain.build_decision(
                    goal=args.goal,
                    require_signature=args.goal is None,
                    use_benchmark_evidence=args.goal is None,
                ),
                "max_cycles": args.max_cycles,
                "kill_switch_engaged": kill_switch_engaged(),
                "preview": True,
            }
    except (ValueError, OSError) as exc:
        parser.error(f"Improvement loop could not proceed ({type(exc).__name__}).")
    print(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False))
    return 0 if payload["status"] in (
        "history", "ready_to_work", "awaiting_owner_approval", "owner_review_required"
    ) else 2


if __name__ == "__main__":
    raise SystemExit(main())

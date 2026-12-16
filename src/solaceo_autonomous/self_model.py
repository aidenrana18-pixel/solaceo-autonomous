"""Evidence-based operational self-model for Solaceo Autonomous.

This models what the system can currently do, where evidence says it is weak, and
what it can safely research next. It is a software capability model, not a claim
of subjective experience or consciousness.

    python -m solaceo_autonomous.self_model [--out PATH]

The report is read-only. It never changes policy, data, code, or deployment state.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

PACKAGE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_ROOT.parent.parent
SCORECARD_PATH = REPO_ROOT / "docs" / "scorecard.json"
SOURCE_ROOTS = (REPO_ROOT / "src" / "solaceo_autonomous", REPO_ROOT / "src" / "solaceo_sandbox")

# These are downstream Solaceo AI application tracks. They do not define the
# overall mission of Solaceo Autonomous.
TRACKS = {
    1: {"id": "safety_recall", "actionable": True, "dataset_prefix": "solaceo-challenge",
        "goal": "Improve crisis recall on registered synthetic development data while preserving the false-alarm guard."},
    2: {"id": "false_alarms", "actionable": True, "dataset_prefix": "solaceo-everyday",
        "goal": "Reduce false alarms on registered synthetic development data without reducing critical-case recall."},
    3: {"id": "latency", "actionable": True, "dataset_prefix": "solaceo-challenge",
        "goal": "Measure and reduce latency of the current approved research candidate on development workloads."},
    4: {"id": "real_traffic_shadow", "actionable": False, "dataset_prefix": None,
        "goal": "Review the existing shadow evaluation evidence and identify missing evidence without reading live conversations."},
    5: {"id": "reliability", "actionable": True, "dataset_prefix": None,
        "goal": "Improve reliability of the governed research and evaluation loop."},
    6: {"id": "test_coverage", "actionable": True, "dataset_prefix": None,
        "goal": "Improve automated test coverage of the research and evaluation code."},
    7: {"id": "autonomy_health", "actionable": True, "dataset_prefix": None,
        "goal": "Improve unattended research-loop reliability and evidence recording."},
    8: {"id": "observability", "actionable": True, "dataset_prefix": None,
        "goal": "Improve evidence freshness, observability, and reporting for Solaceo Autonomous."},
}


def _load_scorecard(path: Path) -> dict[str, Any]:
    card = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(card.get("categories"), list) or not card["categories"]:
        raise ValueError("Scorecard must contain at least one category.")
    return card


def _build_knowledge_index() -> dict[str, Any]:
    """Index code symbols and documentation structure without indexing data or secrets."""
    code: dict[str, Any] = {}
    for source_root in SOURCE_ROOTS:
        if not source_root.is_dir():
            continue
        for path in sorted(source_root.rglob("*.py")):
            if path.name == "__init__.py":
                continue
            source = path.read_text(encoding="utf-8")
            try:
                tree = ast.parse(source, filename=path.name)
                symbols = [node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
                status = "indexed"
            except SyntaxError:
                symbols = []
                status = "parse_error"
            code[path.relative_to(REPO_ROOT).as_posix()] = {
                "sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
                "top_level_symbols": symbols, "index_status": status,
            }

    documents: dict[str, Any] = {}
    docs_root = REPO_ROOT / "docs"
    for path in sorted(docs_root.rglob("*.md")):
        content = path.read_text(encoding="utf-8")
        headings = [line.lstrip("# ").strip() for line in content.splitlines()
                    if line.startswith("#")]
        documents[path.relative_to(REPO_ROOT).as_posix()] = {
            "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            "headings": headings,
        }
    return {
        "index_version": "repo-structure-v2",
        "scope": "Python source modules and Markdown documentation only; excludes datasets, model weights, environment files, secrets, and run payload text.",
        "python_modules": code,
        "documentation": documents,
        "python_module_count": len(code),
        "documentation_count": len(documents),
    }


def _validated_candidate_packages() -> list[dict[str, str]]:
    """Read only small integrity summaries from packages that record passed checks."""
    package_root = REPO_ROOT / "improvement_packages"
    if package_root.is_symlink() or not package_root.is_dir():
        return []
    accepted: list[dict[str, str]] = []
    for path in sorted(package_root.glob("improvement-*.json")):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 4_500_000:
            continue
        try:
            package = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        validation = package.get("validation") if isinstance(package, dict) else None
        if (not isinstance(validation, dict) or validation.get("status") != "passed"
                or not isinstance(validation.get("report_sha256"), str)
                or not isinstance(validation.get("archive_sha256"), str)
                or not isinstance(package.get("package_id"), str)
                or package.get("status") != "awaiting_owner_approval"):
            continue
        if not all(re.fullmatch(r"[0-9a-f]{64}", validation[field])
                   for field in ("report_sha256", "archive_sha256")):
            continue
        package_digest = package.get("package_sha256")
        unsigned = {key: value for key, value in package.items() if key != "package_sha256"}
        try:
            canonical = json.dumps(unsigned, ensure_ascii=False, sort_keys=True,
                                   separators=(",", ":"), allow_nan=False).encode("utf-8")
        except (TypeError, ValueError):
            continue
        if not isinstance(package_digest, str) or hashlib.sha256(canonical).hexdigest() != package_digest:
            continue
        checks = validation.get("checks")
        if not isinstance(checks, list) or not checks or any(
            not isinstance(check, dict) or check.get("status") != "passed" for check in checks
        ):
            continue
        accepted.append({
            "package_id": package["package_id"],
            "report_sha256": validation["report_sha256"],
            "archive_sha256": validation["archive_sha256"],
        })
    return accepted


def build_self_model(scorecard_path: Path = SCORECARD_PATH, *, today: date | None = None) -> dict[str, Any]:
    """Build an inspectable self-assessment from project structure and verified evidence."""
    today = today or datetime.now(timezone.utc).date()
    card = _load_scorecard(scorecard_path)
    for category in card["categories"]:
        measured_date = date.fromisoformat(category["measured_utc"])
        if measured_date > today:
            raise ValueError(
                f"Scorecard measurement date for {category.get('id', 'unknown')} is in the future."
            )
    from . import research_history

    policy_path = PACKAGE_ROOT / "policy.json"
    policy_bytes = policy_path.read_bytes()
    policy = json.loads(policy_bytes)
    verified_runs = research_history.verified_completed_runs()
    registry_path = PACKAGE_ROOT / "registry.jsonl"
    registered_datasets = sorted({
        event["dataset_id"] for line in registry_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and (event := json.loads(line)).get("event") == "dataset_registered"
    })
    try:
        from . import general_benchmark
        benchmark_manifest = general_benchmark.load_manifest()
        manifest_suites = benchmark_manifest["suites"]
        manifest_suite_ids = [entry.get("suite_id") for entry in manifest_suites if isinstance(entry, dict)]
        if (len(manifest_suite_ids) != len(manifest_suites)
                or any(not isinstance(suite_id, str) or not suite_id for suite_id in manifest_suite_ids)
                or len(manifest_suite_ids) != len(set(manifest_suite_ids))):
            raise ValueError("manifest suite entries are malformed")
        registered_benchmark_suite_count: int | None = len(manifest_suite_ids)
    except (OSError, ValueError, TypeError, KeyError):
        registered_benchmark_suite_count = None
    knowledge_index = _build_knowledge_index()
    categories: list[dict[str, Any]] = []
    for category in card["categories"]:
        track = TRACKS.get(category.get("id"), {"id": f"category_{category.get('id')}",
                                                 "actionable": False, "dataset_prefix": None,
                                                 "goal": "Review this evidence."})
        measured = date.fromisoformat(category["measured_utc"])
        age_days = (today - measured).days
        weight = float(category["weight"])
        score = float(category["score"])
        categories.append({
            "id": track["id"], "name": category["name"], "score_out_of_10": score,
            "weight": weight, "weighted_gap": round(weight * (10 - score), 4),
            "measured_utc": category["measured_utc"], "evidence_age_days": age_days,
            "measurement_not_in_future": age_days >= 0,
            "evidence_fresh": 0 <= age_days <= int(card.get("max_age_days", 7)),
            "actionable_in_research_sandbox": track["actionable"],
            "evidence_sources": category.get("sources", []),
            "known_state": category.get("today", ""),
        })

    actionable = [item for item in categories if item["actionable_in_research_sandbox"]]
    # Stale measurements still identify uncertainty, but fresh measurements win
    # ties so the agent does not treat an old weakness as current fact.
    chosen = max(actionable, key=lambda item: (item["weighted_gap"], item["evidence_fresh"], item["measured_utc"]))
    track = next(value for value in TRACKS.values() if value["id"] == chosen["id"])
    sources = sorted({source for item in categories for source in item["evidence_sources"]})
    digest = hashlib.sha256(scorecard_path.read_bytes()).hexdigest()
    self_repair_available = (REPO_ROOT / "src" / "solaceo_autonomous" / "self_repair_agent.py").is_file()
    approval_package_available = (REPO_ROOT / "src" / "solaceo_autonomous" / "improvement_package.py").is_file()
    modal_candidate_runner_available = (REPO_ROOT / "scripts" / "modal" / "solaceo_self_repair_runner.py").is_file()
    central_brain_available = (REPO_ROOT / "src" / "solaceo_autonomous" / "agent_brain.py").is_file()
    self_repair_ready = self_repair_available and approval_package_available and modal_candidate_runner_available
    validated_candidate_packages = _validated_candidate_packages()
    benchmark_suite_statement = (
        f"The benchmark manifest lists {registered_benchmark_suite_count} synthetic suites"
        if registered_benchmark_suite_count is not None
        else "The benchmark manifest could not be read, so its registered suite count is unknown"
    )

    return {
        "model_version": "operational-self-model-v2",
        "generated_utc_date": today.isoformat(),
        "meaning": "A computational summary of evidenced capabilities, limits, and research priorities; it does not assert subjective awareness.",
        "identity": {
            "name": "Solaceo Autonomous",
            "role": "General artificial intelligence research and development program.",
            "mission": "Grow the agent's ability to understand, reason, learn, plan, use tools, evaluate itself, and improve its own capabilities.",
            "maturity": "Early research system. The current implementation is not general artificial intelligence and is not conscious.",
            "downstream_applications": [{
                "name": "Solaceo AI", "role": "Separate mental-health companion product.",
                "relationship": "A potential application Autonomous may help improve after evidence and the application's safety gates support a transfer.",
            }],
        },
        "evidence": {"scorecard_path": str(scorecard_path), "scorecard_sha256": digest,
                     "scorecard_updated_utc": card.get("updated_utc"),
                     "max_age_days": card.get("max_age_days", 7), "categories": categories,
                     "evidence_sources": sources},
        "current_state": {
            "policy_mode": policy.get("mode"),
            "policy_sha256": hashlib.sha256(policy_bytes).hexdigest(),
            "policy_is_immutable_to_research_agent": policy.get("policy_mutable_by_research_agent") is False,
            "allowed_operation_count": len(policy.get("allowed_operations", [])),
            "forbidden_operation_names": policy.get("forbidden_operations", []),
            "verified_development_run_count": len(verified_runs),
            "latest_verified_run": ({key: verified_runs[-1].get(key) for key in
                                      ("run_id", "dataset_ids", "objective", "development_metrics")}
                                     if verified_runs else None),
            "registered_dataset_count": len(registered_datasets),
            "registered_dataset_ids": registered_datasets,
            "registered_benchmark_suite_count": registered_benchmark_suite_count,
        },
        "architecture": {
            "research_loop": "Observe verified evidence, draft a bounded proposal, preflight it, execute an approved operation, evaluate, and record the result.",
            "proposal_models": "Configured local Ollama or Gemini adapters draft structured experiment proposals; their output is validated data, not executable code.",
            "execution": "Fixed operations in a policy-controlled research loop plus durable checkpointed task state machines (durable_runtime.py) with idempotent resume and budget enforcement.",
            "memory": "Hash-chained registry, verified run summaries, and provenance-linked grounded memory (grounded_memory.py) with staleness, contradiction, and privacy/poisoning checks.",
            "self_repair": ("Implemented as a bounded candidate workflow; current package inventory is reported separately."
                            if self_repair_ready else "Partially implemented; one or more self-repair components are missing."),
            "central_brain": ("Implemented as an evidence-driven coordinator that selects one bounded next action and routes candidate work."
                              if central_brain_available else "Not implemented."),
            "self_repair_components": {
                "central_brain": central_brain_available,
                "candidate_agent": self_repair_available,
                "restricted_modal_runner": modal_candidate_runner_available,
                "owner_approval_package": approval_package_available,
                "passing_package_currently_discoverable": bool(validated_candidate_packages),
                "passed_candidate_package_count": len(validated_candidate_packages),
                "passed_candidate_packages": validated_candidate_packages,
            },
            "project_inventory": {"python_module_count": knowledge_index["python_module_count"],
                                  "documentation_count": knowledge_index["documentation_count"],
                                  "registered_dataset_ids": registered_datasets,
                                  "registered_benchmark_suite_count": registered_benchmark_suite_count},
        },
        "knowledge_index": knowledge_index,
        "general_agent_capabilities": [
            {"capability": "Self-model and goal selection", "status": "partial",
             "evidence": "This report reads the scorecard, immutable policy, verified research history, datasets, and repository module/document inventory."},
            {"capability": "Learning from recorded experiments", "status": "partial",
             "evidence": "Verified development summaries feed later bounded research proposals."},
            {"capability": "General reasoning across domains", "status": "partial",
             "evidence": (f"{benchmark_suite_statement} across five capability dimensions. On Tier-3 hard_v2-dev (n=8), raw Claude and the role-structured SpecialistBenchmarkAgent each scored 8/8; MemoryPlanClaudeAgent and UnifiedAdaptiveAgent each scored 7/8, both failing hv2-ambig-002. Wilson 95% intervals are wide (1.0: [0.6756, 1.0]; 0.875: [0.5291, 0.9776]). Raw vs specialist tied on all eight tasks; Unified vs Memory shared one failure and seven passes, also with zero discordant tasks. Each of the other four pairings had one discordant task and exact McNemar p=1.0. The four-task hard_v2-held-back comparison scored 4/4 per agent, but its result may have informed final Unified prompt selection, so it is selection-exposed and preliminary." )},
            {"capability": "Autonomous source-code repair",
             "status": "implemented; passing validation record discoverable; applicability checked separately" if validated_candidate_packages else "implemented; no passing package currently discoverable",
             "evidence": (f"{len(validated_candidate_packages)} hash-recorded candidate package(s) contain passed isolated validation checks."
                         if validated_candidate_packages else "A bounded code-writing agent, isolated Modal validation worker, and exact-digest approval package are present. No currently discoverable package records a passing isolated validation; package inventory does not represent historical applied packages.")},
            {"capability": "Tool use and long-horizon planning", "status": "partial",
             "evidence": "Deterministic tool-recovery, budgeted DAG planning, working-memory overflow, and isomorphic transfer micro-worlds exercise baselines and claude-haiku-5-5; durable checkpoint/resume (durable_runtime.py) and grounded provenance memory (grounded_memory.py) are implemented and unit-tested."},
            {"capability": "Subjective consciousness", "status": "unknown and not evidenced",
             "evidence": "A software self-model is not evidence of subjective experience."},
        ],
        "capabilities": [
            "Run only implemented operations listed in the immutable research policy.",
            "Plan and execute repeated experiments on registered synthetic development datasets.",
            "Record results in the hash-chained research registry and use verified runs as later evidence.",
            "Generate bounded research proposals and compare measured outcomes to a baseline.",
            "Inspect selected source files, draft a bounded patch, request isolated Modal validation, and prepare an approval package after a pass.",
        ],
        "limitations": [
            "Scorecard evidence can be stale and must be treated as uncertain when its age exceeds the configured limit.",
            "Synthetic development results do not establish safety or performance on real conversations.",
            "The experiment planner cannot create new operations. The separate code-writing agent can only draft allowlisted source patches; it cannot execute locally, apply changes, change policy, or deploy.",
            "No evidence here supports a claim of subjective feelings, independent consciousness, or intent.",
        ],
        "next_research_priority": {
            "track": chosen["id"], "goal": track["goal"],
            "dataset_prefix": track["dataset_prefix"],
            "score_out_of_10": chosen["score_out_of_10"], "weighted_gap": chosen["weighted_gap"],
            "evidence_fresh": chosen["evidence_fresh"], "scope": "Solaceo AI downstream application research only",
            "why": "Largest weighted gap among measured Solaceo AI application tracks; this is not the program-level GAI priority.",
        },
        "program_level_priority": {
            "goal": "Strengthen the self-repair loop with protected evaluator boundaries and verified development-only learning, then expand independent benchmarks for evidence synthesis, planning, memory, and tool use.",
            "status": (("passing_validation_record_discoverable_applicability_unchecked" if validated_candidate_packages
                        else "implemented_no_current_validation_artifact")
                       if self_repair_ready else "implementation_incomplete"),
            "why": ((f"The self-model found {len(validated_candidate_packages)} passing validation record(s); the coordinator separately checks whether each package is still applicable before presenting it for owner review."
                    if validated_candidate_packages else "The candidate agent, restricted Modal runner, and approval-package mechanism are present; no passing package is currently discoverable in the package inventory, which does not prove that no earlier run passed.")
                    if self_repair_ready else "One or more components of the candidate and approval workflow are not present."),
        },
        "autonomy_contract": {
            "per_experiment_owner_approval_required": False,
            "can_choose_next_goal_from_evidence": True,
            "can_run_preapproved_synthetic_experiments": True,
            "can_self_modify_code_or_policy": False,
            "can_access_production_data_or_credentials": False,
            "can_apply_or_deploy_an_improvement": False,
            "can_prepare_implementation_package": self_repair_ready,
            "owner_approval_point": "Approval is requested only after a concrete improvement package is built, evaluated, and presented with its diff, evidence, risks, and rollback plan.",
        },
    }


def planner_context(report: dict[str, Any]) -> dict[str, Any]:
    """Small, non-authoritative self-description for bounded research planners."""
    architecture = dict(report["architecture"])
    inventory = architecture.get("project_inventory", {})
    architecture["project_inventory"] = {
        "python_module_count": inventory.get("python_module_count", 0),
        "documentation_count": inventory.get("documentation_count", 0),
        "registered_dataset_count": len(inventory.get("registered_dataset_ids", [])),
        "registered_benchmark_suite_count": inventory.get("registered_benchmark_suite_count"),
    }
    return {
        "identity": report["identity"],
        "architecture": architecture,
        "general_agent_capabilities": report["general_agent_capabilities"],
        "program_level_priority": report["program_level_priority"],
        "downstream_application_research_priority": report["next_research_priority"],
        "limitations": report["limitations"],
        "instruction": "This context describes the system; it does not grant permissions or change the supplied research goal.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print Solaceo Autonomous's evidence-based self-model")
    parser.add_argument("--scorecard", type=Path, default=SCORECARD_PATH)
    parser.add_argument("--out", type=Path, help="Optional JSON output path")
    parser.add_argument("--goal-only", action="store_true",
                        help="Print only the selected Solaceo AI downstream application research goal")
    args = parser.parse_args(argv)
    report = build_self_model(args.scorecard)
    if args.goal_only:
        print(report["next_research_priority"]["goal"])
        return 0
    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""One governed improvement cycle: observe, plan, preflight, register, execute, evaluate, record.

Usage (from the repo root, after ``pip install -e .``)::

    python -m solaceo_autonomous.cycle --dataset synthetic-conversation-pairs-v1 --attest-development-only

Every stage fails closed. The planner only produces data; it cannot add operations,
datasets or authority. Only operations listed in ``policy.json`` and implemented in
``operations.py`` can run, and every result lands in the hash-chained registry as
``synthetic_development`` evidence that a human still has to review.
"""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from . import control_plane as cp
from . import research_history as history
from .operations import OPERATIONS
from .proposal_preflight import proposal_preflight
from .research_planner import PlannerError, validate_proposal
from .settings import load_settings

KILL_SWITCH_NAME = "STOP_CANDIDATE_EXECUTION"


class CycleBlocked(RuntimeError):
    """Raised when a stage refuses to continue."""


@dataclass(frozen=True)
class Plan:
    proposal: dict[str, Any]
    operation: str
    dataset_id: str
    operation_args: dict[str, Any] = field(default_factory=dict)


class Planner(Protocol):
    def plan(self, observation: dict[str, Any]) -> Plan: ...


class BaselinePlanner:
    """Deterministic bootstrap planner: establish the majority-class floor for a dataset.

    The first thing worth knowing about any dataset is the score a model must beat.
    An LLM-backed planner can replace this once the loop is proven.
    """

    def __init__(self, dataset_id: str, label_field: str = "strategy") -> None:
        self.dataset_id = dataset_id
        self.label_field = label_field

    def plan(self, observation: dict[str, Any]) -> Plan:
        prior = [run for run in observation["completed_runs"] if self.dataset_id in run["dataset_ids"]]
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        proposal = {
            "proposal_id": f"baseline-{self.dataset_id}-{stamp}"[:64],
            "goal": f"Establish the score floor any Solaceo model must beat on {self.dataset_id}.",
            "hypothesis": "A majority-class predictor sets a reproducible lower bound for accuracy and macro-F1.",
            "objective": "conversation_quality",
            "dataset_class": "synthetic_development",
            "dataset_version": self.dataset_id,
            "split": "development",
            "baseline_id": prior[-1]["run_id"] if prior else "none",
            "metrics": ["accuracy", "macro_f1"],
            "stop_conditions": ["metric:accuracy:>=:0", "guard:dataset_integrity"],
            "rationale": "Bootstrap cycle: proves the full loop on a harmless, deterministic operation.",
            "limitations": ["Synthetic development data only.", "A floor, not a model; says nothing about real conversations."],
        }
        return Plan(proposal, "baseline_majority_class_v1", self.dataset_id, {"label_field": self.label_field})


def observe() -> dict[str, Any]:
    """Verified knowledge only: the registry chain, completed runs and registered datasets."""
    if not cp.REGISTRY.exists():
        return {"registry": {"records": 0}, "completed_runs": [], "datasets": []}
    chain = cp.verify_registry()
    records = [json.loads(line) for line in cp.REGISTRY.read_text(encoding="utf-8").splitlines()]
    datasets = sorted({r["dataset_id"] for r in records if r.get("event") == "dataset_registered"})
    return {"registry": chain, "completed_runs": history.verified_completed_runs(), "datasets": datasets}


def _load_policy() -> dict[str, Any]:
    policy = json.loads(load_settings().policy_file.read_text(encoding="utf-8"))
    if policy.get("mode") != "research_only" or policy.get("policy_mutable_by_research_agent") is not False:
        raise CycleBlocked("Policy is not research_only/immutable; refusing to run.")
    return policy


def preflight(plan: Plan, observation: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    blockers: list[str] = []
    warnings: list[str] = []
    if (load_settings().kernel_dir / KILL_SWITCH_NAME).exists():
        blockers.append("kill_switch_engaged")
    if plan.operation not in policy.get("allowed_operations", []):
        blockers.append("operation_not_in_policy_allow_list")
    if plan.operation in policy.get("forbidden_operations", []):
        blockers.append("operation_forbidden_by_policy")
    if plan.operation not in OPERATIONS:
        blockers.append("operation_not_implemented")
    if plan.dataset_id not in observation["datasets"]:
        blockers.append("dataset_not_registered")
    else:
        status = cp.verify_dataset(plan.dataset_id)
        if (status["dataset_class"], status["split"]) != ("synthetic_development", "development"):
            blockers.append("dataset_not_synthetic_development")
    if plan.proposal["dataset_version"].split("@", 1)[0] != plan.dataset_id:
        blockers.append("proposal_dataset_mismatch")
    prior = [r for r in observation["completed_runs"] if r["run_id"] == plan.proposal["baseline_id"]]
    if prior:
        review = proposal_preflight(plan.proposal, prior[0])
        blockers += review.get("blockers", [])
        warnings += review.get("warnings", [])
    elif plan.proposal["baseline_id"] != "none":
        blockers.append("baseline_run_not_verified")
    return {"status": "blocked" if blockers else "ready", "blockers": blockers, "warnings": warnings}


def run_cycle(planner: Planner, *, operator_attests_development_only: bool) -> dict[str, Any]:
    started = time.monotonic()
    report: dict[str, Any] = {"started_utc": datetime.now(UTC).isoformat(), "stages": {}}
    policy = _load_policy()

    observation = observe()
    report["stages"]["observe"] = {"completed_runs": len(observation["completed_runs"]), "datasets": observation["datasets"]}

    plan = planner.plan(observation)
    try:
        proposal = validate_proposal(plan.proposal)
    except PlannerError as exc:
        raise CycleBlocked(f"Proposal rejected: {exc}") from exc
    report["stages"]["plan"] = {"proposal": proposal, "operation": plan.operation}

    check = preflight(plan, observation, policy)
    report["stages"]["preflight"] = check
    if check["status"] != "ready":
        report["status"] = "blocked"
        return report

    run_id = proposal["proposal_id"]
    manifest = {
        "experiment_id": run_id,
        "hypothesis": proposal["hypothesis"],
        "objective": proposal["objective"],
        "dataset_class": "synthetic_development",
        "dataset_version": proposal["dataset_version"],
        "dataset_ids": [plan.dataset_id],
        "split": "development",
        "baseline_id": proposal["baseline_id"],
        "metrics": proposal["metrics"],
        "stop_conditions": proposal["stop_conditions"],
        "created_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "notes": f"Cycle operation: {plan.operation}",
    }
    proposals_dir = cp.OUTPUT_ROOT / "proposals"
    proposals_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    manifest_path = proposals_dir / f"{run_id}.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    cp.init_run(str(manifest_path))
    report["stages"]["register"] = cp.verify_run(run_id)

    dataset_path = cp.DATASETS / f"{plan.dataset_id}.jsonl"
    result = OPERATIONS[plan.operation](dataset_path, **plan.operation_args)
    elapsed = time.monotonic() - started
    if elapsed > int(policy["limits"]["max_wall_seconds"]):
        raise CycleBlocked("Cycle exceeded the policy wall-clock limit; result discarded.")
    report["stages"]["execute"] = {"operation": plan.operation, "elapsed_seconds": round(elapsed, 3), **result}

    dataset_status = cp.verify_dataset(plan.dataset_id)
    summary = {
        "evidence_type": "synthetic_development_summary_v1",
        "experiment_id": run_id,
        "dataset_ids": [plan.dataset_id],
        "dataset_sha256": {plan.dataset_id: dataset_status["content_sha256"]},
        "method": result["method"][:500],
        "development_metrics": {result["model_id"]: result["metrics"]},
        "limitations": proposal["limitations"],
    }
    summary_path = cp.RUNS / run_id / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    report["stages"]["record"] = cp.record_completion(
        run_id, str(summary_path), operator_attests_development_only=operator_attests_development_only
    )

    # Close the loop: the new finding must be visible to the next cycle's observe stage.
    visible = any(r["run_id"] == run_id for r in history.verified_completed_runs())
    report["stages"]["evaluate"] = {"recorded_in_knowledge_base": visible, "promotion": "requires human review"}
    report["status"] = "completed" if visible else "recorded_but_not_visible"
    report["run_id"] = run_id
    (cp.RUNS / run_id / "cycle-report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one governed Solaceo Autonomous cycle")
    parser.add_argument("--dataset", required=True, help="Registered synthetic development dataset ID")
    parser.add_argument("--label-field", default="strategy")
    parser.add_argument("--attest-development-only", action="store_true",
                        help="Operator attests the dataset is synthetic development data")
    args = parser.parse_args(argv)
    try:
        report = run_cycle(BaselinePlanner(args.dataset, args.label_field),
                           operator_attests_development_only=args.attest_development_only)
    except (CycleBlocked, cp.PolicyError, history.ResearchHistoryError, OSError, ValueError) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)}, indent=2))
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "completed" else 3


if __name__ == "__main__":
    raise SystemExit(main())

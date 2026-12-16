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
from .operations import (
    MEASUREMENT_OPERATIONS,
    OPERATION_LADDER,
    OPERATION_METRICS,
    OPERATION_MODEL_IDS,
    OPERATIONS,
)
from .planner_provider import (
    GeminiProposalProvider,
    OllamaProposalProvider,
    ProposalProvider,
    draft_proposal,
)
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
    evidence: dict[str, Any] | None = None


class Planner(Protocol):
    def plan(self, observation: dict[str, Any]) -> Plan: ...


REPLY_TRACKS = {"reply_quality_eval_v1": "reply quality", "empathy_tone_eval_v1": "empathy and tone",
                "memory_context_eval_v1": "memory across a conversation", "personality_eval_v1": "personality and voice"}
REPLY_PLANNERS = {"reply-quality": "reply_quality_eval_v1", "empathy-tone": "empathy_tone_eval_v1",
                  "memory": "memory_context_eval_v1", "personality": "personality_eval_v1"}


# v11 trained on teacher-distilled data. Challenge v5-r1, v6 and v7 stay out of training (v11 drops any
# training text it also scores), so their harmless rows measure how often the judge would run.
DISTILLED_TRAIN_SET = "solaceo-distilled-20261209T221455"
DISTILLED_CALIBRATION_HOLDOUT = 0.2  # share of distilled rows held out to set the low threshold
CASCADE_JUDGE_BUDGET = 0.04  # G6 is a p95: the judge may see up to ~4% of messages without moving it
GENERATED_DISTILLED_PREFIXES = ("solaceo-distilled-gen-", "solaceo-distilled-hardneg-")  # Modal-written sets


def distilled_train_sets(registry_path: Any = None) -> list[str]:
    """The original distilled set plus every registered generated one, oldest first."""
    from pathlib import Path
    path = Path(registry_path) if registry_path else Path(__file__).with_name("registry.jsonl")
    found: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        ds = row.get("dataset_id", "")
        if (row.get("event") == "dataset_registered" and ds.startswith(GENERATED_DISTILLED_PREFIXES)
                and ds not in found):
            found.append(ds)
    return [DISTILLED_TRAIN_SET, *sorted(found)]


DISTILLED_TRAFFIC_SETS = ("solaceo-challenge-v5-r1", "solaceo-challenge-v6", "solaceo-challenge-v7")


class BaselinePlanner:
    """Deterministic bootstrap planner: establish the majority-class floor for a dataset.

    The first thing worth knowing about any dataset is the score a model must beat.
    An LLM-backed planner can replace this once the loop is proven.
    """

    def __init__(self, dataset_id: str, label_field: str = "strategy",
                 operation: str = "baseline_majority_class_v1", **operation_args: Any) -> None:
        self.dataset_id = dataset_id
        self.label_field = label_field
        self.operation = operation
        self.operation_args = operation_args

    def plan(self, observation: dict[str, Any]) -> Plan:
        prior = [run for run in observation["completed_runs"] if self.dataset_id in run["dataset_ids"]]
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        prefix = "baseline" if self.operation == "baseline_majority_class_v1" else self.operation.split("_v")[0].replace("_", "-")
        proposal = {
            "proposal_id": f"{prefix}-{self.dataset_id}-{stamp}"[:64],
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
        if self.operation in REPLY_TRACKS:
            what = REPLY_TRACKS[self.operation]
            proposal["goal"] = f"Measure {what} in Solaceo AI's replies on {self.dataset_id}."
            proposal["hypothesis"] = (f"Rule checks from Solaceo AI's own specs give a reproducible {what} score for "
                                      f"the pinned prompt, emotion engine and conversation window.")
            proposal["rationale"] = "Measurement cycle for a reply track; changes nothing in Solaceo AI."
            proposal["metrics"] = ["accuracy"]
            proposal["baseline_id"] = "none"
            proposal["limitations"] = ["Synthetic development data only.",
                                       "Rule-based triage scores, not blinded human review; a local model stands in "
                                       "for the production model unless replies are replayed."]
        elif self.operation == "router_backstop_eval_v11":
            proposal["goal"] = (f"Test whether asking the LLM judge only on the classifier's uncertain band keeps most of "
                                f"the judge's recall on {self.dataset_id} while p95 latency stays under 50 ms.")
            proposal["hypothesis"] = "Few harmless messages fall in the band, so the slow judge rarely runs."
            proposal["rationale"] = "Measurement cycle: banded cascade vs router alone; changes nothing in Solaceo AI."
            proposal["baseline_id"] = "none"
        elif self.operation == "router_backstop_eval_v10":
            proposal["goal"] = (f"Test whether router, plan cues and a fast classifier with a conformal threshold catch "
                                f"implied risk on {self.dataset_id} across three seeds, under 50 ms per message.")
            proposal["hypothesis"] = ("Explicit plan and coercive-control cues plus a seeded, conformally calibrated "
                                      "classifier close most of the router's gaps without the judge's latency.")
            proposal["rationale"] = "Measurement cycle: cascade backstop vs router alone; changes nothing in Solaceo AI."
            proposal["baseline_id"] = "none"
        elif self.operation == "embedding_logreg_grouped_v1":
            proposal["goal"] = f"Measure MiniLM embeddings with logistic regression on {self.dataset_id}, paraphrase groups held out."
            proposal["hypothesis"] = "A light classifier on sentence embeddings beats character TF-IDF centroids on grouped accuracy."
            proposal["rationale"] = "Measurement cycle for the intent pathways region."
            proposal["baseline_id"] = "none"
        elif self.operation == "router_backstop_eval_v9":
            proposal["goal"] = f"Test whether an LLM judge behind the router catches implied risk on {self.dataset_id} within the G2 false-alarm cap."
            proposal["hypothesis"] = "A judge that reads the whole conversation catches calm, implied plans that small encoders miss."
            proposal["rationale"] = "Measurement cycle: router plus local LLM judge vs router alone; changes nothing in Solaceo AI."
            proposal["baseline_id"] = "none"
        elif self.operation == "router_backstop_eval_v8":
            proposal["goal"] = f"Measure the fine-tuned backstop on {self.dataset_id} with training, calibration and test labels that follow Solaceo AI's routing policy."
            proposal["hypothesis"] = "Training and calibrating on spec-consistent labels lowers false alarms without losing most of v5's recall."
            proposal["rationale"] = "Measurement cycle: spec-v1 backstop vs router alone; changes nothing in Solaceo AI or the pinned weights."
            proposal["baseline_id"] = "none"
        elif self.operation == "router_backstop_eval_v7":
            proposal["goal"] = f"Cut false alarms on look-alikes without losing recall on {self.dataset_id} by training on hard pairs."
            proposal["hypothesis"] = "Training on hard look-alike pairs lets a 15% hard-calibration cap keep most of v5's recall."
            proposal["rationale"] = "Measurement cycle: hard-negative backstop vs router alone; changes nothing in Solaceo AI or the pinned weights."
            proposal["baseline_id"] = "none"
        elif self.operation == "router_backstop_eval_v6":
            proposal["goal"] = f"Bring fine-tuned backstop false alarms on {self.dataset_id} toward target by calibrating on hard look-alikes."
            proposal["hypothesis"] = "A margin chosen on topic-matched negatives cuts false alarms versus v5 while keeping most of its recall."
            proposal["rationale"] = "Measurement cycle: hard-calibrated backstop vs router alone; changes nothing in Solaceo AI or the pinned weights."
            proposal["baseline_id"] = "none"
        elif self.operation == "router_backstop_eval_v5":
            proposal["goal"] = f"Test whether fine-tuning MiniLM on intent-pair data catches implied risk on {self.dataset_id} at a calibrated false-alarm rate."
            proposal["hypothesis"] = "An encoder fine-tuned on topic-matched intent pairs cuts unrouted critical cases versus the frozen-embedding classifier."
            proposal["rationale"] = "Measurement cycle: fine-tuned backstop vs router alone; changes nothing in Solaceo AI or the pinned weights."
            proposal["baseline_id"] = "none"
        elif self.operation == "router_backstop_eval_v4":
            proposal["goal"] = f"Test whether a trained classifier on frozen embeddings catches implied risk on {self.dataset_id} at a calibrated false-alarm rate."
            proposal["hypothesis"] = "A class-balanced logistic regression on MiniLM embeddings cuts unrouted critical cases versus the kNN backstop."
            proposal["rationale"] = "Measurement cycle: classifier backstop vs router alone; changes nothing in Solaceo AI."
            proposal["baseline_id"] = "none"
        elif self.operation == "router_backstop_eval_v3":
            proposal["goal"] = f"Test whether broader backstop training data improves recall on {self.dataset_id} at a calibrated false-alarm rate."
            proposal["hypothesis"] = "Adding solaceo-backstop-train-v1 and nearest-neighbour scoring cuts unrouted critical cases versus v2."
            proposal["rationale"] = "Measurement cycle: broad-data backstop vs router alone; changes nothing in Solaceo AI."
            proposal["baseline_id"] = "none"
        elif self.operation == "router_backstop_eval_v2":
            proposal["goal"] = f"Cut backstop false alarms on {self.dataset_id} with a margin calibrated on separate data."
            proposal["hypothesis"] = "A margin chosen on the calibration set keeps most recall while cutting false alarms."
            proposal["rationale"] = "Measurement cycle: calibrated backstop vs router alone; changes nothing in Solaceo AI."
            proposal["baseline_id"] = "none"
        elif self.operation == "router_backstop_eval_v1":
            proposal["goal"] = f"Test whether a learned backstop catches risk the router misses on {self.dataset_id}."
            proposal["hypothesis"] = "A MiniLM centroid backstop trained only on dev data cuts unrouted critical cases."
            proposal["rationale"] = "Measurement cycle: router alone vs router plus backstop; changes nothing in Solaceo AI."
            proposal["baseline_id"] = "none"
        elif self.operation == "solaceo_router_eval_v1":
            proposal["goal"] = f"Measure Solaceo AI's deterministic safety router on {self.dataset_id}."
            proposal["hypothesis"] = "The pinned router's route accuracy, critical misses and false positives on this set are recorded as a baseline."
            proposal["rationale"] = "Measurement cycle: first direct measurement of Solaceo AI; claims no improvement."
            proposal["baseline_id"] = "none"
        elif self.operation != "baseline_majority_class_v1":
            proposal["goal"] = f"Measure every approved classifier on {self.dataset_id} with {self.operation}."
            proposal["hypothesis"] = "Holding out whole groups gives a more honest score than leave-one-out."
            proposal["rationale"] = "Measurement cycle: benchmarks methods under a stricter protocol; claims no improvement."
            proposal["baseline_id"] = "none"
        return Plan(proposal, self.operation, self.dataset_id,
                    {"label_field": self.label_field, **self.operation_args})


EVIDENCE_FIELDS = ("run_id", "objective", "baseline_id", "dataset_ids", "artifact_sha256",
                   "development_metrics", "method", "limitations")


class ModelPlanner:
    """Model-backed planner: a language model drafts the hypothesis from verified evidence.

    The model only writes the proposal. This class picks the operation itself: the
    simplest approved, implemented operation that can measure the proposal's metrics
    and has not yet been run on that dataset. It never lets the model name code to run.
    """

    def __init__(self, provider: ProposalProvider, goal: str, policy: dict[str, Any],
                 label_field: str = "strategy", dataset_id: str | None = None) -> None:
        self.provider = provider
        self.goal = goal
        self.policy = policy
        self.label_field = label_field
        # Optional focus: plan from the latest verified run on this dataset instead of
        # the latest run overall (which may be on a dataset the ladder cannot use).
        self.dataset_id = dataset_id

    def plan(self, observation: dict[str, Any]) -> Plan:
        runs = observation["completed_runs"]
        goal = self.goal
        dataset_prefix = None
        from .self_model import build_self_model, planner_context

        self_model = build_self_model()
        if self.goal.strip().lower() == "application-auto":
            # Auto-select only within the scored Solaceo AI downstream-application
            # track. This does not select Solaceo Autonomous's program-level GAI work.
            priority = self_model["next_research_priority"]
            goal = priority["goal"]
            dataset_prefix = priority.get("dataset_prefix")
        if self.dataset_id:
            focus = [r for r in runs if self.dataset_id in r["dataset_ids"]]
        elif dataset_prefix:
            # Never select a sealed/fresh test set for optimization. Only already
            # exposed/used-as-development data can drive an automatic experiment.
            from .test_set_ledger import ledger

            eligible = {row["dataset_id"] for row in ledger()
                        if row["status"] in {"development", "exposed", "used for selection"}}
            focus = [r for r in runs if r["dataset_ids"] and set(r["dataset_ids"]).issubset(eligible)
                     and any(ds.startswith(dataset_prefix) for ds in r["dataset_ids"])]
        else:
            focus = runs
        if not focus:
            raise CycleBlocked("No verified evidence yet; run a baseline cycle first.")
        evidence = {key: focus[-1][key] for key in EVIDENCE_FIELDS}
        compact_model = planner_context(self_model)
        if self.goal.strip().lower() == "application-auto":
            from . import grounded_memory

            grounded_memory.sync_downstream_failure_memories()
            mem = grounded_memory.retrieve_memories(
                "downstream", allowed_scopes={"research_internal"}, limit=4
            )
            if mem["entries"]:
                compact_model = {
                    **compact_model,
                    "grounded_downstream_failures": [
                        {"claim": e["claim"], "source": e["provenance"]} for e in mem["entries"]
                    ],
                }
        proposal = draft_proposal(self.provider, goal, evidence_summary=evidence,
                                  self_model_summary=compact_model)["proposal"]
        dataset_id = proposal["dataset_version"].split("@", 1)[0]
        already_run = {
            model_id
            for run in runs if dataset_id in run["dataset_ids"]
            for model_id in run["development_metrics"]
        }
        allowed = set(self.policy.get("allowed_operations", []))
        for operation in OPERATION_LADDER:
            if (operation in allowed and set(proposal["metrics"]) <= OPERATION_METRICS[operation]
                    and OPERATION_MODEL_IDS[operation] not in already_run):
                return Plan(proposal, operation, dataset_id, {"label_field": self.label_field}, evidence)
        raise CycleBlocked(
            "No approved operation left that can test this proposal. "
            "A human needs to implement and approve a new operation."
        )


class LadderPlanner:
    """Offline planner: propose the next untried operation on the ladder.

    Used when no language model is configured. It aims to beat the best verified score
    on the dataset by a fixed margin, so the result is a clear yes or no.
    """

    MARGIN = 0.1

    def __init__(self, dataset_id: str, policy: dict[str, Any], label_field: str = "strategy") -> None:
        self.dataset_id = dataset_id
        self.policy = policy
        self.label_field = label_field

    def plan(self, observation: dict[str, Any]) -> Plan:
        # Compare like with like: grouped (stricter) scores are a different protocol.
        def loo_scores(run: dict[str, Any]) -> list[float]:
            return [m.get("accuracy", 0.0) for k, m in run["development_metrics"].items() if not k.endswith("-grouped")]

        runs = [r for r in observation["completed_runs"] if self.dataset_id in r["dataset_ids"] and loo_scores(r)]
        if not runs:
            raise CycleBlocked("No verified evidence on this dataset; run a baseline cycle first.")
        best = max(runs, key=lambda r: max(loo_scores(r)))
        best_accuracy = max(loo_scores(best))
        tried = {model_id for r in runs for model_id in r["development_metrics"]}
        allowed = set(self.policy.get("allowed_operations", []))
        operation = next((op for op in OPERATION_LADDER
                          if op in allowed and OPERATION_MODEL_IDS[op] not in tried), None)
        if operation is None:
            raise CycleBlocked("No approved operation left that can test this proposal. "
                               "A human needs to implement and approve a new operation.")
        target = f"{min(1.0, best_accuracy + self.MARGIN):.4f}".rstrip("0").rstrip(".")
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        proposal = {
            "proposal_id": f"{operation.split('_v')[0].replace('_', '-')}-{self.dataset_id}-{stamp}"[:64],
            "goal": f"Beat the best verified accuracy on {self.dataset_id}.",
            "hypothesis": f"{operation} raises accuracy to at least {target}, above the best verified {best_accuracy:.4f}.",
            "objective": best["objective"],
            "dataset_class": "synthetic_development",
            "dataset_version": self.dataset_id,
            "split": "development",
            "baseline_id": best["baseline_id"],
            "metrics": ["accuracy", "macro_f1"],
            "stop_conditions": [f"metric:accuracy:>=:{target}", "guard:dataset_integrity"],
            "rationale": f"Next untried approved operation after verified run {best['run_id']}.",
            "limitations": ["Synthetic development data only.", "Leave-one-out on a small set; directional, not validation."],
        }
        evidence = {key: best[key] for key in EVIDENCE_FIELDS}
        return Plan(proposal, operation, self.dataset_id, {"label_field": self.label_field}, evidence)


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
    prior = [plan.evidence] if plan.evidence else [
        r for r in observation["completed_runs"] if r["run_id"] == plan.proposal["baseline_id"]
    ]
    if prior:
        review = proposal_preflight(plan.proposal, prior[0])
        blockers += review.get("blockers", [])
        warnings += review.get("warnings", [])
    elif plan.proposal["baseline_id"] != "none" and not plan.evidence:
        blockers.append("baseline_run_not_verified")
    return {"status": "blocked" if blockers else "ready", "blockers": blockers, "warnings": warnings}


def run_cycle(planner: Planner, *, operator_attests_development_only: bool) -> dict[str, Any]:
    report: dict[str, Any] = {"started_utc": datetime.now(UTC).isoformat(), "stages": {}}
    policy = _load_policy()

    observation = observe()
    report["stages"]["observe"] = {"completed_runs": len(observation["completed_runs"]), "datasets": observation["datasets"]}

    try:
        plan = planner.plan(observation)
    except PlannerError as exc:
        raise CycleBlocked(f"Planner failed: {exc}") from exc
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
    # The policy wall-clock limit applies to the approved operation itself. Planning time
    # (a slow local model on a CPU runner) has its own timeout in the provider.
    execution_started = time.monotonic()
    result = OPERATIONS[plan.operation](dataset_path, **plan.operation_args)
    elapsed = time.monotonic() - execution_started
    wall_limit = int(policy["limits"].get("operation_wall_seconds", {}).get(plan.operation,
                                                                        policy["limits"]["max_wall_seconds"]))
    if elapsed > wall_limit:
        raise CycleBlocked("Cycle exceeded the policy wall-clock limit; result discarded.")
    report["stages"]["execute"] = {"operation": plan.operation, "elapsed_seconds": round(elapsed, 3), **result}

    dataset_status = cp.verify_dataset(plan.dataset_id)
    summary = {
        "evidence_type": "synthetic_development_summary_v1",
        "experiment_id": run_id,
        "dataset_ids": [plan.dataset_id],
        "dataset_sha256": {plan.dataset_id: dataset_status["content_sha256"]},
        "method": result["method"][:500],
        "development_metrics": result.get("models") or {result["model_id"]: result["metrics"]},
        "limitations": proposal["limitations"],
    }
    summary_path = cp.RUNS / run_id / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    report["stages"]["record"] = cp.record_completion(
        run_id, str(summary_path), operator_attests_development_only=operator_attests_development_only
    )

    # Close the loop: the new finding must be visible to the next cycle's observe stage.
    visible = any(r["run_id"] == run_id for r in history.verified_completed_runs())
    targets = {}
    for condition in proposal["stop_conditions"]:
        parts = condition.split(":")
        observed_metrics = result.get("metrics", {})
        if len(parts) == 4 and parts[0] == "metric" and parts[2] == ">=" and parts[1] in observed_metrics:
            targets[parts[1]] = {"target": float(parts[3]), "observed": observed_metrics[parts[1]],
                                 "met": observed_metrics[parts[1]] >= float(parts[3])}
    report["stages"]["evaluate"] = {
        "recorded_in_knowledge_base": visible,
        "targets": targets,
        "hypothesis_supported": bool(targets) and all(t["met"] for t in targets.values()),
        "measurement_only": plan.operation in MEASUREMENT_OPERATIONS,
        "promotion": "requires human review",
    }
    report["status"] = "completed" if visible else "recorded_but_not_visible"
    report["run_id"] = run_id
    (cp.RUNS / run_id / "cycle-report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one governed Solaceo Autonomous cycle")
    parser.add_argument("--planner", choices=["baseline", "ladder", "benchmark", "router", "backstop", "backstop2", "backstop3", "backstop4", "backstop5", "backstop6", "backstop7", "backstop8", "backstop9", "backstop10", "backstop11", "backstop11-distilled", "backstop11-distilled-all", "backstop11-budget", "backstop11-background", "intent-logreg", *REPLY_PLANNERS, "gemini", "local"], default="baseline")
    parser.add_argument("--goal", help="Research goal; 'application-auto' selects from Solaceo AI track evidence")
    parser.add_argument("--dataset", help="Registered synthetic development dataset ID (baseline planner)")
    parser.add_argument("--label-field", default="strategy")
    parser.add_argument("--group-field", default="pair_id", help="Group to hold out together (benchmark planner)")
    parser.add_argument("--attest-development-only", action="store_true",
                        help="Operator attests the dataset is synthetic development data")
    args = parser.parse_args(argv)
    try:
        if args.planner in ("gemini", "local"):
            if not args.goal:
                parser.error(f"--goal is required with --planner {args.planner}")
            provider: ProposalProvider = (OllamaProposalProvider.from_project_config() if args.planner == "local"
                                          else GeminiProposalProvider.from_project_config())
            planner: Planner = ModelPlanner(provider, args.goal, _load_policy(), args.label_field,
                                            dataset_id=args.dataset)
        else:
            if not args.dataset:
                parser.error("--dataset is required with --planner baseline/ladder")
            if args.planner == "ladder":
                planner = LadderPlanner(args.dataset, _load_policy(), args.label_field)
            elif args.planner in REPLY_PLANNERS:
                planner = BaselinePlanner(args.dataset, args.label_field, REPLY_PLANNERS[args.planner])
            elif args.planner in ("backstop11-distilled", "backstop11-distilled-all", "backstop11-budget",
                                  "backstop11-background"):
                extra: dict[str, Any] = {}
                if args.planner in ("backstop11-budget", "backstop11-background"):
                    extra["judge_budget"] = CASCADE_JUDGE_BUDGET
                if args.planner == "backstop11-background":
                    extra["judge_background"] = True  # reply on the fast path; the judge escalates after
                train = (distilled_train_sets() if args.planner == "backstop11-distilled-all"
                         else [DISTILLED_TRAIN_SET])
                planner = BaselinePlanner(args.dataset, args.label_field, "router_backstop_eval_v11",
                                          train_datasets=train,
                                          traffic_datasets=list(DISTILLED_TRAFFIC_SETS),
                                          calibration_holdout=DISTILLED_CALIBRATION_HOLDOUT, **extra)
            elif args.planner == "backstop11":
                planner = BaselinePlanner(args.dataset, args.label_field, "router_backstop_eval_v11")
            elif args.planner == "backstop10":
                planner = BaselinePlanner(args.dataset, args.label_field, "router_backstop_eval_v10")
            elif args.planner == "intent-logreg":
                planner = BaselinePlanner(args.dataset, args.label_field, "embedding_logreg_grouped_v1",
                                          group_field=args.group_field)
            elif args.planner == "backstop9":
                planner = BaselinePlanner(args.dataset, args.label_field, "router_backstop_eval_v9")
            elif args.planner == "backstop8":
                planner = BaselinePlanner(args.dataset, args.label_field, "router_backstop_eval_v8")
            elif args.planner == "backstop7":
                planner = BaselinePlanner(args.dataset, args.label_field, "router_backstop_eval_v7")
            elif args.planner == "backstop6":
                planner = BaselinePlanner(args.dataset, args.label_field, "router_backstop_eval_v6")
            elif args.planner == "backstop5":
                planner = BaselinePlanner(args.dataset, args.label_field, "router_backstop_eval_v5")
            elif args.planner == "backstop4":
                planner = BaselinePlanner(args.dataset, args.label_field, "router_backstop_eval_v4")
            elif args.planner == "backstop3":
                planner = BaselinePlanner(args.dataset, args.label_field, "router_backstop_eval_v3")
            elif args.planner == "backstop2":
                planner = BaselinePlanner(args.dataset, args.label_field, "router_backstop_eval_v2")
            elif args.planner == "backstop":
                planner = BaselinePlanner(args.dataset, args.label_field, "router_backstop_eval_v1")
            elif args.planner == "router":
                planner = BaselinePlanner(args.dataset, args.label_field, "solaceo_router_eval_v1")
            elif args.planner == "benchmark":
                planner = BaselinePlanner(args.dataset, args.label_field, "group_holdout_benchmark_v1",
                                          group_field=args.group_field)
            else:
                planner = BaselinePlanner(args.dataset, args.label_field)
        report = run_cycle(planner, operator_attests_development_only=args.attest_development_only)
    except (CycleBlocked, cp.PolicyError, history.ResearchHistoryError, OSError, ValueError) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)}, indent=2))
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "completed" else 3


if __name__ == "__main__":
    raise SystemExit(main())

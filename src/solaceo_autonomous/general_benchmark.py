"""Independent runner and comparative evaluator for Solaceo's general benchmark.

Supports multi-dimension suites (tool use, reasoning, planning, memory, transfer),
manifest hash verification, split/exposure boundaries, paired baseline comparisons,
uncertainty reporting, and optional bounded Claude Haiku 5.5 evaluation.

    python -m solaceo_autonomous.general_benchmark --validate-only
    python -m solaceo_autonomous.general_benchmark --run-baselines
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

from .general_benchmark_agents import (
    ClaudeBenchmarkAgent,
    MemoryPlanClaudeAgent,
    OptimalPolicyBaseline,
    SeededRandomAgent,
    SingleStepAblationAgent,
)
from .general_benchmark_stats import build_general_report, paired_comparison
from .general_benchmark_worlds import (
    DIMENSIONS,
    MAX_WORLD_STEPS,
    BenchmarkWorld,
    WorldError,
    build_world,
)
from .run_provenance import sign_payload

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_DIR = REPO_ROOT / "benchmarks" / "general_capability"
DEFAULT_MANIFEST = BENCHMARK_DIR / "manifest.json"
DEFAULT_DEV_SUITE = BENCHMARK_DIR / "general_suite_dev_v1.json"
MAX_SUITE_BYTES = 4 * 1024 * 1024
MAX_TASKS = 500
TASK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
REQUIRED_TASK_FIELDS = {
    "task_id", "dimension", "family", "generator_id", "split",
    "world_type", "prompt", "spec",
}
EVALUATOR_FILES = [
    Path(__file__).resolve(),
    Path(__file__).resolve().with_name("general_benchmark_worlds.py"),
    Path(__file__).resolve().with_name("general_benchmark_stats.py"),
]


class GeneralBenchmarkError(ValueError):
    """Raised when a suite, manifest, split policy, or run request is invalid."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_manifest(path: Path = DEFAULT_MANIFEST) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise GeneralBenchmarkError("benchmark manifest must be a regular non-symlink file")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise GeneralBenchmarkError("benchmark manifest is not valid UTF-8 JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("suites"), list):
        raise GeneralBenchmarkError("benchmark manifest is missing suites list")
    return data


def _validate_suite_data(suite: Any, *, expected_split: str | None = None) -> None:
    if not isinstance(suite, dict) or set(suite) != {"suite_id", "version", "split", "provenance", "tasks"}:
        raise GeneralBenchmarkError("suite top-level fields do not match the general benchmark contract")
    split = suite["split"]
    if split not in {"development", "validation", "held_back"}:
        raise GeneralBenchmarkError(f"unsupported suite split: {split!r}")
    if expected_split and split != expected_split:
        raise GeneralBenchmarkError(f"expected split {expected_split!r}, found {split!r}")
    prov = suite["provenance"]
    if not isinstance(prov, str) or not 12 <= len(prov) <= 1000:
        raise GeneralBenchmarkError("suite provenance is missing or invalid")
    if "clinical" in prov.lower() and not re.search(r"\bno\b[^.;]*\bclinical\b", prov.lower()):
        raise GeneralBenchmarkError("clinical or private user data is prohibited in general benchmarks")
    tasks = suite["tasks"]
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= MAX_TASKS:
        raise GeneralBenchmarkError("suite must contain 1 to 500 tasks")

    seen: set[str] = set()
    for idx, task in enumerate(tasks):
        if not isinstance(task, dict) or set(task) != REQUIRED_TASK_FIELDS:
            raise GeneralBenchmarkError(f"task {idx} fields do not match the general benchmark contract")
        tid = task["task_id"]
        if not isinstance(tid, str) or not TASK_ID_RE.fullmatch(tid) or tid in seen:
            raise GeneralBenchmarkError(f"task {idx} has missing, invalid, or duplicate task_id")
        seen.add(tid)
        if task["split"] != split:
            raise GeneralBenchmarkError(f"task {tid} split {task['split']!r} does not match suite split {split!r}")
        if task["dimension"] not in DIMENSIONS:
            raise GeneralBenchmarkError(f"task {tid} has unsupported dimension: {task['dimension']!r}")
        if not isinstance(task["family"], str) or not 1 <= len(task["family"]) <= 128:
            raise GeneralBenchmarkError(f"task {tid} has invalid family")
        if not isinstance(task["generator_id"], str) or not 1 <= len(task["generator_id"]) <= 128:
            raise GeneralBenchmarkError(f"task {tid} has invalid generator_id")
        if not isinstance(task["prompt"], str) or not 12 <= len(task["prompt"]) <= 2000:
            raise GeneralBenchmarkError(f"task {tid} prompt length is invalid")
        try:
            build_world(task)
        except (WorldError, KeyError, TypeError, ValueError) as exc:
            raise GeneralBenchmarkError(f"task {tid} failed world construction: {exc}") from None


def load_suite(
    path: str | Path = DEFAULT_DEV_SUITE,
    *,
    allow_validation: bool = False,
    evaluator_mode: bool = False,
    manifest_path: Path | None = DEFAULT_MANIFEST,
) -> tuple[dict[str, Any], bytes, str]:
    """Load, verify manifest digest, enforce split isolation, and validate a suite."""
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise GeneralBenchmarkError("suite must be a regular non-symlink file")
    raw = source.read_bytes()
    if not raw or len(raw) > MAX_SUITE_BYTES:
        raise GeneralBenchmarkError("suite is empty or exceeds the 4 MiB limit")
    try:
        suite = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise GeneralBenchmarkError("suite is not valid UTF-8 JSON") from None
    _validate_suite_data(suite)

    split = suite["split"]
    if split == "validation" and not (allow_validation or evaluator_mode):
        raise GeneralBenchmarkError("validation split requires --allow-validation or --evaluator-mode")
    if split == "held_back" and not evaluator_mode:
        raise GeneralBenchmarkError("held_back split is restricted to --evaluator-mode")

    exposure_status = {
        "development": "visible_development",
        "validation": "fixed_validation",
        "held_back": "unexposed_holdout",
    }[split]

    if manifest_path is not None and manifest_path.is_file():
        manifest = load_manifest(manifest_path)
        digest = _sha256(raw)
        entry = next((s for s in manifest["suites"] if s.get("suite_id") == suite["suite_id"]), None)
        if entry is None:
            raise GeneralBenchmarkError(f"suite {suite['suite_id']!r} is not registered in {manifest_path.name}")
        if entry.get("sha256") != digest:
            raise GeneralBenchmarkError(f"suite {suite['suite_id']!r} SHA-256 does not match manifest")
        if entry.get("split") != split:
            raise GeneralBenchmarkError(f"suite {suite['suite_id']!r} split does not match manifest")
        exposure_status = str(entry.get("exposure_status", exposure_status))

    return suite, raw, exposure_status


def run_episode(task: dict[str, Any], agent: Any, *, max_steps: int = MAX_WORLD_STEPS) -> dict[str, Any]:
    """Execute one task episode in an isolated world with strict observation boundaries."""
    world: BenchmarkWorld = build_world(task)
    observation = world.initial_observation()
    tools = copy.deepcopy(observation["tools"])
    base_context = {
        k: observation[k]
        for k in ("task_id", "dimension", "prompt")
        if k in observation
    }
    history: list[dict[str, Any]] = []
    for _ in range(max_steps):
        action = agent.act(observation, list(history))
        result = world.call(action)
        history.append({"action": action if isinstance(action, dict) else None, "result": result})
        if getattr(world, "done", False):
            break
        observation = {**base_context, "last_result": result, "tools": copy.deepcopy(tools)}
    if hasattr(world, "finalize_step_limit"):
        world.finalize_step_limit()  # type: ignore[attr-defined]
    return world.evaluate()


def evaluate_agent(
    suite_path: str | Path,
    agent: Any,
    *,
    claim_level: str,
    allow_validation: bool = False,
    evaluator_mode: bool = False,
    manifest_path: Path | None = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    """Run ``agent`` across every task in ``suite_path`` and return a scored report."""
    suite, raw, exposure_status = load_suite(
        suite_path,
        allow_validation=allow_validation,
        evaluator_mode=evaluator_mode,
        manifest_path=manifest_path,
    )
    t0 = time.monotonic()
    episodes = [run_episode(task, agent) for task in suite["tasks"]]
    duration_seconds = round(time.monotonic() - t0, 3)
    # Keep evaluator-only feedback out of redacted or non-development runs,
    # including any future world that forgets to check its own split.
    if evaluator_mode or suite["split"] != "development" or exposure_status != "visible_development":
        for episode in episodes:
            episode.pop("development_diagnostics", None)
    usage = agent.budget_report() if hasattr(agent, "budget_report") else None
    report = build_general_report(
        suite=suite,
        suite_bytes=raw,
        episodes=episodes,
        agent_id=agent.agent_id,
        claim_level=claim_level,
        exposure_status=exposure_status,
        evaluator_paths=EVALUATOR_FILES,
        redact_episode_details=evaluator_mode,
        agent_usage=usage,
    )
    report["duration_seconds"] = duration_seconds
    return sign_payload(report)


def run_baselines_and_compare(
    suite_path: str | Path = DEFAULT_DEV_SUITE,
    *,
    allow_validation: bool = False,
    evaluator_mode: bool = False,
    manifest_path: Path | None = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    """Run optimal, single-step ablation, and seeded random baselines with paired deltas."""
    optimal = evaluate_agent(
        suite_path, OptimalPolicyBaseline(),
        claim_level="infrastructure_baseline_only",
        allow_validation=allow_validation, evaluator_mode=evaluator_mode, manifest_path=manifest_path,
    )
    ablation = evaluate_agent(
        suite_path, SingleStepAblationAgent(),
        claim_level="ablation_baseline_only",
        allow_validation=allow_validation, evaluator_mode=evaluator_mode, manifest_path=manifest_path,
    )
    chance = evaluate_agent(
        suite_path, SeededRandomAgent(seed=0),
        claim_level="chance_baseline_only",
        allow_validation=allow_validation, evaluator_mode=evaluator_mode, manifest_path=manifest_path,
    )
    return sign_payload({
        "benchmark_version": "solaceo-general-capability-v2",
        "reports": {
            "optimal_symbolic": optimal,
            "single_step_ablation": ablation,
            "seeded_random": chance,
        },
        "paired_comparisons": {
            "optimal_vs_single_step_ablation": paired_comparison(optimal, ablation),
            "optimal_vs_seeded_random": paired_comparison(optimal, chance),
            "single_step_ablation_vs_seeded_random": paired_comparison(ablation, chance),
        },
    })


def validate_all_registered(
    manifest_path: Path = DEFAULT_MANIFEST,
    *,
    allow_missing_holdout: bool = False,
) -> dict[str, Any]:
    """Verify every registered suite in ``manifest.json``."""
    manifest = load_manifest(manifest_path)
    checked: list[dict[str, Any]] = []
    for entry in manifest["suites"]:
        rel_path = entry["path"]
        suite_path = REPO_ROOT / rel_path
        if allow_missing_holdout and entry.get("split") == "held_back" and not suite_path.exists():
            checked.append({
                "suite_id": entry["suite_id"],
                "split": "held_back",
                "exposure_status": entry.get("exposure_status", "unexposed_holdout"),
                "task_count": entry.get("task_count"),
                "dimensions": entry.get("dimensions", []),
                "sha256": entry.get("sha256"),
                "status": "omitted_in_candidate_archive",
            })
            continue
        suite, raw, exposure = load_suite(
            suite_path,
            allow_validation=True,
            evaluator_mode=True,
            manifest_path=manifest_path,
        )
        dims = sorted({t["dimension"] for t in suite["tasks"]})
        checked.append({
            "suite_id": suite["suite_id"],
            "split": suite["split"],
            "exposure_status": exposure,
            "task_count": len(suite["tasks"]),
            "dimensions": dims,
            "sha256": _sha256(raw),
            "status": "verified",
        })
    return {"status": "all_registered_suites_valid", "suites": checked}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Solaceo Autonomous multi-dimension general-capability benchmark")
    parser.add_argument("--suite", type=Path, default=DEFAULT_DEV_SUITE,
                        help="Path to a registered general benchmark JSON suite")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--validate-only", action="store_true", help="Validate registered suites and manifest hashes")
    mode.add_argument("--run-baselines", action="store_true", help="Run paired deterministic baselines")
    mode.add_argument("--run-claude", action="store_true", help="Run bounded Claude Haiku 5.5 against baselines")
    mode.add_argument("--run-memory-ablation", action="store_true",
                      help="Compare grounded-memory Claude Haiku against raw Claude Haiku")
    mode.add_argument("--run-specialist-ablation", action="store_true",
                      help="Compare sequential SpecialistBenchmarkAgent against MemoryPlanClaudeAgent and raw Claude Haiku")
    parser.add_argument("--no-distill", action="store_true",
                        help="Leave stored skills unchanged after a development specialist ablation")
    parser.add_argument("--allow-validation", action="store_true", help="Permit evaluating validation split")
    parser.add_argument("--evaluator-mode", action="store_true", help="Independent evaluator mode for held-back split")
    parser.add_argument("--max-budget-usd", type=float, default=0.25, help="Budget cap for --run-claude")
    parser.add_argument("--out", type=Path, help="Write JSON output to a new file (refuses overwrite)")
    args = parser.parse_args(argv)

    try:
        if args.validate_only:
            output: dict[str, Any] = validate_all_registered()
        elif args.run_baselines:
            output = run_baselines_and_compare(
                args.suite,
                allow_validation=args.allow_validation,
                evaluator_mode=args.evaluator_mode,
            )
        elif args.run_memory_ablation:
            raw_claude = evaluate_agent(
                args.suite,
                ClaudeBenchmarkAgent(max_budget_usd=args.max_budget_usd),
                claim_level="model_agent_evaluation",
                allow_validation=args.allow_validation,
                evaluator_mode=args.evaluator_mode,
            )
            mem_claude = evaluate_agent(
                args.suite,
                MemoryPlanClaudeAgent(max_budget_usd=args.max_budget_usd),
                claim_level="model_agent_evaluation",
                allow_validation=args.allow_validation,
                evaluator_mode=args.evaluator_mode,
            )
            output = sign_payload({
                "benchmark_version": "solaceo-general-capability-v2",
                "reports": {"raw_claude_haiku": raw_claude, "memory_claude_haiku": mem_claude},
                "paired_comparisons": {
                    "memory_vs_raw_claude": paired_comparison(mem_claude, raw_claude),
                },
            })
        elif args.run_specialist_ablation:
            from .specialist_team import SpecialistBenchmarkAgent, UnifiedAdaptiveAgent

            raw_claude = evaluate_agent(
                args.suite,
                ClaudeBenchmarkAgent(max_budget_usd=args.max_budget_usd),
                claim_level="model_agent_evaluation",
                allow_validation=args.allow_validation,
                evaluator_mode=args.evaluator_mode,
            )
            mem_claude = evaluate_agent(
                args.suite,
                MemoryPlanClaudeAgent(max_budget_usd=args.max_budget_usd),
                claim_level="model_agent_evaluation",
                allow_validation=args.allow_validation,
                evaluator_mode=args.evaluator_mode,
            )
            spec_claude = evaluate_agent(
                args.suite,
                SpecialistBenchmarkAgent(max_budget_usd=args.max_budget_usd),
                claim_level="model_agent_evaluation",
                allow_validation=args.allow_validation,
                evaluator_mode=args.evaluator_mode,
            )
            unified_claude = evaluate_agent(
                args.suite,
                UnifiedAdaptiveAgent(max_budget_usd=args.max_budget_usd),
                claim_level="model_agent_evaluation",
                allow_validation=args.allow_validation,
                evaluator_mode=args.evaluator_mode,
            )
            if not args.no_distill and not args.evaluator_mode and raw_claude.get("split") == "development":
                try:
                    from .grounded_memory import distill_and_prune_skills

                    distill_and_prune_skills(mem_claude, baseline_report=raw_claude)
                except Exception:
                    pass
            output = sign_payload({
                "benchmark_version": "solaceo-general-capability-v2",
                "reports": {
                    "raw_claude_haiku": raw_claude,
                    "memory_claude_haiku": mem_claude,
                    "specialist_claude_haiku": spec_claude,
                    "unified_claude_haiku": unified_claude,
                },
                "paired_comparisons": {
                    "memory_vs_raw_claude": paired_comparison(mem_claude, raw_claude),
                    "specialist_vs_raw_claude": paired_comparison(spec_claude, raw_claude),
                    "specialist_vs_memory_claude": paired_comparison(spec_claude, mem_claude),
                    "unified_vs_raw_claude": paired_comparison(unified_claude, raw_claude),
                    "unified_vs_memory_claude": paired_comparison(unified_claude, mem_claude),
                    "unified_vs_specialist_claude": paired_comparison(unified_claude, spec_claude),
                },
            })
        else:
            baselines = run_baselines_and_compare(
                args.suite,
                allow_validation=args.allow_validation,
                evaluator_mode=args.evaluator_mode,
            )
            claude_agent = ClaudeBenchmarkAgent(max_budget_usd=args.max_budget_usd)
            claude_report = evaluate_agent(
                args.suite,
                claude_agent,
                claim_level="model_agent_evaluation",
                allow_validation=args.allow_validation,
                evaluator_mode=args.evaluator_mode,
            )
            output = sign_payload({
                **baselines,
                "reports": {**baselines["reports"], "claude_haiku": claude_report},
                "paired_comparisons": {
                    **baselines["paired_comparisons"],
                    "claude_vs_single_step_ablation": paired_comparison(
                        claude_report, baselines["reports"]["single_step_ablation"]
                    ),
                    "claude_vs_optimal_symbolic": paired_comparison(
                        claude_report, baselines["reports"]["optimal_symbolic"]
                    ),
                },
            })
        rendered = json.dumps(output, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
        if args.out:
            if args.out.exists() or args.out.is_symlink():
                raise GeneralBenchmarkError("--out must name a new file; refusing to overwrite")
            args.out.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(rendered)
        else:
            print(rendered, end="")
        return 0
    except (OSError, ValueError, GeneralBenchmarkError) as exc:
        print(f"general_benchmark: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

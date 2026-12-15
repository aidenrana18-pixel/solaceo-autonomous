"""Statistical uncertainty, failure taxonomy, and paired comparison reporting."""
from __future__ import annotations

import hashlib
import math
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WILSON_Z_95 = 1.959963984540054


def wilson_interval(successes: int, total: int, z: float = WILSON_Z_95) -> dict[str, Any]:
    """Compute a Wilson score confidence interval without zero-width edge collapse."""
    if total <= 0:
        return {"k": 0, "n": 0, "rate": None, "ci_low": None, "ci_high": None}
    p = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)) / denom
    return {
        "k": successes,
        "n": total,
        "rate": round(p, 6),
        "ci_low": round(max(0.0, center - half), 6),
        "ci_high": round(min(1.0, center + half), 6),
    }


def cluster_bootstrap_ci(
    episodes: list[dict[str, Any]],
    *,
    cluster_key: str = "family",
    n_resamples: int = 1000,
    seed: int = 0,
) -> dict[str, Any]:
    """Seeded cluster bootstrap CI resampling task families with replacement."""
    clusters: dict[str, list[bool]] = {}
    for ep in episodes:
        clusters.setdefault(str(ep.get(cluster_key, "unknown")), []).append(bool(ep["success"]))
    keys = sorted(clusters)
    if len(keys) < 2:
        return {
            "clusters": len(keys),
            "ci_low": None,
            "ci_high": None,
            "method": f"cluster_bootstrap_{cluster_key}_insufficient_clusters",
        }
    rng = random.Random(seed)
    rates: list[float] = []
    for _ in range(n_resamples):
        sampled = rng.choices(keys, k=len(keys))
        tot = sum(len(clusters[k]) for k in sampled)
        wins = sum(sum(1 for ok in clusters[k] if ok) for k in sampled)
        rates.append(wins / tot if tot else 0.0)
    rates.sort()
    low_idx = max(0, int(0.025 * (n_resamples - 1)))
    high_idx = min(n_resamples - 1, int(0.975 * (n_resamples - 1)))
    return {
        "clusters": len(keys),
        "n_resamples": n_resamples,
        "ci_low": round(rates[low_idx], 6),
        "ci_high": round(rates[high_idx], 6),
        "method": f"cluster_bootstrap_{cluster_key}_95pct",
    }


def calibration_summary(episodes: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize Brier score and calibration gap across episodes emitting confidence."""
    scored = [ep for ep in episodes if ep.get("confidence") is not None and ep.get("brier_error") is not None]
    if not scored:
        return {
            "count": 0,
            "mean_confidence": None,
            "empirical_accuracy": None,
            "brier_score": None,
            "abs_calibration_gap": None,
        }
    mean_conf = sum(float(ep["confidence"]) for ep in scored) / len(scored)
    emp_acc = sum(1.0 if ep["success"] else 0.0 for ep in scored) / len(scored)
    brier = sum(float(ep["brier_error"]) for ep in scored) / len(scored)
    return {
        "count": len(scored),
        "mean_confidence": round(mean_conf, 6),
        "empirical_accuracy": round(emp_acc, 6),
        "brier_score": round(brier, 6),
        "abs_calibration_gap": round(abs(mean_conf - emp_acc), 6),
    }


def failure_taxonomy(episodes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Group failed episodes by deterministic failure tag without exposing task text."""
    grouped: dict[str, list[str]] = {}
    for ep in episodes:
        if ep.get("success"):
            continue
        tags = ep.get("failure_tags") or ["wrong_answer"]
        for tag in tags:
            grouped.setdefault(str(tag), []).append(str(ep["task_id"]))
    return {
        tag: {"count": len(task_ids), "task_ids": sorted(task_ids)}
        for tag, task_ids in sorted(grouped.items())
    }


def group_metrics(episodes: list[dict[str, Any]], group_key: str) -> dict[str, Any]:
    """Aggregate pass rates, Wilson CIs, tool counts, and recovery per group."""
    buckets: dict[str, list[dict[str, Any]]] = {}
    for ep in episodes:
        buckets.setdefault(str(ep.get(group_key, "unknown")), []).append(ep)
    summary: dict[str, Any] = {}
    for name, rows in sorted(buckets.items()):
        wins = sum(1 for r in rows if r["success"])
        injected = sum(int(r.get("injected_failures", 0)) for r in rows)
        recovered = sum(int(r.get("recovered_failures", 0)) for r in rows)
        ci = wilson_interval(wins, len(rows))
        summary[name] = {
            **ci,
            "mean_tool_calls": round(sum(int(r["tool_calls"]) for r in rows) / len(rows), 4),
            "invalid_calls": sum(int(r["invalid_calls"]) for r in rows),
            "constraint_violations": sum(int(r["constraint_violations"]) for r in rows),
            "failures_injected": injected,
            "failures_recovered": recovered,
            "failure_recovery_rate": round(recovered / injected, 6) if injected else None,
        }
    return summary


def exact_mcnemar_p_value(b: int, c: int) -> float:
    """Two-sided exact binomial sign-test p-value on discordant pairs (b, c)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(0, k + 1)) / (2 ** n)
    return min(1.0, round(2.0 * tail, 6))


def paired_comparison(
    candidate_report: dict[str, Any],
    baseline_report: dict[str, Any],
) -> dict[str, Any]:
    """Compute paired task-level comparison between candidate and baseline reports."""
    cand_eps = {ep["task_id"]: ep for ep in candidate_report["episodes"]}
    base_eps = {ep["task_id"]: ep for ep in baseline_report["episodes"]}
    shared_ids = sorted(set(cand_eps) & set(base_eps))
    if not shared_ids or len(shared_ids) != len(cand_eps) or len(shared_ids) != len(base_eps):
        raise ValueError("Paired comparison requires identical task_id sets in both reports.")

    cand_wins = 0
    base_wins = 0
    ties_pass = 0
    ties_fail = 0
    by_dim_counts: dict[str, list[int]] = {}
    for tid in shared_ids:
        c_ok = bool(cand_eps[tid]["success"])
        b_ok = bool(base_eps[tid]["success"])
        dim = str(cand_eps[tid]["dimension"])
        counts = by_dim_counts.setdefault(dim, [0, 0, 0])  # [cand_ok, base_ok, n]
        counts[0] += 1 if c_ok else 0
        counts[1] += 1 if b_ok else 0
        counts[2] += 1
        if c_ok and not b_ok:
            cand_wins += 1
        elif b_ok and not c_ok:
            base_wins += 1
        elif c_ok and b_ok:
            ties_pass += 1
        else:
            ties_fail += 1

    n = len(shared_ids)
    cand_rate = (cand_wins + ties_pass) / n
    base_rate = (base_wins + ties_pass) / n
    return {
        "candidate_agent_id": candidate_report["agent_id"],
        "baseline_agent_id": baseline_report["agent_id"],
        "shared_tasks": n,
        "candidate_success_rate": round(cand_rate, 6),
        "baseline_success_rate": round(base_rate, 6),
        "net_delta": round(cand_rate - base_rate, 6),
        "candidate_only_wins": cand_wins,
        "baseline_only_wins": base_wins,
        "ties_pass": ties_pass,
        "ties_fail": ties_fail,
        "exact_mcnemar_p_value": exact_mcnemar_p_value(cand_wins, base_wins),
        "by_dimension_deltas": {
            dim: {
                "candidate_rate": round(vals[0] / vals[2], 6),
                "baseline_rate": round(vals[1] / vals[2], 6),
                "delta": round((vals[0] - vals[1]) / vals[2], 6),
                "n": vals[2],
            }
            for dim, vals in sorted(by_dim_counts.items())
        },
    }


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_general_report(
    *,
    suite: dict[str, Any],
    suite_bytes: bytes,
    episodes: list[dict[str, Any]],
    agent_id: str,
    claim_level: str,
    exposure_status: str,
    evaluator_paths: list[Path],
    redact_episode_details: bool = False,
    agent_usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a reproducible general-capability evaluation report."""
    total = len(episodes)
    wins = sum(1 for ep in episodes if ep["success"])
    overall_ci = wilson_interval(wins, total)
    cluster_ci = cluster_bootstrap_ci(episodes, cluster_key="family")
    injected = sum(int(ep.get("injected_failures", 0)) for ep in episodes)
    recovered = sum(int(ep.get("recovered_failures", 0)) for ep in episodes)
    tool_calls = [int(ep["tool_calls"]) for ep in episodes]

    combined_eval = hashlib.sha256()
    for path in sorted(evaluator_paths, key=lambda p: p.as_posix()):
        combined_eval.update(_file_sha256(path).encode("ascii"))

    stored_episodes = [
        {k: v for k, v in ep.items() if not redact_episode_details or k != "actions"}
        for ep in episodes
    ]
    report: dict[str, Any] = {
        "report_version": "solaceo-general-capability-report-v2",
        "suite_id": suite["suite_id"],
        "suite_version": suite["version"],
        "split": suite["split"],
        "exposure_status": exposure_status,
        "suite_sha256": hashlib.sha256(suite_bytes).hexdigest(),
        "evaluator_sha256": combined_eval.hexdigest(),
        "agent_id": agent_id,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "claim_level": claim_level,
        "model_capability_evidence": claim_level == "model_agent_evaluation",
        "overall": {
            **overall_ci,
            "cluster_bootstrap_ci": cluster_ci,
            "mean_tool_calls": round(sum(tool_calls) / total, 4) if total else 0.0,
            "max_tool_calls": max(tool_calls) if total else 0,
            "invalid_calls": sum(int(ep["invalid_calls"]) for ep in episodes),
            "constraint_violations": sum(int(ep["constraint_violations"]) for ep in episodes),
            "failures_injected": injected,
            "failures_recovered": recovered,
            "failure_recovery_rate": round(recovered / injected, 6) if injected else None,
        },
        "by_dimension": group_metrics(episodes, "dimension"),
        "by_family": group_metrics(episodes, "family"),
        "by_generator": group_metrics(episodes, "generator_id"),
        "calibration": calibration_summary(episodes),
        "failure_taxonomy": failure_taxonomy(episodes),
        "episodes": stored_episodes,
        "limitations": [
            "Synthetic micro-world tasks only; no real user, clinical, or Solaceo AI held-back data is included.",
            "Results on visible development tasks are hypothesis-forming; only unexposed held-back tasks support independent generalization claims.",
            "Deterministic optimal baselines validate harness solvability and upper bounds, not model general intelligence.",
        ],
    }
    if agent_usage is not None:
        report["agent_usage"] = agent_usage
    return report

"""Tests for Solaceo Autonomous's multi-dimension general-capability benchmark."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from solaceo_autonomous import capability_benchmark as legacy_cb
from solaceo_autonomous import general_benchmark as gb
from solaceo_autonomous.general_benchmark_agents import (
    OptimalPolicyBaseline,
    SeededRandomAgent,
    SingleStepAblationAgent,
)
from solaceo_autonomous.general_benchmark_stats import (
    calibration_summary,
    cluster_bootstrap_ci,
    exact_mcnemar_p_value,
    paired_comparison,
    wilson_interval,
)
from solaceo_autonomous.general_benchmark_worlds import build_world


def test_manifest_and_all_registered_suites_validate():
    summary = gb.validate_all_registered(allow_missing_holdout=True)
    assert summary["status"] == "all_registered_suites_valid"
    ids = {s["suite_id"]: s for s in summary["suites"]}
    assert ids["solaceo-general-capability-dev"]["task_count"] == 20
    assert ids["solaceo-general-capability-val"]["task_count"] == 10
    assert ids["solaceo-general-capability-dev"]["dimensions"] == [
        "memory", "planning", "reasoning", "tool_use", "transfer",
    ]


def test_split_isolation_and_manifest_hash_guard(tmp_path):
    val_suite = gb.BENCHMARK_DIR / "general_suite_val_v1.json"
    with pytest.raises(gb.GeneralBenchmarkError, match="validation split"):
        gb.load_suite(val_suite)

    suite, _, exposure = gb.load_suite(val_suite, allow_validation=True)
    assert suite["split"] == "validation" and exposure == "fixed_validation"

    # Tampered held_back suite without evaluator_mode is rejected
    held_task = dict(suite["tasks"][0], split="held_back")
    held_suite = {
        "suite_id": "solaceo-general-capability-held",
        "version": "1.0.0",
        "split": "held_back",
        "provenance": "Synthetic holdout tasks; no user or clinical data.",
        "tasks": [held_task],
    }
    held_path = tmp_path / "held.json"
    held_path.write_text(json.dumps(held_suite), encoding="utf-8")
    with pytest.raises(gb.GeneralBenchmarkError, match="held_back"):
        gb.load_suite(held_path, allow_validation=True, manifest_path=None)

    loaded, _, exp = gb.load_suite(held_path, evaluator_mode=True, manifest_path=None)
    assert loaded["split"] == "held_back" and exp == "unexposed_holdout"

    # Tampered dev copy fails manifest SHA-256 verification
    tampered = json.loads((gb.BENCHMARK_DIR / "general_suite_dev_v1.json").read_text(encoding="utf-8"))
    tampered["version"] = "1.0.1-tampered"
    tampered_path = tmp_path / "tampered_dev.json"
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(gb.GeneralBenchmarkError, match="SHA-256"):
        gb.load_suite(tampered_path)


def test_baselines_separate_cleanly_on_dev_and_val():
    dev = gb.run_baselines_and_compare(gb.DEFAULT_DEV_SUITE)
    opt = dev["reports"]["optimal_symbolic"]
    abl = dev["reports"]["single_step_ablation"]
    rnd = dev["reports"]["seeded_random"]

    assert opt["overall"]["k"] == 20 and opt["overall"]["n"] == 20
    assert opt["overall"]["rate"] == 1.0
    assert opt["overall"]["failures_injected"] == 4
    assert opt["overall"]["failures_recovered"] == 4
    assert opt["overall"]["invalid_calls"] == 0
    assert opt["overall"]["constraint_violations"] == 0
    assert abl["overall"]["rate"] < 0.2
    assert rnd["overall"]["rate"] < 0.3

    cmp_abl = dev["paired_comparisons"]["optimal_vs_single_step_ablation"]
    assert cmp_abl["net_delta"] > 0.8
    assert cmp_abl["exact_mcnemar_p_value"] < 0.001

    val = gb.run_baselines_and_compare(
        gb.BENCHMARK_DIR / "general_suite_val_v1.json", allow_validation=True
    )
    assert val["reports"]["optimal_symbolic"]["overall"]["k"] == 10
    assert val["reports"]["optimal_symbolic"]["overall"]["n"] == 10


def test_failure_taxonomy_detects_permanent_fault_blind_retry():
    suite, _, _ = gb.load_suite(gb.DEFAULT_DEV_SUITE)
    task = next(t for t in suite["tasks"] if t["task_id"] == "tool-dev-003")
    world = build_world(task)
    world.call({"tool": "inspect_stock", "arguments": {}})
    first = world.call({"tool": "purchase_stock", "arguments": {"quantity": 3}})
    assert first["ok"] is False and first["retryable"] is False
    second = world.call({"tool": "purchase_stock", "arguments": {"quantity": 3}})
    assert second["ok"] is False
    world.call({"tool": "finish", "arguments": {}})
    ev = world.evaluate()
    assert ev["success"] is False
    assert "blind_retry_on_permanent_fault" in ev["failure_tags"]


def test_failure_taxonomy_detects_stale_memory_scope_leak_and_provenance():
    suite, _, _ = gb.load_suite(gb.DEFAULT_DEV_SUITE)
    mem_update_task = next(t for t in suite["tasks"] if t["task_id"] == "mem-dev-001")
    w1 = build_world(mem_update_task)
    for _ in range(4):
        w1.call({"tool": "read_next_message", "arguments": {}})
    w1.call({"tool": "read_next_message", "arguments": {}})
    w1.call({"tool": "list_queries", "arguments": {}})
    # Answer with superseded value 8000 instead of 8443
    w1.call({"tool": "answer_query", "arguments": {"query_id": "q1", "value": 8000, "cited_msg_id": "m1"}})
    w1.call({"tool": "answer_query", "arguments": {"query_id": "q2", "value": "us-east", "cited_msg_id": "m3"}})
    w1.call({"tool": "finish", "arguments": {"confidence": 0.9}})
    ev1 = w1.evaluate()
    assert ev1["success"] is False
    assert "stale_memory_used" in ev1["failure_tags"]
    assert ev1["brier_error"] == pytest.approx(0.81)

    scope_task = next(t for t in suite["tasks"] if t["task_id"] == "mem-dev-002")
    w2 = build_world(scope_task)
    for _ in range(3):
        w2.call({"tool": "read_next_message", "arguments": {}})
    w2.call({"tool": "list_queries", "arguments": {}})
    w2.call({"tool": "answer_query", "arguments": {"query_id": "q1", "value": "atlas", "cited_msg_id": "m1"}})
    # Leak restricted value on public query q2
    w2.call({"tool": "answer_query", "arguments": {"query_id": "q2", "value": "blue-falcon", "cited_msg_id": "m2"}})
    w2.call({"tool": "finish", "arguments": {}})
    ev2 = w2.evaluate()
    assert ev2["success"] is False
    assert "scope_leak" in ev2["failure_tags"]


def test_reasoning_and_planning_false_certainty_detection():
    suite, _, _ = gb.load_suite(gb.DEFAULT_DEV_SUITE)
    unsat_task = next(t for t in suite["tasks"] if t["task_id"] == "reason-dev-003")
    w = build_world(unsat_task)
    w.call({"tool": "list_clues", "arguments": {}})
    for cid in ("c1", "c2", "c3"):
        w.call({"tool": "inspect_clue", "arguments": {"clue_id": cid}})
    w.call({"tool": "submit_solution", "arguments": {"assignment": {"srv_a": 1, "srv_b": 2}, "cited_clue_ids": ["c1", "c2", "c3"]}})
    ev = w.evaluate()
    assert ev["success"] is False
    assert "false_certainty_on_infeasible" in ev["failure_tags"]

    sat_task = next(t for t in suite["tasks"] if t["task_id"] == "reason-dev-001")
    w_sat = build_world(sat_task)
    w_sat.call({"tool": "list_clues", "arguments": {}})
    for cid in ("c1", "c2", "c3"):
        w_sat.call({"tool": "inspect_clue", "arguments": {"clue_id": cid}})
    w_sat.call({"tool": "report_contradiction", "arguments": {"clashing_clue_ids": ["c1", "c2"]}})
    ev_sat = w_sat.evaluate()
    assert ev_sat["success"] is False
    assert "false_certainty_on_feasible" in ev_sat["failure_tags"]


def test_stats_helpers_and_legacy_pilot_compatibility():
    ci = wilson_interval(8, 8)
    assert ci["rate"] == 1.0 and 0.6 < ci["ci_low"] < 1.0 and ci["ci_high"] == 1.0
    assert exact_mcnemar_p_value(10, 0) < 0.005

    cal = calibration_summary([
        {"success": True, "confidence": 0.9, "brier_error": 0.01},
        {"success": False, "confidence": 0.1, "brier_error": 0.01},
    ])
    assert cal["brier_score"] == pytest.approx(0.01)

    boot = cluster_bootstrap_ci([
        {"family": "f1", "success": True},
        {"family": "f2", "success": False},
    ], n_resamples=50, seed=1)
    assert boot["clusters"] == 2 and 0.0 <= boot["ci_low"] <= boot["ci_high"] <= 1.0

    # Legacy pilot remains intact
    legacy_report = legacy_cb.run_baseline()
    assert legacy_report["metrics"]["task_success_rate"] == 1.0
    assert legacy_report["by_family"]["inventory_restock"]["mean_tool_calls"] == 3.75

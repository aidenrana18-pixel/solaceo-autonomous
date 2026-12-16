"""Focused runner and report assembly edge tests without model or network calls."""
from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any

import pytest

from solaceo_autonomous import general_benchmark as benchmark
from solaceo_autonomous.general_benchmark_agents import OptimalPolicyBaseline


class _BudgetedBaseline:
    agent_id = "test-budgeted-baseline"

    def __init__(self) -> None:
        self._baseline = OptimalPolicyBaseline()

    def act(self, observation: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        return self._baseline.act(observation, history)

    def budget_report(self) -> dict[str, Any]:
        return {"calls": 3, "input_tokens": 120, "output_tokens": 40}


def test_evaluate_agent_assembles_verified_development_report_and_usage() -> None:
    report = benchmark.evaluate_agent(
        benchmark.DEFAULT_DEV_SUITE,
        _BudgetedBaseline(),
        claim_level="infrastructure_baseline_only",
    )

    assert report["split"] == "development"
    assert report["suite_id"] == "solaceo-general-capability-dev"
    assert report["claim_level"] == "infrastructure_baseline_only"
    assert report["model_capability_evidence"] is False
    assert report["overall"]["n"] == 20
    assert len(report["episodes"]) == 20
    assert report["agent_usage"] == {"calls": 3, "input_tokens": 120, "output_tokens": 40}
    assert isinstance(report["duration_seconds"], float)
    assert report["duration_seconds"] >= 0


def test_validate_only_cli_writes_new_private_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    output_path = tmp_path / "registered.json"
    payload = {"status": "all_registered_suites_valid", "suites": [{"suite_id": "dev"}]}
    called: list[bool] = []
    monkeypatch.setattr(benchmark, "validate_all_registered", lambda: (called.append(True) or payload))

    code = benchmark.main(["--validate-only", "--out", str(output_path)])

    assert code == 0
    assert called == [True]
    assert json.loads(output_path.read_text(encoding="utf-8")) == payload
    assert stat.S_IMODE(output_path.stat().st_mode) & 0o077 == 0
    assert capsys.readouterr().out == ""


def test_baseline_cli_forwards_registered_development_split_flags_and_prints_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    captured: dict[str, Any] = {}
    payload = {"benchmark_version": "solaceo-general-capability-v2", "reports": {}}

    def fake_run(
        suite_path: Path,
        *,
        allow_validation: bool,
        evaluator_mode: bool,
    ) -> dict[str, Any]:
        captured.update(
            suite_path=suite_path,
            allow_validation=allow_validation,
            evaluator_mode=evaluator_mode,
        )
        return payload

    monkeypatch.setattr(benchmark, "run_baselines_and_compare", fake_run)

    code = benchmark.main([
        "--run-baselines", "--suite", str(benchmark.DEFAULT_DEV_SUITE),
        "--allow-validation", "--evaluator-mode",
    ])

    assert code == 0
    assert captured == {
        "suite_path": benchmark.DEFAULT_DEV_SUITE,
        "allow_validation": True,
        "evaluator_mode": True,
    }
    assert json.loads(capsys.readouterr().out) == payload


@pytest.mark.parametrize("path_kind", ["existing", "symlink"])
def test_cli_refuses_to_replace_existing_or_symlink_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    path_kind: str,
) -> None:
    output_path = tmp_path / "report.json"
    target = tmp_path / "target.json"
    if path_kind == "existing":
        output_path.write_text("preserve", encoding="utf-8")
    else:
        output_path.symlink_to(target)
    monkeypatch.setattr(benchmark, "validate_all_registered", lambda: {"status": "ok"})

    code = benchmark.main(["--validate-only", "--out", str(output_path)])

    assert code == 2
    assert "refusing to overwrite" in capsys.readouterr().err
    assert output_path.is_symlink() is (path_kind == "symlink")
    if path_kind == "existing":
        assert output_path.read_text(encoding="utf-8") == "preserve"
    else:
        assert not target.exists()


class _NamedAgent:
    def __init__(self, name: str, **_kwargs: Any) -> None:
        self.agent_id = name


def _fake_report(agent: _NamedAgent, split: str = "development") -> dict[str, Any]:
    return {
        "agent_id": agent.agent_id,
        "split": split,
        "episodes": [{"task_id": "dev-task-001", "success": True, "dimension": "reasoning"}],
    }


@pytest.mark.parametrize(
    ("evaluator_mode", "split", "no_distill", "should_distill"),
    [(False, "development", False, True), (True, "held_back", False, False),
     (False, "development", True, False)],
)
def test_specialist_ablation_distills_only_visible_development_memory_report(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    evaluator_mode: bool,
    split: str,
    no_distill: bool,
    should_distill: bool,
) -> None:
    from solaceo_autonomous import grounded_memory, specialist_team

    class RawAgent(_NamedAgent):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__("raw", **kwargs)

    class MemoryAgent(_NamedAgent):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__("memory", **kwargs)

    class SpecialistAgent(_NamedAgent):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__("specialist", **kwargs)

    class UnifiedAgent(_NamedAgent):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__("unified", **kwargs)

    monkeypatch.setattr(benchmark, "ClaudeBenchmarkAgent", RawAgent)
    monkeypatch.setattr(benchmark, "MemoryPlanClaudeAgent", MemoryAgent)
    monkeypatch.setattr(specialist_team, "SpecialistBenchmarkAgent", SpecialistAgent)
    monkeypatch.setattr(specialist_team, "UnifiedAdaptiveAgent", UnifiedAgent)
    captured: list[dict[str, Any]] = []

    def fake_evaluate(
        _suite_path: Path,
        agent: _NamedAgent,
        *,
        claim_level: str,
        allow_validation: bool,
        evaluator_mode: bool,
    ) -> dict[str, Any]:
        captured.append({
            "agent_id": agent.agent_id,
            "claim_level": claim_level,
            "allow_validation": allow_validation,
            "evaluator_mode": evaluator_mode,
        })
        return _fake_report(agent, split=split)

    monkeypatch.setattr(benchmark, "evaluate_agent", fake_evaluate)
    monkeypatch.setattr(
        benchmark, "paired_comparison",
        lambda candidate, baseline: {
            "candidate_agent_id": candidate["agent_id"],
            "baseline_agent_id": baseline["agent_id"],
        },
    )
    distill_calls: list[tuple[dict[str, Any], dict[str, Any]]] = []
    monkeypatch.setattr(
        grounded_memory,
        "distill_and_prune_skills",
        lambda candidate, *, baseline_report: distill_calls.append((candidate, baseline_report)),
    )
    args = ["--run-specialist-ablation"]
    if no_distill:
        args.append("--no-distill")
    if evaluator_mode:
        args.append("--evaluator-mode")

    code = benchmark.main(args)
    rendered = json.loads(capsys.readouterr().out)

    assert code == 0
    assert [row["agent_id"] for row in captured] == ["raw", "memory", "specialist", "unified"]
    assert all(row["claim_level"] == "model_agent_evaluation" for row in captured)
    assert all(row["evaluator_mode"] is evaluator_mode for row in captured)
    assert set(rendered["reports"]) == {
        "raw_claude_haiku", "memory_claude_haiku", "specialist_claude_haiku", "unified_claude_haiku",
    }
    assert len(distill_calls) == (1 if should_distill else 0)


def test_memory_ablation_cli_uses_mock_agents_and_builds_comparison(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    class RawAgent(_NamedAgent):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__("raw", **kwargs)

    class MemoryAgent(_NamedAgent):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__("memory", **kwargs)

    monkeypatch.setattr(benchmark, "ClaudeBenchmarkAgent", RawAgent)
    monkeypatch.setattr(benchmark, "MemoryPlanClaudeAgent", MemoryAgent)
    calls: list[str] = []
    monkeypatch.setattr(
        benchmark, "evaluate_agent",
        lambda _path, agent, **_kwargs: (calls.append(agent.agent_id) or _fake_report(agent)),
    )
    comparisons: list[tuple[str, str]] = []
    monkeypatch.setattr(
        benchmark, "paired_comparison",
        lambda candidate, baseline: (
            comparisons.append((candidate["agent_id"], baseline["agent_id"]))
            or {"net_delta": 0.25}
        ),
    )

    code = benchmark.main(["--run-memory-ablation", "--max-budget-usd", "0.1"])
    rendered = json.loads(capsys.readouterr().out)

    assert code == 0
    assert calls == ["raw", "memory"]
    assert comparisons == [("memory", "raw")]
    assert rendered["paired_comparisons"]["memory_vs_raw_claude"] == {"net_delta": 0.25}


def test_claude_cli_assembles_baseline_and_model_comparisons_without_provider_calls(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    class ClaudeAgent(_NamedAgent):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__("claude", **kwargs)

    baseline_bundle = {
        "benchmark_version": "solaceo-general-capability-v2",
        "reports": {
            "optimal_symbolic": {"agent_id": "optimal"},
            "single_step_ablation": {"agent_id": "ablation"},
            "seeded_random": {"agent_id": "random"},
        },
        "paired_comparisons": {"optimal_vs_single_step_ablation": {"net_delta": 0.5}},
    }
    monkeypatch.setattr(benchmark, "ClaudeBenchmarkAgent", ClaudeAgent)
    monkeypatch.setattr(benchmark, "run_baselines_and_compare", lambda *_args, **_kwargs: baseline_bundle)
    evaluated: list[dict[str, Any]] = []

    def fake_evaluate(
        _suite_path: Path,
        agent: _NamedAgent,
        *,
        claim_level: str,
        allow_validation: bool,
        evaluator_mode: bool,
    ) -> dict[str, Any]:
        evaluated.append({
            "agent_id": agent.agent_id,
            "claim_level": claim_level,
            "allow_validation": allow_validation,
            "evaluator_mode": evaluator_mode,
        })
        return _fake_report(agent)

    monkeypatch.setattr(benchmark, "evaluate_agent", fake_evaluate)
    comparisons: list[tuple[str, str]] = []
    monkeypatch.setattr(
        benchmark,
        "paired_comparison",
        lambda candidate, baseline: (
            comparisons.append((candidate["agent_id"], baseline["agent_id"]))
            or {"candidate_agent_id": candidate["agent_id"]}
        ),
    )

    code = benchmark.main(["--run-claude", "--suite", str(benchmark.DEFAULT_DEV_SUITE)])
    rendered = json.loads(capsys.readouterr().out)

    assert code == 0
    assert evaluated == [{
        "agent_id": "claude", "claim_level": "model_agent_evaluation",
        "allow_validation": False, "evaluator_mode": False,
    }]
    assert rendered["reports"]["optimal_symbolic"] == {"agent_id": "optimal"}
    assert rendered["reports"]["claude_haiku"]["agent_id"] == "claude"
    assert comparisons == [("claude", "ablation"), ("claude", "optimal")]
    assert set(rendered["paired_comparisons"]) == {
        "optimal_vs_single_step_ablation", "claude_vs_single_step_ablation", "claude_vs_optimal_symbolic",
    }


def test_report_cli_returns_two_and_reports_validation_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    def invalid_suite(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise benchmark.GeneralBenchmarkError("registered suite hash does not match")

    monkeypatch.setattr(benchmark, "run_baselines_and_compare", invalid_suite)

    code = benchmark.main(["--run-baselines", "--suite", str(benchmark.DEFAULT_DEV_SUITE)])

    assert code == 2
    assert "registered suite hash does not match" in capsys.readouterr().err

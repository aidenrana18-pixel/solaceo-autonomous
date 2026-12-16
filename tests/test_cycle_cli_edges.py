"""CLI routing tests for the governed cycle without executing operations."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from solaceo_autonomous import cycle


@pytest.mark.parametrize(
    ("planner_name", "operation", "expected_options"),
    [
        ("baseline", "baseline_majority_class_v1", {}),
        ("backstop11", "router_backstop_eval_v11", {}),
        ("backstop10", "router_backstop_eval_v10", {}),
        ("intent-logreg", "embedding_logreg_grouped_v1", {"group_field": "pair_id"}),
        ("backstop9", "router_backstop_eval_v9", {}),
        ("backstop8", "router_backstop_eval_v8", {}),
        ("backstop7", "router_backstop_eval_v7", {}),
        ("backstop6", "router_backstop_eval_v6", {}),
        ("backstop5", "router_backstop_eval_v5", {}),
        ("backstop4", "router_backstop_eval_v4", {}),
        ("backstop3", "router_backstop_eval_v3", {}),
        ("backstop2", "router_backstop_eval_v2", {}),
        ("backstop", "router_backstop_eval_v1", {}),
        ("router", "solaceo_router_eval_v1", {}),
        ("benchmark", "group_holdout_benchmark_v1", {"group_field": "pair_id"}),
        ("backstop11-distilled", "router_backstop_eval_v11", {"train_datasets": [cycle.DISTILLED_TRAIN_SET], "traffic_datasets": list(cycle.DISTILLED_TRAFFIC_SETS), "calibration_holdout": cycle.DISTILLED_CALIBRATION_HOLDOUT}),
        ("backstop11-distilled-all", "router_backstop_eval_v11", {"train_datasets": [cycle.DISTILLED_TRAIN_SET, "solaceo-distilled-gen-z"], "traffic_datasets": list(cycle.DISTILLED_TRAFFIC_SETS), "calibration_holdout": cycle.DISTILLED_CALIBRATION_HOLDOUT}),
        ("backstop11-budget", "router_backstop_eval_v11", {"train_datasets": [cycle.DISTILLED_TRAIN_SET], "traffic_datasets": list(cycle.DISTILLED_TRAFFIC_SETS), "calibration_holdout": cycle.DISTILLED_CALIBRATION_HOLDOUT, "judge_budget": cycle.CASCADE_JUDGE_BUDGET}),
        ("backstop11-background", "router_backstop_eval_v11", {"train_datasets": [cycle.DISTILLED_TRAIN_SET], "traffic_datasets": list(cycle.DISTILLED_TRAFFIC_SETS), "calibration_holdout": cycle.DISTILLED_CALIBRATION_HOLDOUT, "judge_budget": cycle.CASCADE_JUDGE_BUDGET, "judge_background": True}),
        ("reply-quality", "reply_quality_eval_v1", {}),
        ("empathy-tone", "empathy_tone_eval_v1", {}),
        ("memory", "memory_context_eval_v1", {}),
        ("personality", "personality_eval_v1", {}),
    ],
)
def test_cli_routes_approved_baseline_planners_without_running_operations(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    planner_name: str,
    operation: str,
    expected_options: dict[str, Any],
) -> None:
    constructed: list[dict[str, Any]] = []

    class FakeBaselinePlanner:
        def __init__(self, dataset_id: str, label_field: str = "strategy",
                     operation_name: str = "baseline_majority_class_v1", **options: Any) -> None:
            constructed.append({
                "dataset_id": dataset_id, "label_field": label_field,
                "operation": operation_name, "options": options,
            })

    monkeypatch.setattr(cycle, "BaselinePlanner", FakeBaselinePlanner)
    monkeypatch.setattr(cycle, "_load_policy", lambda: {"mode": "research_only"})
    monkeypatch.setattr(cycle, "distilled_train_sets", lambda: [
        cycle.DISTILLED_TRAIN_SET, "solaceo-distilled-gen-z",
    ])
    monkeypatch.setattr(cycle, "run_cycle", lambda planner, **kwargs: {
        "status": "completed", "planner": planner.__class__.__name__,
        "attestation": kwargs["operator_attests_development_only"],
    })

    code = cycle.main([
        "--planner", planner_name, "--dataset", "fixture-dataset", "--label-field", "intent",
        "--attest-development-only",
    ])

    assert code == 0
    assert constructed == [{
        "dataset_id": "fixture-dataset", "label_field": "intent",
        "operation": operation, "options": expected_options,
    }]
    rendered = json.loads(capsys.readouterr().out)
    assert rendered["status"] == "completed"
    assert rendered["attestation"] is True


@pytest.mark.parametrize("planner_name", ["gemini", "local"])
def test_cli_builds_model_planner_only_from_configured_provider(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    planner_name: str,
) -> None:
    providers: list[str] = []
    plans: list[dict[str, Any]] = []

    class FakeProvider:
        def __init__(self, provider_id: str) -> None:
            self.provider_id = provider_id

    class FakeGemini:
        @classmethod
        def from_project_config(cls) -> FakeProvider:
            providers.append("gemini")
            return FakeProvider("gemini-fixture")

    class FakeLocal:
        @classmethod
        def from_project_config(cls) -> FakeProvider:
            providers.append("local")
            return FakeProvider("local-fixture")

    class FakeModelPlanner:
        def __init__(self, provider, goal, policy, label_field, *, dataset_id=None) -> None:
            plans.append({
                "provider": provider.provider_id, "goal": goal, "policy": policy,
                "label_field": label_field, "dataset_id": dataset_id,
            })

    monkeypatch.setattr(cycle, "GeminiProposalProvider", FakeGemini)
    monkeypatch.setattr(cycle, "OllamaProposalProvider", FakeLocal)
    monkeypatch.setattr(cycle, "ModelPlanner", FakeModelPlanner)
    monkeypatch.setattr(cycle, "_load_policy", lambda: {"mode": "research_only"})
    monkeypatch.setattr(cycle, "run_cycle", lambda _planner, **_kwargs: {"status": "completed"})

    code = cycle.main([
        "--planner", planner_name, "--goal", "Measure the fixture with an approved synthetic experiment.",
        "--dataset", "fixture-dataset", "--label-field", "label",
    ])

    expected_provider = "gemini" if planner_name == "gemini" else "local"
    assert code == 0
    assert providers == [expected_provider]
    assert plans[0]["provider"] == f"{expected_provider}-fixture"
    assert plans[0]["dataset_id"] == "fixture-dataset"
    assert plans[0]["label_field"] == "label"
    assert json.loads(capsys.readouterr().out)["status"] == "completed"


@pytest.mark.parametrize("planner_name", ["gemini", "local"])
def test_model_planners_require_explicit_goal(planner_name: str) -> None:
    with pytest.raises(SystemExit) as error:
        cycle.main(["--planner", planner_name])
    assert error.value.code == 2


def test_baseline_and_ladder_cli_require_a_dataset() -> None:
    for planner_name in ("baseline", "ladder"):
        with pytest.raises(SystemExit) as error:
            cycle.main(["--planner", planner_name])
        assert error.value.code == 2


def test_distilled_train_sets_adds_registered_generated_data_once(tmp_path: Path) -> None:
    registry = tmp_path / "registry.jsonl"
    registry.write_text("\n".join([
        json.dumps({"event": "dataset_registered", "dataset_id": "solaceo-distilled-gen-20261216T010000"}),
        json.dumps({"event": "run_completed", "dataset_id": "solaceo-distilled-gen-ignored"}),
        json.dumps({"event": "dataset_registered", "dataset_id": "solaceo-distilled-gen-20261216T010000"}),
        json.dumps({"event": "dataset_registered", "dataset_id": "solaceo-distilled-gen-20261216T020000"}),
    ]) + "\n", encoding="utf-8")

    assert cycle.distilled_train_sets(registry) == [
        cycle.DISTILLED_TRAIN_SET,
        "solaceo-distilled-gen-20261216T010000",
        "solaceo-distilled-gen-20261216T020000",
    ]

"""Focused tests for the executive coordinator's safety and routing branches."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from solaceo_autonomous import agent_brain as brain


def _model(
    *,
    components: dict[str, Any] | None = None,
    passing_package: bool = False,
) -> dict[str, Any]:
    base = {
        "candidate_agent": True,
        "restricted_modal_runner": True,
        "owner_approval_package": True,
        "passing_package_currently_discoverable": passing_package,
        "passed_candidate_packages": [],
    }
    if components:
        base.update(components)
    return {
        "architecture": {"self_repair_components": base},
        "program_level_priority": {"goal": "Improve bounded research planning."},
    }


def test_pending_packages_skips_resolved_and_reports_missing_or_unverifiable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    approvals = tmp_path / "approvals"
    packages = tmp_path / "packages"
    approvals.mkdir()
    packages.mkdir()
    (approvals / "applied.json").write_text("{}", encoding="utf-8")
    (approvals / "rejected.rejected.json").write_text("{}", encoding="utf-8")
    for package_id in ("applied", "rejected", "unverifiable", "stale"):
        (packages / f"{package_id}.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(brain, "APPROVAL_DIR", approvals)
    monkeypatch.setattr(brain, "PACKAGE_DIR", packages)

    def validate(_root: Path, path: Path) -> dict[str, Any]:
        if path.stem == "unverifiable":
            raise ValueError("private validation detail")
        return {
            "applicable": path.stem != "stale",
            "patch_sha256": "a" * 64,
            "changed_paths": ["src/example.py"],
        }

    monkeypatch.setattr(brain.improvement_package, "validate_package", validate)
    model = _model(components={"passed_candidate_packages": [
        {"package_id": "applied"},
        {"package_id": "rejected"},
        {"package_id": "missing"},
        {"package_id": "unverifiable"},
        {"package_id": "stale"},
    ]})

    pending = brain._pending_packages(model)

    assert [item["package_id"] for item in pending] == ["missing", "unverifiable", "stale"]
    assert pending[0] == {
        "package_id": "missing", "applicable": False,
        "reason": "The recorded package file is missing or is a symlink.",
    }
    assert pending[1]["applicable"] is False
    assert "ValueError" in pending[1]["reason"]
    assert "private validation detail" not in pending[1]["reason"]
    assert pending[2]["applicable"] is False
    assert pending[2]["patch_sha256"] == "a" * 64


def test_pending_approval_details_includes_bounded_package_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    package_dir = tmp_path / "packages"
    package_dir.mkdir()
    (package_dir / "good.json").write_text(json.dumps({
        "summary": "A safe candidate",
        "rationale": "Measured improvement",
        "risks": ["May need rollback"],
        "rollback": "Restore the old file",
        "patch": "x" * 32_769,
        "created_utc": "2026-12-16T00:00:00Z",
        "validation": {
            "status": "passed", "runner": "isolated-modal",
            "checks": [{"name": "unit", "status": "passed"}, "malformed"],
        },
    }), encoding="utf-8")
    (package_dir / "bad.json").write_text("not-json", encoding="utf-8")
    monkeypatch.setattr(brain, "PACKAGE_DIR", package_dir)
    monkeypatch.setattr(brain, "build_self_model", lambda: _model())
    monkeypatch.setattr(brain, "_pending_packages", lambda _model: [
        {"package_id": "good", "applicable": True},
        {"package_id": "bad", "applicable": False},
        {"package_id": "missing", "applicable": False},
    ])

    details = brain.pending_approval_details()

    assert details[0]["summary"] == "A safe candidate"
    assert details[0]["validation_checks"] == [{"name": "unit", "status": "passed"}]
    assert details[0]["validation_runner"] == "isolated-modal"
    assert len(details[0]["patch"]) == 32_768
    assert details[0]["patch_truncated"] and not details[0]["applicable"]
    assert details[2]["changed_paths"] == []
    assert details[1]["applicable"] is False
    assert details[1]["summary"] == ""
    assert details[2]["applicable"] is False
    assert "summary" not in details[2]


@pytest.mark.parametrize(
    ("pending", "expected_status"),
    [
        ([{"package_id": "ready", "applicable": True}], "owner_review_required"),
        ([{"package_id": "stale", "applicable": False}], "owner_review_required_package_stale"),
        ([{"package_id": "ready", "applicable": True},
          {"package_id": "stale", "applicable": False}], "owner_review_required_package_stale"),
    ],
)
def test_build_decision_routes_pending_packages_to_owner_review(
    monkeypatch: pytest.MonkeyPatch,
    pending: list[dict[str, Any]],
    expected_status: str,
) -> None:
    monkeypatch.setattr(brain, "build_self_model", lambda: _model())
    monkeypatch.setattr(brain, "_pending_packages", lambda _model: pending)

    decision = brain.build_decision()

    assert decision["status"] == expected_status
    assert decision["action"] == "review_candidate_package"
    assert decision["packages"] == pending
    assert decision["goal"] is None


@pytest.mark.parametrize(
    "missing_component",
    ["candidate_agent", "restricted_modal_runner", "owner_approval_package"],
)
def test_build_decision_blocks_when_any_required_component_is_missing(
    monkeypatch: pytest.MonkeyPatch, missing_component: str,
) -> None:
    monkeypatch.setattr(brain, "build_self_model", lambda: _model(
        components={missing_component: False}
    ))
    monkeypatch.setattr(brain, "_pending_packages", lambda _model: [])

    decision = brain.build_decision()

    assert decision["status"] == "blocked_incomplete_system"
    assert decision["action"] == "complete_self_repair_foundation"
    assert decision["goal"] is None


def test_build_decision_uses_explicit_goal_without_benchmark_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(brain, "build_self_model", lambda: _model(passing_package=True))
    monkeypatch.setattr(brain, "_pending_packages", lambda _model: [])
    monkeypatch.setattr(brain, "_goal_from_benchmark_evidence", lambda: pytest.fail("must not select a report goal"))
    monkeypatch.setattr(brain, "_setting", lambda name, default="": "local")

    decision = brain.build_decision(goal="  Work on the supplied goal.  ")

    assert decision["status"] == "ready_to_work"
    assert decision["goal"] == "Work on the supplied goal."
    assert decision["reason"] == "Using explicitly supplied program-level goal."


@pytest.mark.parametrize(
    ("provider_setting", "api_key", "expected_backend"),
    [
        ("auto", "configured-key", "Claude API configured"),
        ("auto", "", "loopback Ollama; availability is checked when work is run"),
        ("claude", "", "Claude API configured"),
    ],
)
def test_build_decision_reports_configured_provider_without_exposing_credentials(
    monkeypatch: pytest.MonkeyPatch,
    provider_setting: str,
    api_key: str,
    expected_backend: str,
) -> None:
    monkeypatch.setattr(brain, "build_self_model", lambda: _model())
    monkeypatch.setattr(brain, "_pending_packages", lambda _model: [])
    monkeypatch.setattr(
        brain, "_setting",
        lambda name, default="": (
            provider_setting if name == "SOLACEO_LLM_PROVIDER"
            else api_key if name == "ANTHROPIC_API_KEY"
            else default
        ),
    )

    decision = brain.build_decision()

    assert decision["model_backend"] == expected_backend
    if api_key:
        assert api_key not in json.dumps(decision)


@pytest.mark.parametrize(
    ("passing_package", "expected_goal", "expected_reason"),
    [
        (False, "Improve bounded research planning.", "No currently discoverable passing package artifact"),
        (True, "Report-derived goal.", "Report-derived evidence."),
    ],
)
def test_build_decision_selects_self_model_or_verified_report_goal(
    monkeypatch: pytest.MonkeyPatch,
    passing_package: bool,
    expected_goal: str,
    expected_reason: str,
) -> None:
    monkeypatch.setattr(brain, "build_self_model", lambda: _model(passing_package=passing_package))
    monkeypatch.setattr(brain, "_pending_packages", lambda _model: [])
    monkeypatch.setattr(
        brain, "_goal_from_benchmark_evidence",
        lambda: ("Report-derived goal.", "Report-derived evidence."),
    )
    monkeypatch.setattr(brain, "_setting", lambda name, default="": "local")

    decision = brain.build_decision()

    assert decision["goal"] == expected_goal
    assert expected_reason in decision["reason"]


def test_build_decision_rejects_too_short_explicit_goal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(brain, "build_self_model", lambda: _model())
    monkeypatch.setattr(brain, "_pending_packages", lambda _model: [])

    with pytest.raises(ValueError, match="Goal must contain"):
        brain.build_decision(goal="short")


def test_execute_one_cycle_returns_local_model_unavailable_without_running_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class UnavailableProvider:
        @classmethod
        def from_project_config(cls) -> "UnavailableProvider":
            return cls()

        def health(self) -> dict[str, bool]:
            return {"model_available": False}

    monkeypatch.setattr(brain, "OllamaProposalProvider", UnavailableProvider)
    monkeypatch.setattr(brain, "prepare_validated_durable", lambda *args, **kwargs: pytest.fail("must not run"))
    decision = {
        "action": "prepare_and_validate_candidate", "status": "ready_to_work",
        "goal": "Improve bounded research planning.",
    }

    result = brain.execute_one_cycle(decision, provider_choice="local")

    assert result["status"] == "blocked_model_unavailable"
    assert result["reason"] == "The configured loopback Ollama model is not available."


def test_execute_one_cycle_records_success_as_an_episode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class AvailableProvider:
        @classmethod
        def from_project_config(cls) -> "AvailableProvider":
            return cls()

        def health(self) -> dict[str, bool]:
            return {"model_available": True}

    memories: list[dict[str, Any]] = []
    monkeypatch.setattr(brain, "OllamaProposalProvider", AvailableProvider)
    monkeypatch.setattr(brain, "prepare_validated_durable", lambda goal, **kwargs: {
        "status": "awaiting_owner_approval", "package_id": "pkg-001",
    })
    monkeypatch.setattr(brain.grounded_memory, "record_memory", lambda **kwargs: memories.append(kwargs))
    decision = {
        "action": "prepare_and_validate_candidate", "status": "ready_to_work",
        "goal": "Improve bounded research planning.",
    }

    result = brain.execute_one_cycle(decision, provider_choice="local")

    assert result["status"] == "awaiting_owner_approval"
    assert result["result"]["package_id"] == "pkg-001"
    assert memories[0]["kind"] == "episode"
    assert memories[0]["scope"] == "research_public"
    assert memories[0]["provenance"].startswith("runtime_state/tasks/brain-")


def test_execute_one_cycle_redacts_api_key_from_failure_and_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "test-anthropic-key-should-never-appear"

    class ClaudeProvider:
        @classmethod
        def from_project_config(cls) -> "ClaudeProvider":
            return cls()

        def budget_report(self) -> dict[str, Any]:
            return {"spent_usd": 0.0, "calls": 0}

    memories: list[dict[str, Any]] = []
    monkeypatch.setattr(brain, "ClaudeCodingProvider", ClaudeProvider)
    monkeypatch.setattr(brain, "_setting", lambda name, default="": secret if name == "ANTHROPIC_API_KEY" else default)
    def fail_candidate(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise ValueError(f"provider failed with {secret}")

    monkeypatch.setattr(brain, "prepare_validated_durable", fail_candidate)
    monkeypatch.setattr(brain.grounded_memory, "record_memory", lambda **kwargs: memories.append(kwargs))
    decision = {
        "action": "prepare_and_validate_candidate", "status": "ready_to_work",
        "goal": "Improve bounded research planning.",
    }

    result = brain.execute_one_cycle(decision, provider_choice="claude")

    assert result["status"] == "work_failed"
    assert "[redacted]" in result["reason"]
    assert secret not in result["reason"]
    assert result["claude_api_usage"] == {"spent_usd": 0.0, "calls": 0}
    assert memories[0]["kind"] == "failure"
    assert secret not in memories[0]["claim"]


def test_execute_one_cycle_leaves_non_work_decisions_unchanged() -> None:
    decision = {"action": "review_candidate_package", "status": "owner_review_required"}

    result = brain.execute_one_cycle(decision)

    assert result is decision


@pytest.mark.parametrize("output_kind", ["existing", "symlink"])
def test_main_refuses_existing_or_symlink_output_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    output_kind: str,
) -> None:
    output_path = tmp_path / "decision.json"
    target = tmp_path / "target.json"
    if output_kind == "existing":
        output_path.write_text("keep this", encoding="utf-8")
    else:
        output_path.symlink_to(target)
    monkeypatch.setattr(brain, "build_decision", lambda **kwargs: {
        "status": "ready_to_work", "action": "prepare_and_validate_candidate",
        "goal": "Improve bounded research planning.",
    })

    with pytest.raises(SystemExit) as err:
        brain.main(["--out", str(output_path)])

    assert err.value.code == 2
    assert output_path.is_symlink() is (output_kind == "symlink")
    if output_kind == "existing":
        assert output_path.read_text(encoding="utf-8") == "keep this"
    else:
        assert not target.exists()


def test_main_writes_new_decision_and_returns_success_for_approval_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    output_path = tmp_path / "brain-output" / "decision.json"
    decision = {
        "status": "ready_to_work", "action": "prepare_and_validate_candidate",
        "goal": "Improve bounded research planning.",
    }
    monkeypatch.setattr(brain, "build_decision", lambda **_kwargs: decision)
    monkeypatch.setattr(brain, "execute_one_cycle", lambda current, **_kwargs: {
        **current, "status": "awaiting_owner_approval", "durable_task_id": "task-fixture",
    })

    code = brain.main([
        "--goal", "Improve bounded research planning.", "--execute", "--provider", "claude",
        "--out", str(output_path),
    ])

    assert code == 0
    assert json.loads(output_path.read_text(encoding="utf-8"))["status"] == "awaiting_owner_approval"
    assert output_path.stat().st_mode & 0o077 == 0
    assert json.loads(capsys.readouterr().out)["durable_task_id"] == "task-fixture"

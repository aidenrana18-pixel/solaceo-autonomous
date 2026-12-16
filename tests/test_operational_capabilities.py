"""Focused tests for Solaceo Autonomous's operational self-description."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime as RealDateTime, timezone
from pathlib import Path

import pytest

from solaceo_autonomous import general_benchmark, research_history, self_model


def _write_scorecard(path: Path, categories: list[dict], *, max_age_days: int = 7) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({
            "updated_utc": "2026-12-16",
            "max_age_days": max_age_days,
            "categories": categories,
        }),
        encoding="utf-8",
    )


def _category(category_id: int, score: float, weight: float, measured_utc: str) -> dict:
    return {
        "id": category_id,
        "name": f"Category {category_id}",
        "score": score,
        "weight": weight,
        "measured_utc": measured_utc,
        "today": f"Evidence for category {category_id}",
        "sources": [f"docs/category-{category_id}.md"],
    }


def _configure_temp_repo(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    package_root = root / "src" / "solaceo_autonomous"
    sandbox_root = root / "src" / "solaceo_sandbox"
    docs_root = root / "docs"
    package_root.mkdir(parents=True)
    sandbox_root.mkdir(parents=True)
    docs_root.mkdir(parents=True)
    (package_root / "policy.json").write_text(
        json.dumps({
            "mode": "research",
            "policy_mutable_by_research_agent": False,
            "allowed_operations": ["evaluate"],
            "forbidden_operations": ["deploy"],
        }),
        encoding="utf-8",
    )
    (package_root / "registry.jsonl").write_text(
        '{"event":"dataset_registered","dataset_id":"solaceo-challenge-v1"}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(self_model, "REPO_ROOT", root)
    monkeypatch.setattr(self_model, "PACKAGE_ROOT", package_root)
    monkeypatch.setattr(
        self_model, "SOURCE_ROOTS", (package_root, sandbox_root)
    )
    monkeypatch.setattr(research_history, "verified_completed_runs", lambda: [])


def _valid_package(package_id: str, *, checks: list[dict] | None = None) -> dict:
    package = {
        "package_id": package_id,
        "status": "awaiting_owner_approval",
        "validation": {
            "status": "passed",
            "report_sha256": "a" * 64,
            "archive_sha256": "b" * 64,
            "checks": checks if checks is not None else [{"name": "pytest", "status": "passed"}],
        },
    }
    unsigned = dict(package)
    canonical = json.dumps(
        unsigned,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    package["package_sha256"] = hashlib.sha256(canonical).hexdigest()
    return package


def test_validated_candidate_packages_require_integrity_and_passed_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_root = tmp_path / "improvement_packages"
    package_root.mkdir()
    monkeypatch.setattr(self_model, "REPO_ROOT", tmp_path)

    good = _valid_package("improvement-good")
    (package_root / "improvement-good.json").write_text(json.dumps(good), encoding="utf-8")

    tampered = _valid_package("improvement-tampered")
    tampered["package_sha256"] = "0" * 64
    (package_root / "improvement-tampered.json").write_text(
        json.dumps(tampered), encoding="utf-8"
    )

    failed_check = _valid_package(
        "improvement-failed-check",
        checks=[{"name": "pytest", "status": "failed"}],
    )
    (package_root / "improvement-failed-check.json").write_text(
        json.dumps(failed_check), encoding="utf-8"
    )

    empty_checks = _valid_package("improvement-empty-checks", checks=[])
    (package_root / "improvement-empty-checks.json").write_text(
        json.dumps(empty_checks), encoding="utf-8"
    )
    (package_root / "improvement-malformed.json").write_text("{not json", encoding="utf-8")

    accepted = self_model._validated_candidate_packages()

    assert accepted == [{
        "package_id": "improvement-good",
        "report_sha256": "a" * 64,
        "archive_sha256": "b" * 64,
    }]


def test_knowledge_index_limits_itself_to_python_and_markdown_structure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_root = tmp_path / "src" / "solaceo_autonomous"
    sandbox_root = tmp_path / "src" / "solaceo_sandbox"
    docs_root = tmp_path / "docs"
    source_root.mkdir(parents=True)
    sandbox_root.mkdir(parents=True)
    docs_root.mkdir(parents=True)
    (source_root / "__init__.py").write_text("SHOULD_NOT_APPEAR = True\n", encoding="utf-8")
    (source_root / "model.py").write_text(
        "class EvidenceModel:\n    pass\n\ndef reason():\n    return True\n",
        encoding="utf-8",
    )
    (source_root / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    (sandbox_root / "tools.py").write_text("def run_tool():\n    return None\n", encoding="utf-8")
    (docs_root / "overview.md").write_text(
        "# Overview\n\n## Evidence\nBody text is not indexed.\n", encoding="utf-8"
    )
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=do-not-index\n", encoding="utf-8")
    (tmp_path / "datasets").mkdir()
    (tmp_path / "datasets" / "private.md").write_text("private payload", encoding="utf-8")
    monkeypatch.setattr(self_model, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(self_model, "SOURCE_ROOTS", (source_root, sandbox_root))

    index = self_model._build_knowledge_index()

    assert index["python_modules"]["src/solaceo_autonomous/model.py"]["top_level_symbols"] == [
        "EvidenceModel", "reason"
    ]
    assert index["python_modules"]["src/solaceo_autonomous/broken.py"]["index_status"] == "parse_error"
    assert "src/solaceo_sandbox/tools.py" in index["python_modules"]
    assert "src/solaceo_autonomous/__init__.py" not in index["python_modules"]
    assert index["documentation"]["docs/overview.md"]["headings"] == ["Overview", "Evidence"]
    indexed_paths = set(index["python_modules"]) | set(index["documentation"])
    assert not any(".env" in path or "datasets/" in path for path in indexed_paths)
    assert index["python_module_count"] == 3
    assert index["documentation_count"] == 1


def test_build_self_model_uses_manifest_count_and_prefers_fresh_equal_gap_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_temp_repo(monkeypatch, tmp_path)
    monkeypatch.setattr(
        general_benchmark,
        "load_manifest",
        lambda: {"suites": [{"suite_id": "suite-a"}, {"suite_id": "suite-b"}, {"suite_id": "suite-c"}]},
    )
    scorecard_path = tmp_path / "scorecard.json"
    _write_scorecard(scorecard_path, [
        _category(1, score=5.0, weight=0.2, measured_utc="2026-12-15"),
        _category(2, score=5.0, weight=0.2, measured_utc="2026-11-01"),
        # The largest gap belongs to a non-actionable downstream review track.
        _category(4, score=0.0, weight=1.0, measured_utc="2026-12-16"),
    ])

    report = self_model.build_self_model(scorecard_path, today=date(2026, 12, 16))

    assert report["current_state"]["registered_benchmark_suite_count"] == 3
    assert report["architecture"]["project_inventory"]["registered_benchmark_suite_count"] == 3
    assert report["generated_utc_date"] == "2026-12-16"
    assert report["next_research_priority"]["track"] == "safety_recall"
    assert report["next_research_priority"]["evidence_fresh"] is True
    assert [item["evidence_fresh"] for item in report["evidence"]["categories"]] == [
        True, False, True
    ]
    assert report["current_state"]["registered_dataset_ids"] == ["solaceo-challenge-v1"]


def test_build_self_model_uses_utc_clock_and_rejects_future_scorecard_dates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_temp_repo(monkeypatch, tmp_path)
    monkeypatch.setattr(general_benchmark, "load_manifest", lambda: {"suites": []})
    scorecard_path = tmp_path / "scorecard.json"
    _write_scorecard(scorecard_path, [
        _category(1, score=5.0, weight=1.0, measured_utc="2026-12-16"),
    ])
    seen: dict[str, object] = {}

    class FrozenDateTime:
        @staticmethod
        def now(tz: object) -> RealDateTime:
            seen["timezone"] = tz
            return RealDateTime(2026, 12, 16, 0, 30, tzinfo=timezone.utc)

    monkeypatch.setattr(self_model, "datetime", FrozenDateTime)
    report = self_model.build_self_model(scorecard_path)

    assert seen["timezone"] is timezone.utc
    assert report["generated_utc_date"] == "2026-12-16"
    assert report["evidence"]["categories"][0]["measurement_not_in_future"] is True

    future_scorecard = tmp_path / "future-scorecard.json"
    _write_scorecard(future_scorecard, [
        _category(1, score=5.0, weight=1.0, measured_utc="2026-12-17"),
    ])
    with pytest.raises(ValueError, match="in the future"):
        self_model.build_self_model(future_scorecard, today=date(2026, 12, 16))


def test_build_self_model_reports_unknown_manifest_count_when_manifest_is_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_temp_repo(monkeypatch, tmp_path)
    monkeypatch.setattr(
        general_benchmark,
        "load_manifest",
        lambda: {"suites": [{"suite_id": "duplicate"}, {"suite_id": "duplicate"}]},
    )
    scorecard_path = tmp_path / "scorecard.json"
    _write_scorecard(scorecard_path, [
        _category(1, score=5.0, weight=1.0, measured_utc="2026-12-16"),
    ])

    report = self_model.build_self_model(scorecard_path, today=date(2026, 12, 16))

    assert report["current_state"]["registered_benchmark_suite_count"] is None
    assert report["architecture"]["project_inventory"]["registered_benchmark_suite_count"] is None


def test_planner_context_exposes_counts_without_raw_inventory_ids() -> None:
    report = {
        "identity": {"name": "Solaceo Autonomous"},
        "architecture": {
            "project_inventory": {
                "python_module_count": 12,
                "documentation_count": 7,
                "registered_dataset_ids": ["dev-a", "dev-b"],
                "registered_benchmark_suite_count": 3,
            },
            "self_repair_components": {"passing_package_currently_discoverable": False},
        },
        "general_agent_capabilities": [{"capability": "Reasoning", "status": "partial"}],
        "program_level_priority": {"goal": "Improve evidence"},
        "next_research_priority": {"track": "safety_recall"},
        "limitations": ["Synthetic evidence is limited."],
    }

    context = self_model.planner_context(report)

    assert context["architecture"]["project_inventory"] == {
        "python_module_count": 12,
        "documentation_count": 7,
        "registered_dataset_count": 2,
        "registered_benchmark_suite_count": 3,
    }
    assert context["instruction"].startswith("This context describes the system")
    assert report["architecture"]["project_inventory"]["registered_dataset_ids"] == ["dev-a", "dev-b"]

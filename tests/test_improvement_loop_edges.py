"""improvement_loop guards: evaluation-suite paths, research stage errors, patch extraction, skill review."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from solaceo_autonomous import grounded_memory, improvement_loop as il


@pytest.mark.parametrize("suite", [
    "", " benchmarks/general_capability/x.json", "benchmarks\\general_capability\\x.json",
    "/benchmarks/general_capability/x.json", "benchmarks/other/x.json", "benchmarks/general_capability/x.txt",
    "benchmarks/general_capability/../x.json", "benchmarks/general_capability/general_suite_held_back_v1.json",
    "benchmarks/general_capability/general_suite_val_validation.json",
])
def test_eval_suite_paths_are_dev_only(suite: str) -> None:
    with pytest.raises(ValueError):
        il._validate_eval_suite(suite)


def test_default_and_accepted_suites() -> None:
    assert il._validate_eval_suite(None) == il.DEV_EVAL_SUITE
    assert il._validate_eval_suite("benchmarks/general_capability/general_suite_hard_dev_v1.json")


def test_research_stage_survives_memory_errors(monkeypatch) -> None:
    def boom(*a, **k):
        raise ValueError("unreadable")
    monkeypatch.setattr(grounded_memory, "retrieve_memories", boom)
    assert il._research_stage("goal") == {"memory_ids": [], "skill_topics": [], "count": 0, "warning": "ValueError"}
    monkeypatch.setattr(grounded_memory, "retrieve_memories", lambda *a, **k: {"entries": [{"memory_id": "m1"}, "x"]})
    monkeypatch.setattr(grounded_memory, "retrieve_skills", lambda *a, **k: [])
    assert il._research_stage("goal") == {"memory_ids": ["m1"], "skill_topics": [], "count": 1}


def test_patch_extraction(tmp_path: Path) -> None:
    assert il._extract_patch_from_package(None) is None
    assert il._extract_patch_from_package({"patch": "diff"}) == "diff"
    saved = tmp_path / "pkg.json"
    saved.write_text(json.dumps({"patch": "from file"}))
    assert il._extract_patch_from_package({"package_path": str(saved)}) == "from file"
    saved.write_text("{bad")
    assert il._extract_patch_from_package({"package_path": str(saved)}) is None
    assert il._extract_patch_from_package({"package_path": str(tmp_path / "none.json")}) is None


def test_dev_evaluation_skips_or_fails_safely(tmp_path: Path) -> None:
    assert il._evaluate_candidate_dev(None)["reason"] == "no_staged_package"
    result = il._evaluate_candidate_dev({"patch": "diff"}, root=tmp_path)
    assert result["status"] == "failed" and result["ok"] is False


def test_skill_review_skips_unusable_result_files(tmp_path: Path) -> None:
    assert il._read_only_skill_review(tmp_path / "none")["decision"] == "skipped"
    (tmp_path / "bad.json").write_text("{bad")
    (tmp_path / "list.json").write_text("[1]")
    (tmp_path / "suite_held_back.json").write_text("{}")
    (tmp_path / "unsigned.json").write_text(json.dumps({"reports": {"a": {"x": 1}, "b": "y"}}))
    assert il._read_only_skill_review(tmp_path)["decision"] == "skipped"

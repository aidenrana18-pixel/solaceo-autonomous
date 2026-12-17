"""self_model: scorecard guard, unparseable sources, package summaries, and the CLI."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from solaceo_autonomous import self_model as sm


def test_scorecard_needs_categories(tmp_path: Path) -> None:
    card = tmp_path / "card.json"
    card.write_text(json.dumps({"categories": []}))
    with pytest.raises(ValueError, match="at least one category"):
        sm._load_scorecard(card)


def test_index_marks_unparseable_modules(tmp_path: Path, monkeypatch) -> None:
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    (src / "ok.py").write_text("def f():\n    pass\n")
    (src / "broken.py").write_text("def (:\n")
    (src / "__init__.py").write_text("")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "A.md").write_text("# Title\ntext\n## Part\n")
    monkeypatch.setattr(sm, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(sm, "SOURCE_ROOTS", (src, tmp_path / "missing"))
    index = sm._build_knowledge_index()
    assert index["python_modules"]["src/pkg/broken.py"]["index_status"] == "parse_error"
    assert index["python_modules"]["src/pkg/ok.py"]["top_level_symbols"] == ["f"]
    assert index["documentation"]["docs/A.md"]["headings"] == ["Title", "Part"]


def _package(**over):
    package = {"package_id": "improvement-1", "status": "awaiting_owner_approval",
               "validation": {"status": "passed", "report_sha256": "a" * 64, "archive_sha256": "b" * 64,
                              "checks": [{"status": "passed"}]}}
    package.update(over)
    unsigned = json.dumps(package, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    package["package_sha256"] = hashlib.sha256(unsigned).hexdigest()
    return package


def test_only_intact_passed_packages_are_summarised(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(sm, "REPO_ROOT", tmp_path)
    assert sm._validated_candidate_packages() == []
    root = tmp_path / "improvement_packages"
    root.mkdir()
    good = _package()
    variants = {
        "good": good,
        "pending": _package(status="applied"),
        "short_digest": _package(validation={**good["validation"], "report_sha256": "a"}),
        "failed_check": _package(validation={**good["validation"], "checks": [{"status": "failed"}]}),
        "tampered": {**good, "package_id": "improvement-x"},
    }
    for name, body in variants.items():
        (root / f"improvement-{name}.json").write_text(json.dumps(body))
    (root / "improvement-broken.json").write_text("{")
    assert sm._validated_candidate_packages() == [
        {"package_id": "improvement-1", "report_sha256": "a" * 64, "archive_sha256": "b" * 64}]


def test_cli_goal_only_and_out(tmp_path: Path, capsys, monkeypatch) -> None:
    from solaceo_autonomous import research_history

    # Exercise the CLI independently of private or omitted archived datasets.
    monkeypatch.setattr(research_history, "verified_completed_runs", lambda: [])
    assert sm.main(["--goal-only"]) == 0
    assert capsys.readouterr().out.strip()
    out = tmp_path / "x" / "model.json"
    assert sm.main(["--out", str(out)]) == 0
    assert json.loads(out.read_text())["identity"]

"""grounded_memory only records a package outcome it can verify (validation stubbed, files real)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from solaceo_autonomous import grounded_memory as gm
from solaceo_autonomous import improvement_package

PKG_ID = "improvement-20261217-abc"
PKG = {"package_id": PKG_ID, "package_sha256": "a" * 64, "patch_sha256": "b" * 64, "summary": "Fix typo routing.",
       "base_commit": "c" * 40, "source_snapshot_sha256": "d" * 64, "candidate_archive_sha256": "e" * 64,
       "base_file_hashes": {"src/x.py": "f" * 64}, "changed_paths": ["src/x.py"]}
VALID = {"valid": True, "package_id": PKG_ID, "package_sha256": "a" * 64, "patch_sha256": "b" * 64,
         "status": "awaiting_owner_approval", "validation_status": "passed", "applicable": True}
APPROVAL = {"schema_version": "solaceo-improvement-approval-v1", "approval_method": "explicit_cli_patch_sha256",
            "package_id": PKG_ID, "package_sha256": "a" * 64, "patch_sha256": "b" * 64, "approved_digest": "b" * 64,
            "apply_status": "approved_and_applied", "base_commit": "c" * 40, "source_snapshot_sha256": "d" * 64,
            "candidate_archive_sha256": "e" * 64, "base_file_hashes": {"src/x.py": "f" * 64},
            "changed_paths": ["src/x.py"], "committed": False, "pushed": False, "deployed": False,
            "approved_at_utc": "2026-12-17T00:00:00Z"}


@pytest.fixture
def repo(tmp_path: Path, monkeypatch):
    state = {"validation": dict(VALID)}
    monkeypatch.setattr(improvement_package, "validate_package", lambda root, path: state["validation"])
    (tmp_path / "improvement_packages").mkdir()
    (tmp_path / "improvement_packages" / f"{PKG_ID}.json").write_text(json.dumps(PKG))
    approvals = tmp_path / ".solaceo-approvals"
    approvals.mkdir(mode=0o700)
    state["root"], state["approvals"] = tmp_path, approvals
    state["pkg"] = tmp_path / "improvement_packages" / f"{PKG_ID}.json"
    return state


def _record(repo):
    return gm._verified_package_memory_record(repo["root"], repo["pkg"], repo["approvals"])


def _approve(repo, body, mode=0o600):
    path = repo["approvals"] / f"{PKG_ID}.json"
    path.write_text(json.dumps(body) if not isinstance(body, str) else body)
    os.chmod(path, mode)


def test_awaiting_then_applied(repo) -> None:
    assert _record(repo)[1] == "awaiting_approval"
    _approve(repo, APPROVAL)
    assert _record(repo)[1] == "applied"


@pytest.mark.parametrize("change", [
    {"valid": False}, {"package_id": "other"}, {"status": "applied"}, {"validation_status": "failed"},
    {"package_sha256": "nothex"},
])
def test_validation_mismatches_record_nothing(repo, change) -> None:
    repo["validation"] = {**VALID, **change}
    assert _record(repo) is None


def test_not_applicable_without_approval_records_nothing(repo) -> None:
    repo["validation"] = {**VALID, "applicable": False}
    assert _record(repo) is None


@pytest.mark.parametrize("body, mode", [
    ({**APPROVAL, "pushed": True}, 0o600), ({**APPROVAL, "approved_digest": "0" * 64}, 0o600),
    ({**APPROVAL, "approved_at_utc": "2026-12-17T00:00:00"}, 0o600), ({**APPROVAL, "approved_at_utc": 5}, 0o600),
    ({**APPROVAL, "approved_at_utc": "yesterday"}, 0o600), ("{bad", 0o600), ([1], 0o600), (APPROVAL, 0o644),
])
def test_unverifiable_approvals_record_nothing(repo, body, mode) -> None:
    _approve(repo, body, mode)
    assert _record(repo) is None


def test_rejection_marker_and_open_approvals_dir(repo) -> None:
    (repo["approvals"] / f"{PKG_ID}.rejected.json").write_text("{}")
    assert _record(repo) is None
    (repo["approvals"] / f"{PKG_ID}.rejected.json").unlink()
    os.chmod(repo["approvals"], 0o755)
    assert _record(repo) is None


def test_symlinked_or_unreadable_package_records_nothing(repo, tmp_path: Path) -> None:
    link = tmp_path / "improvement_packages" / "improvement-link.json"
    link.symlink_to(repo["pkg"])
    assert gm._verified_package_memory_record(repo["root"], link, repo["approvals"]) is None
    repo["pkg"].write_text("{bad")
    assert _record(repo) is None


def test_sync_records_each_verified_package_once(repo) -> None:
    memory = repo["root"] / "memory.jsonl"
    first = gm.sync_repository_memory(repo_root=repo["root"], memory_path=memory)
    again = gm.sync_repository_memory(repo_root=repo["root"], memory_path=memory)
    assert first["newly_recorded"] >= 1 and again["newly_recorded"] == 0
    claims = [e["claim"] for e in gm._load_entries(memory)]
    assert any("awaiting_approval" in c for c in claims)

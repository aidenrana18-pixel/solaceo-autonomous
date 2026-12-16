"""Approval decisions remain terminal and textual diff fixtures remain reviewable."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from solaceo_autonomous import improvement_package as ip
from test_package_gate_contract import _create, _git, _metadata, _repo, _validation


def test_binary_metadata_literals_in_text_hunks_are_reviewable(tmp_path: Path) -> None:
    root, target = _repo(tmp_path)
    original = 'GIT binary patch\nBinary files a/example and b/example differ\n'
    target.write_text(original, encoding="utf-8")
    _git(root, "commit", "-am", "text marker fixture")
    target.write_text('GIT binary patch\nGIT binary patch\n("Binary files ", "error")\n', encoding="utf-8")
    patch = _git(root, "diff", "--", target.relative_to(root).as_posix())
    target.write_text(original, encoding="utf-8")
    created = ip.create_package(root, patch, _metadata(), _validation(root))
    assert ip.validate_package(root, Path(created["package_path"]))["applicable"]
    assert target.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("marker", [
    "GIT binary patch\nliteral 1\n",
    "Binary files a/src/example.py and b/src/example.py differ\n",
    "+literal NUL: \x00\n",
])
def test_actual_binary_markers_and_nuls_still_blocked(tmp_path: Path, marker: str) -> None:
    with pytest.raises(ip.ImprovementPackageError, match="Binary or NUL"):
        ip._patch_paths(tmp_path, "diff --git a/src/example.py b/src/example.py\n" + marker)


@pytest.mark.parametrize("marker_kind", ["rejected", "dangling", "symlink", "directory"])
def test_rejection_prevents_cli_application_even_with_matching_digest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], marker_kind: str,
) -> None:
    root, target = _repo(tmp_path)
    path, package = _create(root, target)
    assert ip.validate_package(root, path)["applicable"]
    approvals = root / ip.APPROVAL_DIR_NAME
    approvals.mkdir(mode=0o700)
    marker = approvals / f"{package['package_id']}.rejected.json"
    if marker_kind == "rejected":
        marker.write_text(json.dumps({"status": "rejected_by_owner"}), encoding="utf-8")
    elif marker_kind == "directory":
        marker.mkdir()
    else:
        marker.symlink_to(target if marker_kind == "symlink" else tmp_path / "missing")

    assert ip.main(["validate", str(path), "--repo", str(root)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["valid"] and result["patch_check_passed"]
    assert not result["applicable"] and not result["approval_ready"]
    assert "rejection record" in result["approval_blocker"]
    assert ip.main(["apply", str(path), "--repo", str(root),
                    "--approve-sha256", str(package["patch_sha256"])]) == 2
    assert "rejection record" in json.loads(capsys.readouterr().err)["reason"]
    assert target.read_text(encoding="utf-8") == "VALUE = 1\n"
    assert list(approvals.iterdir()) == [marker]


def test_rejection_during_audit_staging_cancels_application(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, target = _repo(tmp_path)
    path, package = _create(root, target)
    approvals = root / ip.APPROVAL_DIR_NAME
    marker = approvals / f"{package['package_id']}.rejected.json"
    original_fsync = ip.os.fsync

    def reject_after_sync(fd: int) -> None:
        original_fsync(fd)
        marker.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(ip.os, "fsync", reject_after_sync)
    with pytest.raises(ip.ImprovementPackageError, match="rejection record"):
        ip.apply_package(root, path, str(package["patch_sha256"]))
    assert target.read_text(encoding="utf-8") == "VALUE = 1\n"
    assert list(approvals.iterdir()) == [marker]

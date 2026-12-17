"""Every refusal in the artifact bundle contract, one change at a time."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from solaceo_autonomous import artifact_staging_contract as asc

EXPECT = {"expected_run_id": "run-001", "expected_operation_id": "op-001", "expected_dataset_id": "set-001",
          "expected_dataset_sha256": "a" * 64}


def _bundle(root: Path, **over) -> Path:
    root.mkdir(exist_ok=True)
    (root / "result.json").write_text("{}")
    manifest = {"contract_version": "solaceo-artifact-bundle-v1", "run_id": "run-001", "operation_id": "op-001",
                "dataset_id": "set-001", "dataset_sha256": "a" * 64, "evidence_class": "synthetic_development",
                "files": [{"path": "result.json", "size_bytes": 2, "sha256": hashlib.sha256(b"{}").hexdigest()}]}
    for key, value in over.items():
        if key.startswith("file_"):
            manifest["files"][0][key[5:]] = value
        else:
            manifest[key] = value
    (root / "manifest.json").write_text(json.dumps(manifest))
    return root


def test_valid_bundle(tmp_path: Path) -> None:
    assert asc.validate_bundle(_bundle(tmp_path / "b"), **EXPECT)["files_verified"] == 1


@pytest.mark.parametrize("over", [
    {"extra": 1}, {"contract_version": "v0"}, {"run_id": "other"}, {"evidence_class": "validation"},
    {"files": []}, {"files": ["x"]}, {"file_path": "manifest.json"}, {"file_size_bytes": True},
    {"file_sha256": "zz"}, {"file_size_bytes": 3}, {"file_sha256": "0" * 64}, {"file_path": "../x"},
    {"file_path": "a\\b"}, {"file_path": "missing.json"},
])
def test_refusals(tmp_path: Path, over) -> None:
    with pytest.raises(asc.ArtifactContractError):
        asc.validate_bundle(_bundle(tmp_path / "b", **over), **EXPECT)


def test_ids_must_be_well_formed_even_when_expected(tmp_path: Path) -> None:
    bad = dict(EXPECT, expected_run_id="bad id!")
    with pytest.raises(asc.ArtifactContractError, match="invalid run_id"):
        asc.validate_bundle(_bundle(tmp_path / "b", run_id="bad id!"), **bad)
    bad = dict(EXPECT, expected_dataset_sha256="xyz")
    with pytest.raises(asc.ArtifactContractError, match="SHA-256"):
        asc.validate_bundle(_bundle(tmp_path / "c", dataset_sha256="xyz"), **bad)


def test_root_manifest_and_symlink_guards(tmp_path: Path, monkeypatch) -> None:
    with pytest.raises(asc.ArtifactContractError, match="real directory"):
        asc.validate_bundle(tmp_path / "none", **EXPECT)
    root = _bundle(tmp_path / "b")
    (root / "manifest.json").write_text("{bad")
    with pytest.raises(asc.ArtifactContractError, match="UTF-8 JSON"):
        asc.validate_bundle(root, **EXPECT)
    monkeypatch.setattr(asc, "MAX_MANIFEST_BYTES", 2)
    with pytest.raises(asc.ArtifactContractError, match="64 KiB"):
        asc.validate_bundle(root, **EXPECT)
    monkeypatch.undo()
    root = _bundle(tmp_path / "c")
    (root / "link.json").symlink_to(root / "result.json")
    with pytest.raises(asc.ArtifactContractError, match="symlinks"):
        asc._regular_file_no_symlink(root, "link.json")
    monkeypatch.setattr(asc, "MAX_TOTAL_BYTES", 1)
    with pytest.raises(asc.ArtifactContractError, match="total artifact limit"):
        asc.validate_bundle(root, **EXPECT)

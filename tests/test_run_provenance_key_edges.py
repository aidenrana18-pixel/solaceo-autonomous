"""Provenance key file safety checks, on throwaway temp keys only (never the real key)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from solaceo_autonomous import run_provenance as rp


def test_canonical_bytes_needs_an_object() -> None:
    with pytest.raises(rp.ProvenanceError, match="JSON object"):
        rp._canonical_bytes([1])


def test_key_file_safety(tmp_path: Path) -> None:
    missing = tmp_path / "missing.key"
    assert rp._read_existing_key(missing, missing_ok=True) is None
    with pytest.raises(rp.ProvenanceError, match="missing"):
        rp._read_existing_key(missing, missing_ok=False)
    folder = tmp_path / "folder.key"
    folder.mkdir()
    # Fails closed, but as a raw OSError rather than ProvenanceError (reported; not changed here
    # because provenance is a governance control).
    with pytest.raises(OSError):
        rp._read_existing_key(folder, missing_ok=False)
    loose = tmp_path / "loose.key"
    loose.write_bytes(b"k" * 32)
    os.chmod(loose, 0o644)
    with pytest.raises(rp.ProvenanceError, match="permissions"):
        rp._read_existing_key(loose, missing_ok=False)
    empty = tmp_path / "empty.key"
    empty.write_bytes(b"")
    os.chmod(empty, 0o600)
    with pytest.raises(rp.ProvenanceError, match="invalid signing material"):
        rp._read_existing_key(empty, missing_ok=False)
    link = tmp_path / "link.key"
    link.symlink_to(loose)
    with pytest.raises(rp.ProvenanceError, match="symlink"):
        rp._read_existing_key(link, missing_ok=False)
    not_dir = tmp_path / "file"
    not_dir.write_text("x")
    with pytest.raises(rp.ProvenanceError, match="parent must be a directory"):
        rp._check_path_safety(not_dir / "child.key")


@pytest.mark.parametrize("envelope", [
    "x", {"algorithm": "x"}, {"algorithm": "none", "key_id": "k", "sig": "s"},
])
def test_malformed_signatures_are_invalid(envelope) -> None:
    assert rp.verify_payload({"a": 1, rp.SIGNATURE_FIELD: envelope}) == "invalid"
    assert rp.verify_payload([1]) == "invalid"
    assert rp.verify_payload({"a": 1}) == "unsigned_legacy"

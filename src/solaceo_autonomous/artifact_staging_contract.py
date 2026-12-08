"""Fail-closed validator for worker-produced artifact bundles.

This module only inspects bytes and hashes. It never imports, deserializes,
executes, publishes, or promotes worker artifacts.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any

MAX_FILES = 100
MAX_MANIFEST_BYTES = 65_536
MAX_TOTAL_BYTES = 100 * 1024 * 1024
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$")
REQUIRED = {"contract_version", "run_id", "operation_id", "dataset_id", "dataset_sha256", "evidence_class", "files"}


class ArtifactContractError(ValueError):
    pass


def _regular_file_no_symlink(root: Path, relative: str) -> Path:
    rel = PurePosixPath(relative)
    if rel.is_absolute() or not rel.parts or any(part in ("", ".", "..") for part in rel.parts):
        raise ArtifactContractError("artifact path must be a normalized relative path")
    if "\\" in relative or "\x00" in relative:
        raise ArtifactContractError("artifact path contains a forbidden character")
    current = root
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise ArtifactContractError("symlinks are forbidden in artifact bundles")
    try:
        resolved_root = root.resolve(strict=True)
        resolved = current.resolve(strict=True)
    except OSError as exc:
        raise ArtifactContractError("artifact file is missing or inaccessible") from exc
    if resolved_root not in resolved.parents or not resolved.is_file():
        raise ArtifactContractError("artifact must be a regular file beneath the bundle root")
    return resolved


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_bundle(bundle_dir: str | Path, *, expected_run_id: str, expected_operation_id: str,
                     expected_dataset_id: str, expected_dataset_sha256: str) -> dict[str, Any]:
    """Validate an incoming bundle against host-known provenance; do not publish it."""
    root_arg = Path(bundle_dir)
    if root_arg.is_symlink() or not root_arg.is_dir():
        raise ArtifactContractError("bundle root must be a real directory, not a symlink")
    root = root_arg.resolve(strict=True)
    manifest_path = _regular_file_no_symlink(root, "manifest.json")
    if manifest_path.stat().st_size > MAX_MANIFEST_BYTES:
        raise ArtifactContractError("bundle manifest exceeds 64 KiB")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ArtifactContractError("bundle manifest is not valid UTF-8 JSON") from exc
    if not isinstance(manifest, dict) or set(manifest) != REQUIRED:
        raise ArtifactContractError("bundle manifest fields do not match contract v1")
    if manifest["contract_version"] != "solaceo-artifact-bundle-v1":
        raise ArtifactContractError("unsupported artifact bundle contract")
    for field, expected in (("run_id", expected_run_id), ("operation_id", expected_operation_id),
                            ("dataset_id", expected_dataset_id), ("dataset_sha256", expected_dataset_sha256)):
        if manifest[field] != expected:
            raise ArtifactContractError(f"bundle {field} does not match host-expected provenance")
    for field in ("run_id", "operation_id", "dataset_id"):
        if not isinstance(manifest[field], str) or not ID_RE.fullmatch(manifest[field]):
            raise ArtifactContractError(f"invalid {field}")
    if not isinstance(manifest["dataset_sha256"], str) or not SHA256_RE.fullmatch(manifest["dataset_sha256"]):
        raise ArtifactContractError("invalid dataset SHA-256")
    if manifest["evidence_class"] != "synthetic_development":
        raise ArtifactContractError("only synthetic-development artifact bundles are accepted")
    entries = manifest["files"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_FILES:
        raise ArtifactContractError("bundle must contain between 1 and 100 declared files")
    seen: set[str] = set()
    total = 0
    verified = []
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"path", "size_bytes", "sha256"}:
            raise ArtifactContractError("each file entry must contain path, size_bytes and sha256 only")
        rel = entry["path"]
        if not isinstance(rel, str) or rel in seen or rel == "manifest.json":
            raise ArtifactContractError("duplicate, invalid or reserved artifact path")
        seen.add(rel)
        if not isinstance(entry["size_bytes"], int) or isinstance(entry["size_bytes"], bool) or entry["size_bytes"] < 0:
            raise ArtifactContractError("invalid artifact size")
        if not isinstance(entry["sha256"], str) or not SHA256_RE.fullmatch(entry["sha256"]):
            raise ArtifactContractError("invalid artifact digest")
        path = _regular_file_no_symlink(root, rel)
        size = path.stat().st_size
        if size != entry["size_bytes"]:
            raise ArtifactContractError(f"artifact size mismatch: {rel}")
        total += size
        if total > MAX_TOTAL_BYTES:
            raise ArtifactContractError("bundle exceeds 100 MiB total artifact limit")
        digest = _sha256(path)
        if digest != entry["sha256"]:
            raise ArtifactContractError(f"artifact SHA-256 mismatch: {rel}")
        verified.append({"path": rel, "size_bytes": size, "sha256": digest})
    return {"valid": True, "run_id": expected_run_id, "operation_id": expected_operation_id,
            "dataset_id": expected_dataset_id, "dataset_sha256": expected_dataset_sha256,
            "evidence_class": "synthetic_development", "files_verified": len(verified),
            "total_bytes": total, "artifacts": verified, "published": False,
            "executed_or_deserialized": False, "promotion_authority": False}

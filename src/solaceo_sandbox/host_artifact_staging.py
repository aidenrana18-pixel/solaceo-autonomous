"""Host-side atomic quarantine staging for worker artifact bundles.

This is an operator-side copy/verification primitive, not a worker broker.
It accepts flat files only, uses no-follow file opens, and never promotes.
"""
from __future__ import annotations

import os
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Any

from solaceo_autonomous.artifact_staging_contract import ArtifactContractError, validate_bundle

MAX_FILES = 100
MAX_TOTAL_BYTES = 100 * 1024 * 1024


class StagingError(RuntimeError):
    pass


def _copy_flat_bundle(source: Path, destination: Path) -> None:
    if source.is_symlink() or not source.is_dir():
        raise StagingError("worker output must be a real directory")
    source_fd = os.open(source, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0))
    total = 0
    count = 0
    try:
        for name in sorted(os.listdir(source_fd)):
            if name in (".", "..") or "/" in name or "\\" in name or name in ("",):
                raise StagingError("invalid flat artifact filename")
            src_fd = os.open(name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), dir_fd=source_fd)
            try:
                info = os.fstat(src_fd)
                if not stat.S_ISREG(info.st_mode):
                    raise StagingError("worker bundle may contain regular files only")
                count += 1
                total += info.st_size
                if count > MAX_FILES or total > MAX_TOTAL_BYTES:
                    raise StagingError("worker bundle exceeds file-count or byte limit")
                out_path = destination / name
                out_fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                try:
                    with os.fdopen(os.dup(src_fd), "rb") as src, os.fdopen(out_fd, "wb") as out:
                        shutil.copyfileobj(src, out, length=1024 * 1024)
                        out.flush()
                        os.fsync(out.fileno())
                except Exception:
                    try: os.close(out_fd)
                    except OSError: pass
                    raise
            finally:
                os.close(src_fd)
    finally:
        os.close(source_fd)
    dir_fd = os.open(destination, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def stage_bundle(source_dir: str | Path, quarantine_root: str | Path, *, expected_run_id: str,
                 expected_operation_id: str, expected_dataset_id: str,
                 expected_dataset_sha256: str) -> dict[str, Any]:
    """Copy, verify and atomically place a bundle in host-only quarantine."""
    source = Path(source_dir)
    quarantine = Path(quarantine_root)
    if quarantine.is_symlink():
        raise StagingError("quarantine root cannot be a symlink")
    quarantine.mkdir(mode=0o700, parents=True, exist_ok=True)
    if quarantine.stat().st_mode & 0o077:
        raise StagingError("quarantine root permissions must exclude group and other access")
    final = quarantine / expected_run_id
    if final.exists() or final.is_symlink():
        raise StagingError("quarantine destination already exists; refusing overwrite")
    temp = Path(tempfile.mkdtemp(prefix=".incoming-", dir=quarantine))
    os.chmod(temp, 0o700)
    try:
        _copy_flat_bundle(source, temp)
        result = validate_bundle(temp, expected_run_id=expected_run_id,
                                 expected_operation_id=expected_operation_id,
                                 expected_dataset_id=expected_dataset_id,
                                 expected_dataset_sha256=expected_dataset_sha256)
        os.rename(temp, final)
        parent_fd = os.open(quarantine, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try: os.fsync(parent_fd)
        finally: os.close(parent_fd)
        return {**result, "quarantine_path": str(final), "published": False,
                "evidence_state": "experiment_result_unverified", "promotion_authority": False}
    except (OSError, ArtifactContractError, StagingError):
        if temp.exists():
            shutil.rmtree(temp, ignore_errors=True)
        raise

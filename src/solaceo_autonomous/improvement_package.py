"""Host-side creation, verification, and explicit application of code-change packages.

Candidate generation and validation happen elsewhere. This module treats a candidate
patch as untrusted data, limits its paths, binds it to one Git base commit, and applies
only the exact patch hash approved by the owner.

CLI examples::

    python -m solaceo_autonomous.improvement_package create --patch candidate.diff \
        --metadata candidate-metadata.json --validation validation.json
    python -m solaceo_autonomous.improvement_package validate improvement_packages/<id>.json
    python -m solaceo_autonomous.improvement_package apply improvement_packages/<id>.json \
        --approve-sha256 <exact-patch-sha256>
    python -m solaceo_autonomous.improvement_package rollback improvement_packages/<id>.json

Applying a package changes the current working tree but does not commit, push, or deploy. A package is
applied only after its rollback has been rehearsed on a copy of the files it touches.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from .candidate_path_policy import is_protected_candidate_path
from .schema_validation import SchemaValidationError, validate_instance

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parents[1]
SCHEMA_PATH = PACKAGE_DIR / "improvement_package.schema.json"
DEFAULT_PACKAGE_DIR = REPO_ROOT / "improvement_packages"
APPROVAL_DIR_NAME = ".solaceo-approvals"
MAX_PATCH_BYTES = 2_000_000
MAX_PACKAGE_BYTES = 4_500_000
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
KEY_ID_RE = re.compile(r"^[0-9a-f]{16}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40,64}$")
GIT_PATH_RE = re.compile(r"^diff --git a/([^\s]+) b/([^\s]+)$")
SAFE_PATH_RE = re.compile(r"^[A-Za-z0-9_./-]+$")
PACKAGE_FIELDS = {
    "schema_version", "package_id", "created_utc", "status", "base_commit",
    "source_snapshot_sha256", "patch_sha256", "package_sha256", "patch",
    "changed_paths", "base_file_hashes", "summary",
    "rationale", "evidence", "validation", "risks", "rollback",
}
OPTIONAL_PACKAGE_FIELDS = {"candidate_archive_sha256"}
METADATA_FIELDS = {"summary", "rationale", "evidence", "risks", "rollback"}
VALIDATION_FIELDS = {
    "status", "checks", "runner", "run_id", "report_sha256", "archive_sha256",
    "base_sha256", "provenance_signature",
}
CHECK_FIELDS = {"name", "status", "details"}

# These files implement or configure the outer trust boundary. Candidate code may
# improve other source files, but it cannot replace the package gate or its policy.
PROTECTED_SOURCE_FILES = {
    "policy.json", "control_plane.py", "schema_validation.py", "settings.py",
    "promotion_gate.py", "improvement_package.py", "improvement_package.schema.json",
    "candidate_path_policy.py", "run_provenance.py",
    "registry.jsonl", "reply_tracks.py",
}
PROTECTED_TEST_PARTS = {
    "policy", "sandbox", "promotion", "improvement_package", "control_plane",
    "reply_tracks", "run_provenance",
}
PROTECTED_PARTS = {
    ".git", ".env", "env", "secrets", "secret", "credentials", "credential",
    "sandbox", "kernel", "deploy", "deployment", "network-isolation", "modal",
    "runtime_state", ".provenance.key",
}
PROTECTED_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".env"}


class ImprovementPackageError(ValueError):
    """Raised when a candidate package is malformed, unsafe, stale, or unapproved."""


def _repo_root(value: Path) -> Path:
    root = Path(value).expanduser()
    if root.is_symlink() or not root.is_dir():
        raise ImprovementPackageError("Repository root must be a real directory, not a symlink.")
    root = root.resolve(strict=True)
    result = _git(root, ["rev-parse", "--show-toplevel"])
    git_root = Path(result.stdout.decode("utf-8").strip()).resolve(strict=True)
    if git_root != root:
        raise ImprovementPackageError("Repository root must be the Git worktree root.")
    return root


def _git(root: Path, args: list[str], *, input_bytes: bytes | None = None,
         timeout: int = 30) -> subprocess.CompletedProcess[bytes]:
    try:
        result = subprocess.run(
            ["git", *args], cwd=root, input=input_bytes, capture_output=True,
            timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ImprovementPackageError(f"Git command failed: {type(exc).__name__}.") from None
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace")[-1200:].strip()
        raise ImprovementPackageError(f"Git command failed ({result.returncode}): {detail}")
    return result


def _head_commit(root: Path) -> str:
    commit = _git(root, ["rev-parse", "HEAD"]).stdout.decode("ascii", errors="strict").strip()
    if not COMMIT_RE.fullmatch(commit):
        raise ImprovementPackageError("Git returned an invalid HEAD commit ID.")
    return commit


def _canonical_hash(value: dict[str, Any]) -> str:
    unsigned = {key: item for key, item in value.items() if key != "package_sha256"}
    encoded = json.dumps(unsigned, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _validate_metadata(metadata: Any) -> dict[str, Any]:
    if not isinstance(metadata, dict) or set(metadata) != METADATA_FIELDS:
        raise ImprovementPackageError(
            "metadata must contain exactly summary, rationale, evidence, risks, and rollback."
        )
    if not isinstance(metadata["summary"], str) or not 12 <= len(metadata["summary"].strip()) <= 2000:
        raise ImprovementPackageError("summary must contain 12 to 2000 characters.")
    if not isinstance(metadata["rationale"], str) or not 12 <= len(metadata["rationale"].strip()) <= 8000:
        raise ImprovementPackageError("rationale must contain 12 to 8000 characters.")
    if not isinstance(metadata["rollback"], str) or not 12 <= len(metadata["rollback"].strip()) <= 2000:
        raise ImprovementPackageError("rollback must contain 12 to 2000 characters.")
    for name in ("evidence", "risks"):
        values = metadata[name]
        if not isinstance(values, list) or (name == "risks" and not values) or len(values) > 100:
            raise ImprovementPackageError(f"{name} must be a list with at most 100 entries.")
        max_length = 1000 if name == "evidence" else 2000
        if any(not isinstance(item, str) or not item.strip() or len(item) > max_length for item in values):
            raise ImprovementPackageError(f"{name} contains an invalid entry.")
    return {
        "summary": metadata["summary"].strip(),
        "rationale": metadata["rationale"].strip(),
        "evidence": [item.strip() for item in metadata["evidence"]],
        "risks": [item.strip() for item in metadata["risks"]],
        "rollback": metadata["rollback"].strip(),
    }


def _validate_validation(validation: Any) -> dict[str, Any]:
    if not isinstance(validation, dict) or not {"status", "checks"}.issubset(validation):
        raise ImprovementPackageError("validation must include status and checks.")
    if set(validation) - VALIDATION_FIELDS:
        raise ImprovementPackageError("validation contains unsupported fields.")
    if not isinstance(validation["status"], str) or validation["status"] not in {"passed", "failed", "not_run"}:
        raise ImprovementPackageError("validation status must be passed, failed, or not_run.")
    if not isinstance(validation["checks"], list) or len(validation["checks"]) > 100:
        raise ImprovementPackageError("validation checks must be a list with at most 100 entries.")
    checks: list[dict[str, str]] = []
    for check in validation["checks"]:
        if not isinstance(check, dict) or set(check) != CHECK_FIELDS:
            raise ImprovementPackageError("each validation check requires name, status, and details.")
        if not isinstance(check["name"], str) or not check["name"].strip() or len(check["name"]) > 200:
            raise ImprovementPackageError("validation check name is invalid.")
        if not isinstance(check["status"], str) or check["status"] not in {"passed", "failed", "not_run"}:
            raise ImprovementPackageError("validation check status is invalid.")
        if not isinstance(check["details"], str) or len(check["details"]) > 2000:
            raise ImprovementPackageError("validation check details are invalid.")
        checks.append({"name": check["name"].strip(), "status": check["status"], "details": check["details"]})
    if validation["status"] == "passed" and any(check["status"] != "passed" for check in checks):
        raise ImprovementPackageError("overall validation cannot pass when any listed check did not pass.")
    if validation["status"] == "passed" and not checks:
        raise ImprovementPackageError("passed validation must list at least one passed check.")
    clean: dict[str, Any] = {"status": validation["status"], "checks": checks}
    for field in ("runner", "run_id"):
        if field in validation:
            value = validation[field]
            limit = 200 if field == "runner" else 128
            if not isinstance(value, str) or len(value) > limit:
                raise ImprovementPackageError(f"validation {field} is invalid.")
            clean[field] = value
    for field in ("report_sha256", "archive_sha256", "base_sha256"):
        if field not in validation:
            continue
        digest = validation[field]
        if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
            raise ImprovementPackageError(f"validation {field} is invalid.")
        clean[field] = digest
    if "provenance_signature" in validation:
        sig_obj = validation["provenance_signature"]
        if (
            not isinstance(sig_obj, dict)
            or set(sig_obj) != {"algorithm", "key_id", "sig"}
            or sig_obj.get("algorithm") != "hmac-sha256"
            or not isinstance(sig_obj.get("key_id"), str)
            or not KEY_ID_RE.fullmatch(sig_obj["key_id"])
            or not isinstance(sig_obj.get("sig"), str)
            or not SHA256_RE.fullmatch(sig_obj["sig"])
        ):
            raise ImprovementPackageError("validation provenance_signature is invalid.")
        clean["provenance_signature"] = {
            "algorithm": "hmac-sha256",
            "key_id": sig_obj["key_id"],
            "sig": sig_obj["sig"],
        }
    if validation["status"] == "passed" and not {"archive_sha256", "base_sha256"}.issubset(clean):
        raise ImprovementPackageError("passed validation must bind both archive_sha256 and base_sha256.")
    return clean


def _validate_path(root: Path, relative: str) -> str:
    if not isinstance(relative, str) or not relative or "\\" in relative or "\x00" in relative:
        raise ImprovementPackageError("Patch path is invalid.")
    if not SAFE_PATH_RE.fullmatch(relative):
        raise ImprovementPackageError("Patch paths may use only simple ASCII path characters.")
    path = PurePosixPath(relative)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ImprovementPackageError("Patch path must be a normalized repository-relative path.")
    if len(path.parts) < 2 or path.parts[0] not in {"src", "docs", "tests"}:
        raise ImprovementPackageError("Patch files must be under src/, docs/, or tests/.")
    if is_protected_candidate_path(path.as_posix()):
        raise ImprovementPackageError(f"Patch path is protected from candidate self-edit: {relative}")
    lower_parts = [part.casefold() for part in path.parts]
    if any(part in PROTECTED_PARTS or any(token in part for token in ("sandbox", "kernel", "secret", "credential"))
           for part in lower_parts):
        raise ImprovementPackageError(f"Patch path enters a protected area: {relative}")
    basename = path.name.casefold()
    if (basename in PROTECTED_SOURCE_FILES
            or basename.startswith(".env")
            or any(token in basename for token in ("secret", "credential", "private_key", "policy"))
            or path.suffix.casefold() in PROTECTED_SUFFIXES):
        raise ImprovementPackageError(f"Patch path is a protected policy or secret file: {relative}")
    if path.parts[0] == "docs" and len(path.parts) > 1 and path.parts[1].casefold() in {"governance", "reference", "reports"}:
        raise ImprovementPackageError(f"Patch path is a protected governance or evidence document: {relative}")
    if path.parts[:2] == ("src", "solaceo_autonomous") and len(path.parts) > 2:
        if path.parts[2] in {"datasets", "runs", "models", "data", "improvement_packages", "planner_proposals"}:
            raise ImprovementPackageError(f"Patch path targets generated or data content: {relative}")
    if path.parts[0] == "tests" and any(
        any(token in part.casefold() for token in PROTECTED_TEST_PARTS) for part in path.parts[1:]
    ):
        raise ImprovementPackageError(f"Patch path targets trust-boundary tests: {relative}")

    current = root
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise ImprovementPackageError(f"Patch path traverses a symlink: {relative}")
    return path.as_posix()


def _patch_paths(root: Path, patch_text: str) -> list[str]:
    patch_bytes = patch_text.encode("utf-8")
    if not patch_bytes or len(patch_bytes) > MAX_PATCH_BYTES:
        raise ImprovementPackageError(f"Patch must be between 1 byte and {MAX_PATCH_BYTES} bytes.")
    if "\x00" in patch_text:
        raise ImprovementPackageError("Binary or NUL-containing patches are not accepted.")
    paths: list[str] = []
    current: str | None = None
    old_header: str | None = None
    new_header: str | None = None
    for line in patch_text.splitlines():
        # Git emits binary metadata in column zero. Hunk text has a diff
        # prefix, including when it quotes a binary marker verbatim.
        if line.startswith(("GIT binary patch", "Binary files ")):
            raise ImprovementPackageError("Binary or NUL-containing patches are not accepted.")
        if line.startswith("diff --git "):
            if current is not None:
                if old_header is None or new_header is None:
                    raise ImprovementPackageError("Every diff section must have --- and +++ file headers.")
                paths.append(current)
            match = GIT_PATH_RE.fullmatch(line)
            if not match or match.group(1) != match.group(2):
                raise ImprovementPackageError("Renames, quoted paths, and malformed diff headers are not accepted.")
            current = _validate_path(root, match.group(1))
            old_header = new_header = None
            continue
        if line.startswith(("rename from ", "rename to ", "copy from ", "copy to ")):
            raise ImprovementPackageError("Renames and copies are not accepted in improvement patches.")
        if line.startswith(("old mode ", "new mode ")):
            raise ImprovementPackageError("File mode changes are not accepted.")
        if line.startswith("new file mode ") and line != "new file mode 100644":
            raise ImprovementPackageError("Only regular non-executable file additions are accepted.")
        if line.startswith("deleted file mode ") and line != "deleted file mode 100644":
            raise ImprovementPackageError("Only regular non-executable file deletions are accepted.")
        if current is None:
            if line.strip():
                raise ImprovementPackageError("Patch must use standard Git unified-diff format.")
            continue
        if line.startswith("--- "):
            marker = line[4:]
            if marker == "/dev/null" or marker == "a/" + current:
                old_header = marker
            else:
                raise ImprovementPackageError("Diff source header does not match the validated path.")
        elif line.startswith("+++ "):
            marker = line[4:]
            if marker == "/dev/null" or marker == "b/" + current:
                new_header = marker
            else:
                raise ImprovementPackageError("Diff destination header does not match the validated path.")
    if current is not None:
        if old_header is None or new_header is None:
            raise ImprovementPackageError("Every diff section must have --- and +++ file headers.")
        paths.append(current)
    if not paths or len(paths) > 200 or len(set(paths)) != len(paths):
        raise ImprovementPackageError("Patch must change 1 to 200 unique permitted files.")
    if not any(line.startswith("@@ ") or line in {"new file mode 100644", "deleted file mode 100644"}
               for line in patch_text.splitlines()):
        raise ImprovementPackageError("Patch contains no file-content or file-add/delete changes.")
    return paths


def _source_snapshot_sha256(root: Path) -> str:
    """Hash the repository source context, excluding generated research data."""
    excluded = {"datasets", "runs", "models", "data", "__pycache__", "improvement_packages",
                "planner_proposals", "runtime_state", ".provenance.key"}
    digest = hashlib.sha256()
    roots = [root / name for name in ("src", "docs", "tests") if (root / name).is_dir()]
    files: list[Path] = []
    for source_root in roots:
        for path in source_root.rglob("*"):
            if any(part in excluded for part in path.relative_to(root).parts):
                continue
            if path.name == ".provenance.key":
                continue
            if path.is_symlink():
                raise ImprovementPackageError("Source snapshot contains a symlink; refusing ambiguous snapshot.")
            if path.is_file():
                if path.relative_to(root).as_posix() != "src/solaceo_autonomous/registry.jsonl":
                    files.append(path)
    for name in ("README.md", "pyproject.toml", "solaceo.example.toml"):
        path = root / name
        if path.is_symlink():
            raise ImprovementPackageError(f"Source snapshot contains a symlink: {name}")
        if path.is_file():
            files.append(path)
    for path in sorted(files, key=lambda item: item.relative_to(root).as_posix()):
        relative = path.relative_to(root).as_posix()
        file_digest = hashlib.sha256()
        size = 0
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                file_digest.update(chunk)
                size += len(chunk)
        digest.update(relative.encode("utf-8") + b"\0" + str(size).encode("ascii") + b"\0")
        digest.update(file_digest.digest())
    return digest.hexdigest()


def _target_file_hashes(root: Path, paths: list[str]) -> dict[str, str | None]:
    hashes: dict[str, str | None] = {}
    for relative in paths:
        target = root.joinpath(*PurePosixPath(relative).parts)
        if target.is_symlink():
            raise ImprovementPackageError(f"Touched path is a symlink: {relative}")
        if not target.exists():
            hashes[relative] = None
        elif not target.is_file():
            raise ImprovementPackageError(f"Touched path is not a regular file: {relative}")
        else:
            hashes[relative] = hashlib.sha256(target.read_bytes()).hexdigest()
    return hashes


def _current_candidate_archive_sha256(root: Path) -> str:
    """Rebuild the deterministic filtered snapshot used by the remote validator."""
    try:
        from .self_repair_agent import build_source_archive

        _archive, digest = build_source_archive(root)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        raise ImprovementPackageError(f"Could not rebuild the candidate source snapshot: {type(exc).__name__}.") from None
    return digest


def _verify_target_file_hashes(root: Path, expected: dict[str, str | None]) -> None:
    actual = _target_file_hashes(root, list(expected))
    for relative, expected_hash in expected.items():
        if actual[relative] != expected_hash:
            raise ImprovementPackageError(f"Touched file differs from the archived source snapshot: {relative}")


def _check_patch(root: Path, patch: bytes) -> None:
    result = subprocess.run(
        ["git", "apply", "--check", "--whitespace=error", "-"], cwd=root,
        input=patch, capture_output=True, timeout=30, check=False,
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace")[-1200:].strip()
        raise ImprovementPackageError(f"Patch does not apply cleanly: {detail}")


def rehearse_rollback(root: Path, patch: bytes, paths: list[str]) -> dict[str, str | None]:
    """Apply the patch to a copy of the touched files, take it back, and compare. Returns the hashes with the patch applied."""
    before = _target_file_hashes(root, paths)
    with tempfile.TemporaryDirectory(prefix="solaceo-rollback-") as folder:
        copy = Path(folder).resolve()
        _git(copy, ["init", "-q"])
        for relative in paths:
            if before[relative] is not None:
                target = copy / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((root / relative).read_bytes())
        _git(copy, ["apply", "-"], input_bytes=patch)
        applied = _target_file_hashes(copy, paths)
        _git(copy, ["apply", "-R", "-"], input_bytes=patch)
        if _target_file_hashes(copy, paths) != before:
            raise ImprovementPackageError("Rollback rehearsal did not give back the original files.")
    return applied


def _schema_validate(package: dict[str, Any]) -> None:
    try:
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        validate_instance(schema, package)
    except (OSError, json.JSONDecodeError, SchemaValidationError) as exc:
        raise ImprovementPackageError(f"Package schema validation failed: {exc}") from None
    if set(package) - PACKAGE_FIELDS - OPTIONAL_PACKAGE_FIELDS or not PACKAGE_FIELDS.issubset(package):
        raise ImprovementPackageError("Package fields do not match the v1 contract.")


def _validate_package(package: Any, root: Path) -> tuple[dict[str, Any], bytes, list[str]]:
    if not isinstance(package, dict):
        raise ImprovementPackageError("Improvement package must be a JSON object.")
    _schema_validate(package)
    patch_text = package["patch"]
    try:
        patch = patch_text.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ImprovementPackageError("Patch text is not valid UTF-8.") from None
    if hashlib.sha256(patch).hexdigest() != package["patch_sha256"]:
        raise ImprovementPackageError("Patch digest does not match the exact patch text.")
    if not SHA256_RE.fullmatch(package["source_snapshot_sha256"]):
        raise ImprovementPackageError("Source snapshot digest is invalid.")
    if _canonical_hash(package) != package["package_sha256"]:
        raise ImprovementPackageError("Package digest does not match package contents.")
    validation = package["validation"]
    if (("base_sha256" in validation and package["source_snapshot_sha256"] != validation["base_sha256"])
            or ("archive_sha256" in validation
                and package.get("candidate_archive_sha256") != validation["archive_sha256"])):
        raise ImprovementPackageError("Package source snapshot does not match the validated candidate archive.")
    paths = _patch_paths(root, patch_text)
    if paths != package["changed_paths"]:
        raise ImprovementPackageError("Package changed_paths do not match the patch headers.")
    base_hashes = package["base_file_hashes"]
    if not isinstance(base_hashes, dict) or set(base_hashes) != set(paths):
        raise ImprovementPackageError("base_file_hashes must name every changed path exactly once.")
    if any(value is not None and (not isinstance(value, str) or not SHA256_RE.fullmatch(value))
           for value in base_hashes.values()):
        raise ImprovementPackageError("base_file_hashes contains an invalid SHA-256 value.")
    return package, patch, paths


def _read_package(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_PACKAGE_BYTES:
        raise ImprovementPackageError("Package must be a regular file under the 4.5 MiB limit.")
    try:
        package = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        raise ImprovementPackageError("Package must be valid UTF-8 JSON.") from None
    return package


def create_package(repo_root: Path, patch_text: str, metadata: dict,
                   validation: dict) -> dict:
    """Create an immutable, non-overwriting package bound to the current Git HEAD.

    Candidate patch generation and test execution are intentionally outside this
    host-side module. ``validation`` records their results; this function never runs it.
    """
    root = _repo_root(Path(repo_root))
    if not isinstance(patch_text, str):
        raise ImprovementPackageError("patch_text must be a string.")
    try:
        patch = patch_text.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ImprovementPackageError("patch_text must be valid UTF-8.") from None
    paths = _patch_paths(root, patch_text)
    clean_metadata = _validate_metadata(metadata)
    clean_validation = _validate_validation(validation)
    base_commit = _head_commit(root)
    source_snapshot = (clean_validation["base_sha256"] if "base_sha256" in clean_validation
                       else _source_snapshot_sha256(root))
    base_file_hashes = _target_file_hashes(root, paths)
    if _head_commit(root) != base_commit:
        raise ImprovementPackageError("Repository HEAD changed while the source snapshot was being captured.")
    _check_patch(root, patch)

    now = datetime.now(UTC)
    package_id = f"improvement-{now.strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(6)}"
    package: dict[str, Any] = {
        "schema_version": "solaceo-improvement-package-v1",
        "package_id": package_id,
        "created_utc": now.isoformat().replace("+00:00", "Z"),
        "status": "awaiting_owner_approval",
        "base_commit": base_commit,
        "source_snapshot_sha256": source_snapshot,
        "patch_sha256": hashlib.sha256(patch).hexdigest(),
        "package_sha256": "0" * 64,
        "patch": patch_text,
        "changed_paths": paths,
        "base_file_hashes": base_file_hashes,
        **clean_metadata,
        "validation": clean_validation,
    }
    if "archive_sha256" in clean_validation:
        package["candidate_archive_sha256"] = clean_validation["archive_sha256"]
    package["package_sha256"] = _canonical_hash(package)
    _schema_validate(package)
    rendered = (json.dumps(package, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")
    if len(rendered) > MAX_PACKAGE_BYTES:
        raise ImprovementPackageError("Serialized package exceeds the 4.5 MiB limit.")

    out_dir = root / "improvement_packages"
    if out_dir.is_symlink():
        raise ImprovementPackageError("Package directory cannot be a symlink.")
    out_dir.mkdir(mode=0o700, exist_ok=True)
    if out_dir.stat().st_mode & 0o077:
        raise ImprovementPackageError("Package directory permissions must exclude group and other access.")
    destination = out_dir / f"{package_id}.json"
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(rendered)
            stream.flush()
            os.fsync(stream.fileno())
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    dir_fd = os.open(out_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)
    return {
        "created": True, "status": package["status"], "package_id": package_id,
        "package_path": str(destination), "base_commit": package["base_commit"],
        "source_snapshot_sha256": package["source_snapshot_sha256"],
        "patch_sha256": package["patch_sha256"], "package_sha256": package["package_sha256"],
        "changed_paths": paths,
    }


def _approval_blocker(approvals: Path, package_id: str) -> str | None:
    """A decision marker is terminal, even when unreadable or a dangling symlink."""
    try:
        mode = approvals.lstat().st_mode
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(mode):
        return "Approval log directory cannot be a symlink."
    if not stat.S_ISDIR(mode):
        return "Approval log path must be a directory."
    if mode & 0o077:
        return "Approval log permissions must exclude group and other access."
    for suffix, message in (
        (".rejected.json", "Package has a rejection record and cannot be applied."),
        (".json", "Approval record already exists; refusing duplicate application."),
    ):
        try:
            (approvals / f"{package_id}{suffix}").lstat()
        except FileNotFoundError:
            continue
        return message
    return None


def validate_package(repo_root: Path, package_path: Path) -> dict[str, Any]:
    """Verify package schema, hashes, path allowlist, and applicability without applying."""
    root = _repo_root(Path(repo_root))
    package, patch, paths = _validate_package(_read_package(Path(package_path)), root)
    current_head = _head_commit(root)
    base_is_current = package["base_commit"] == current_head
    archive_digest = package.get("candidate_archive_sha256")
    source_archive_is_current = (archive_digest is None
                                 or archive_digest == _current_candidate_archive_sha256(root))
    try:
        _verify_target_file_hashes(root, package["base_file_hashes"])
        targets_match = True
    except ImprovementPackageError:
        targets_match = False
    try:
        _check_patch(root, patch)
        patch_check_passed = True
        patch_check_error = None
    except ImprovementPackageError as exc:
        patch_check_passed = False
        patch_check_error = str(exc)
    blocker = _approval_blocker(root / APPROVAL_DIR_NAME, package["package_id"])
    approval_ready = (blocker is None and package["status"] == "awaiting_owner_approval"
                      and package["validation"]["status"] == "passed")
    return {
        "valid": True, "applicable": (approval_ready and base_is_current and targets_match
                                         and source_archive_is_current and patch_check_passed),
        "package_id": package["package_id"], "status": package["status"],
        "base_commit": package["base_commit"], "current_head": current_head,
        "base_is_current": base_is_current,
        "source_snapshot_sha256": package["source_snapshot_sha256"],
        "candidate_archive_sha256": package.get("candidate_archive_sha256"),
        "source_archive_is_current": source_archive_is_current,
        "targets_match_archived_snapshot": targets_match,
        "patch_check_passed": patch_check_passed, "patch_check_error": patch_check_error,
        "approval_ready": approval_ready, "approval_blocker": blocker,
        "patch_sha256": package["patch_sha256"], "package_sha256": package["package_sha256"],
        "changed_paths": paths, "validation_status": package["validation"]["status"],
        "applied": False,
    }


def apply_package(repo_root: Path, package_path: Path, approved_sha256: str) -> dict:
    """Apply the exact patch after matching explicit owner approval; write an audit record."""
    root = _repo_root(Path(repo_root))
    package, patch, paths = _validate_package(_read_package(Path(package_path)), root)
    if not isinstance(approved_sha256, str) or not SHA256_RE.fullmatch(approved_sha256):
        raise ImprovementPackageError("--approve-sha256 must be a lowercase SHA-256 digest.")
    if not secrets.compare_digest(approved_sha256, package["patch_sha256"]):
        raise ImprovementPackageError("Approval digest does not match the exact package patch.")
    if package["status"] != "awaiting_owner_approval":
        raise ImprovementPackageError("Package is not awaiting owner approval.")
    if package["validation"]["status"] != "passed":
        raise ImprovementPackageError("Only packages with passed validation may be applied.")
    if _head_commit(root) != package["base_commit"]:
        raise ImprovementPackageError("Repository HEAD changed since this package was created.")
    if (package.get("candidate_archive_sha256") is not None
            and _current_candidate_archive_sha256(root) != package["candidate_archive_sha256"]):
        raise ImprovementPackageError("Candidate source snapshot changed since this package was validated.")
    _verify_target_file_hashes(root, package["base_file_hashes"])
    for relative in paths:
        _validate_path(root, relative)
    _check_patch(root, patch)
    applied_file_hashes = rehearse_rollback(root, patch, paths)

    approvals = root / APPROVAL_DIR_NAME
    blocker = _approval_blocker(approvals, package["package_id"])
    if blocker:
        raise ImprovementPackageError(blocker)
    approvals.mkdir(mode=0o700, exist_ok=True)
    final_record = approvals / f"{package['package_id']}.json"
    temporary = approvals / f".incoming-{secrets.token_hex(12)}"
    approval = {
        "schema_version": "solaceo-improvement-approval-v1",
        "package_id": package["package_id"],
        "package_sha256": package["package_sha256"],
        "patch_sha256": package["patch_sha256"],
        "approved_digest": approved_sha256,
        "approved_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "approval_method": "explicit_cli_patch_sha256",
        "base_commit": package["base_commit"],
        "source_snapshot_sha256": package["source_snapshot_sha256"],
        "candidate_archive_sha256": package.get("candidate_archive_sha256"),
        "base_file_hashes": package["base_file_hashes"],
        "applied_file_hashes": applied_file_hashes,
        "changed_paths": paths,
        "apply_status": "approved_and_applied",
        "committed": False,
        "pushed": False,
        "deployed": False,
    }
    encoded = (json.dumps(approval, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
    except Exception:
        temporary.unlink(missing_ok=True)
        raise

    patch_applied = False
    try:
        # Recheck decisions made while staging and syncing the audit record.
        blocker = _approval_blocker(approvals, package["package_id"])
        if blocker:
            raise ImprovementPackageError(blocker)
        applied = subprocess.run(
            ["git", "apply", "--whitespace=error", "-"], cwd=root,
            input=patch, capture_output=True, timeout=30, check=False,
        )
        if applied.returncode:
            detail = applied.stderr.decode("utf-8", errors="replace")[-1200:].strip()
            raise ImprovementPackageError(f"Patch application failed: {detail}")
        patch_applied = True
        if _head_commit(root) != package["base_commit"]:
            raise ImprovementPackageError("HEAD changed during patch application; inspect the worktree manually.")
        os.link(temporary, final_record)
        temporary.unlink()
        dir_fd = os.open(approvals, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except Exception:
        # If Git applied the patch, retain the hidden staged record for recovery.
        if not patch_applied and temporary.exists():
            temporary.unlink(missing_ok=True)
        raise

    return {
        "applied": True, "package_id": package["package_id"],
        "patch_sha256": package["patch_sha256"], "changed_paths": paths,
        "candidate_archive_sha256": package.get("candidate_archive_sha256"),
        "approval_record": str(final_record), "committed": False, "pushed": False, "deployed": False,
    }


def rollback_package(repo_root: Path, package_path: Path) -> dict[str, Any]:
    """Take an applied package back. Refuses if the touched files are no longer what the package left behind."""
    root = _repo_root(Path(repo_root))
    package, patch, paths = _validate_package(_read_package(Path(package_path)), root)
    approvals = root / APPROVAL_DIR_NAME
    record_path = approvals / f"{package['package_id']}.json"
    undone_path = approvals / f"{package['package_id']}.rolled-back.json"
    if approvals.is_symlink() or record_path.is_symlink() or not record_path.is_file():
        raise ImprovementPackageError("Package has no approval record, so it was not applied here.")
    if undone_path.is_symlink() or undone_path.exists():
        raise ImprovementPackageError("Package has already been rolled back.")
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
        applied = record["applied_file_hashes"]
    except (OSError, UnicodeError, ValueError, KeyError, TypeError):
        raise ImprovementPackageError("Approval record is unreadable or names no applied files.") from None
    if record.get("package_sha256") != package["package_sha256"]:
        raise ImprovementPackageError("Approval record belongs to another package.")
    if not isinstance(applied, dict) or set(applied) != set(paths) or _target_file_hashes(root, paths) != applied:
        raise ImprovementPackageError("Touched files changed since the package was applied; roll back by hand.")
    _git(root, ["apply", "-R", "-"], input_bytes=patch)
    _verify_target_file_hashes(root, package["base_file_hashes"])
    undone = {"schema_version": "solaceo-improvement-rollback-v1", "package_id": package["package_id"], "package_sha256": package["package_sha256"],
              "patch_sha256": package["patch_sha256"], "restored_file_hashes": package["base_file_hashes"],
              "rolled_back_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z")}
    fd = os.open(undone_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(json.dumps(undone, sort_keys=True, indent=2) + "\n")
    return {"rolled_back": True, "package_id": package["package_id"], "changed_paths": paths, "rollback_record": str(undone_path)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Host-side Solaceo improvement package gate")
    subparsers = parser.add_subparsers(dest="command", required=True)
    create = subparsers.add_parser("create", help="Create a non-overwriting approval package")
    create.add_argument("--patch", required=True, type=Path)
    create.add_argument("--metadata", required=True, type=Path,
                        help="JSON with summary, rationale, evidence, risks, and rollback")
    create.add_argument("--validation", required=True, type=Path,
                        help="JSON validation report produced by the candidate runner")
    create.add_argument("--repo", type=Path, default=REPO_ROOT)
    validate = subparsers.add_parser("validate", help="Verify a package without applying")
    validate.add_argument("package", type=Path)
    validate.add_argument("--repo", type=Path, default=REPO_ROOT)
    apply = subparsers.add_parser("apply", help="Apply one exact patch after explicit approval")
    apply.add_argument("package", type=Path)
    apply.add_argument("--approve-sha256", required=True,
                       help="Exact patch SHA-256 printed by package creation/review")
    apply.add_argument("--repo", type=Path, default=REPO_ROOT)
    rollback = subparsers.add_parser("rollback", help="Take an applied package back")
    rollback.add_argument("package", type=Path)
    rollback.add_argument("--repo", type=Path, default=REPO_ROOT)
    args = parser.parse_args(argv)
    try:
        if args.command == "create":
            patch_path = args.patch.expanduser()
            if patch_path.is_symlink() or not patch_path.is_file() or patch_path.stat().st_size > MAX_PATCH_BYTES:
                raise ImprovementPackageError("Patch input must be a regular file under the 2 MiB limit.")
            try:
                patch_text = patch_path.read_text(encoding="utf-8")
                metadata = json.loads(args.metadata.expanduser().read_text(encoding="utf-8"))
                validation = json.loads(args.validation.expanduser().read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                raise ImprovementPackageError(f"Could not read create inputs: {type(exc).__name__}.") from None
            result = create_package(args.repo, patch_text, metadata, validation)
        elif args.command == "validate":
            result = validate_package(args.repo, args.package.expanduser())
        elif args.command == "rollback":
            result = rollback_package(args.repo, args.package.expanduser())
        else:
            result = apply_package(args.repo, args.package.expanduser(), args.approve_sha256)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except (ImprovementPackageError, OSError, ValueError) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)}, sort_keys=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

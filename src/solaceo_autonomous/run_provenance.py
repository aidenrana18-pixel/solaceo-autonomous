"""HMAC-SHA256 run provenance signing and verification for benchmarks and validations."""
from __future__ import annotations

import errno
import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import tempfile
from pathlib import Path
from typing import Any, Literal

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_KEY_PATH = REPO_ROOT / "runtime_state" / ".provenance.key"
_INITIAL_DEFAULT_KEY_PATH = DEFAULT_KEY_PATH
ENV_KEY_VAR = "SOLACEO_PROVENANCE_KEY"
SIGNATURE_FIELD = "provenance_signature"
ALGORITHM = "hmac-sha256"
KEY_BYTES = 32
MAX_KEY_FILE_BYTES = 4096
KEY_ID_RE = re.compile(r"^[0-9a-f]{16}$")
SIG_RE = re.compile(r"^[0-9a-f]{64}$")
HEX_KEY_RE = re.compile(r"^(?:[0-9a-fA-F]{2}){16,}$")

VerifyStatus = Literal["verified", "unsigned_legacy", "invalid"]


class ProvenanceError(ValueError):
    """Raised when a provenance key is unsafe or signing material is invalid."""


def _canonical_bytes(payload: dict[str, Any]) -> bytes:
    if not isinstance(payload, dict):
        raise ProvenanceError("Payload must be a JSON object.")
    unsigned = {key: value for key, value in payload.items() if key != SIGNATURE_FIELD}
    try:
        rendered = json.dumps(
            unsigned,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ProvenanceError(f"Payload cannot be canonicalized for provenance signing: {exc}") from None
    return rendered.encode("utf-8")


def _env_key_bytes() -> bytes:
    raw = os.environ[ENV_KEY_VAR].strip()
    if not raw:
        raise ProvenanceError(f"{ENV_KEY_VAR} must not be empty.")
    if HEX_KEY_RE.fullmatch(raw):
        return bytes.fromhex(raw)
    return raw.encode("utf-8")


def _resolve_key_source(key_path: Path) -> tuple[str, Path | None]:
    candidate = Path(key_path)
    if candidate == _INITIAL_DEFAULT_KEY_PATH:
        if ENV_KEY_VAR in os.environ:
            return ("env", None)
        return ("path", Path(DEFAULT_KEY_PATH).expanduser())
    return ("path", candidate.expanduser())


def _check_path_safety(path: Path) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise ProvenanceError("Provenance key path must not be or traverse a symlink.")
    if path.parent.exists() and not path.parent.is_dir():
        raise ProvenanceError("Provenance key parent must be a directory.")


def _read_existing_key(path: Path, *, missing_ok: bool) -> bytes | None:
    _check_path_safety(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        if missing_ok:
            return None
        raise ProvenanceError("Provenance key file is missing.") from None
    except OSError as exc:
        if exc.errno == getattr(errno, "ELOOP", -1):
            raise ProvenanceError("Provenance key path must not be a symlink.") from None
        raise ProvenanceError(f"Cannot open provenance key safely: {exc.strerror or type(exc).__name__}") from None

    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ProvenanceError("Provenance key path must be a regular file.")
        if info.st_mode & 0o077:
            raise ProvenanceError("Provenance key file permissions must exclude group and other access.")
        data = stream.read(MAX_KEY_FILE_BYTES + 1)
    if not data or len(data) > MAX_KEY_FILE_BYTES:
        raise ProvenanceError("Provenance key contains invalid signing material.")
    return data


def _load_or_create_key(key_path: Path) -> bytes:
    source, resolved = _resolve_key_source(key_path)
    if source == "env":
        return _env_key_bytes()
    assert resolved is not None
    existing = _read_existing_key(resolved, missing_ok=True)
    if existing is not None:
        return existing

    resolved.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    secret = secrets.token_bytes(KEY_BYTES)
    tmp_fd, tmp_name = tempfile.mkstemp(dir=resolved.parent, prefix=".provenance-key-")
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(tmp_fd, 0o600)
        with os.fdopen(tmp_fd, "wb") as stream:
            stream.write(secret)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(tmp_path, resolved)
        except FileExistsError:
            loaded = _read_existing_key(resolved, missing_ok=False)
            assert loaded is not None
            return loaded
    finally:
        tmp_path.unlink(missing_ok=True)
    return secret


def _load_key_for_verify(key_path: Path) -> bytes | None:
    source, resolved = _resolve_key_source(key_path)
    if source == "env":
        return _env_key_bytes()
    assert resolved is not None
    return _read_existing_key(resolved, missing_ok=True)


def sign_payload(payload: dict[str, Any], *, key_path: Path = DEFAULT_KEY_PATH) -> dict[str, Any]:
    """Return a shallow copy of ``payload`` with a canonical HMAC-SHA256 ``provenance_signature``."""
    canonical = _canonical_bytes(payload)
    key = _load_or_create_key(key_path)
    key_id = hashlib.sha256(key).hexdigest()[:16]
    sig = hmac.new(key, canonical, hashlib.sha256).hexdigest()
    signed = dict(payload)
    signed[SIGNATURE_FIELD] = {
        "algorithm": ALGORITHM,
        "key_id": key_id,
        "sig": sig,
    }
    return signed


def verify_payload(payload: dict[str, Any], *, key_path: Path = DEFAULT_KEY_PATH) -> VerifyStatus:
    """Verify ``payload`` provenance: returns 'verified', 'unsigned_legacy', or 'invalid'."""
    if not isinstance(payload, dict):
        return "invalid"
    if SIGNATURE_FIELD not in payload:
        return "unsigned_legacy"
    envelope = payload.get(SIGNATURE_FIELD)
    if not isinstance(envelope, dict) or set(envelope) != {"algorithm", "key_id", "sig"}:
        return "invalid"
    algorithm = envelope.get("algorithm")
    key_id = envelope.get("key_id")
    sig = envelope.get("sig")
    if (
        algorithm != ALGORITHM
        or not isinstance(key_id, str)
        or not KEY_ID_RE.fullmatch(key_id)
        or not isinstance(sig, str)
        or not SIG_RE.fullmatch(sig)
    ):
        return "invalid"
    try:
        canonical = _canonical_bytes(payload)
    except ProvenanceError:
        return "invalid"
    key = _load_key_for_verify(key_path)
    if key is None:
        return "invalid"
    expected_key_id = hashlib.sha256(key).hexdigest()[:16]
    expected_sig = hmac.new(key, canonical, hashlib.sha256).hexdigest()
    if not (hmac.compare_digest(key_id, expected_key_id) and hmac.compare_digest(sig, expected_sig)):
        return "invalid"
    return "verified"

"""Read-only research feed exposing only kernel-signed verified findings.

Prototype verifier uses an explicit trusted public-key path and detached Ed25519
signature over canonical JSON. It does not promote or mutate source records.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

SHA_RE = re.compile(r"^[a-f0-9]{64}$")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$")
ALLOWED_STATES = {"independently_verified", "rejected"}
# Production trust anchor: DER-encoded Ed25519 public-key SHA-256 fingerprint.
PINNED_EVALUATOR_PUBLIC_KEY = Path("/Users/Shared/solaceo-exchange/feed/evaluator_ed25519.pub.pem")
PINNED_EVALUATOR_PUBLIC_KEY_DER_SHA256 = "a488e0ad1bf25fbab1cc6cb8f78466afb0b1efabf15d27e233a12ff3630763f0"


class ResearchFeedError(ValueError):
    pass


def _canonical(record: dict[str, Any]) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def verify_and_project(record_path: str | Path, signature_path: str | Path,
                        public_key_path: str | Path) -> dict[str, Any]:
    record_file, sig_file, key_file = map(Path, (record_path, signature_path, public_key_path))
    for p in (record_file, sig_file, key_file):
        if p.is_symlink() or not p.is_file():
            raise ResearchFeedError("record, signature and trusted public key must be regular non-symlink files")
    if record_file.stat().st_size > 256 * 1024 or sig_file.stat().st_size != 64:
        raise ResearchFeedError("signed record exceeds size limit or Ed25519 signature is not 64 bytes")
    try:
        record = json.loads(record_file.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ResearchFeedError("invalid signed record JSON") from exc
    if not isinstance(record, dict) or record.get("evidence_state") not in ALLOWED_STATES:
        raise ResearchFeedError("only independently_verified or rejected records may enter this feed")
    if record.get("promotion_status") != "not_promoted":
        raise ResearchFeedError("feed refuses promoted or promotion-claiming records")
    for field in ("record_id", "experiment_id", "dataset_id", "summary"):
        if not isinstance(record.get(field), str) or not record[field].strip():
            raise ResearchFeedError(f"missing required field: {field}")
    if not ID_RE.fullmatch(record["record_id"]) or not ID_RE.fullmatch(record["experiment_id"]) or not ID_RE.fullmatch(record["dataset_id"]):
        raise ResearchFeedError("invalid record identity")
    if not isinstance(record.get("artifact_sha256"), str) or not SHA_RE.fullmatch(record["artifact_sha256"]):
        raise ResearchFeedError("invalid artifact SHA-256")
    if not isinstance(record.get("evaluation_sha256"), str) or not SHA_RE.fullmatch(record["evaluation_sha256"]):
        raise ResearchFeedError("invalid evaluation SHA-256")
    if record.get("verifier_id") != "solaceo-immutable-kernel-ed25519-v1":
        raise ResearchFeedError("untrusted verifier identity")
    openssl = "/opt/homebrew/bin/openssl" if Path("/opt/homebrew/bin/openssl").exists() else (shutil.which("openssl") or "openssl")
    with tempfile.NamedTemporaryFile(prefix="solaceo-feed-verify-", delete=True) as canonical_file:
        canonical_file.write(_canonical(record))
        canonical_file.flush()
        verify = subprocess.run([openssl, "pkeyutl", "-verify", "-pubin", "-inkey", str(key_file),
                                 "-rawin", "-in", canonical_file.name, "-sigfile", str(sig_file)],
                                capture_output=True, check=False)
    if verify.returncode != 0:
        raise ResearchFeedError("signature verification failed")
    # Deliberately project a minimal, non-sensitive subset. Never expose raw data paths or logs.
    return {
        "record_id": record["record_id"],
        "experiment_id": record["experiment_id"],
        "dataset_id": record["dataset_id"],
        "evidence_state": record["evidence_state"],
        "summary": record["summary"][:2000],
        "artifact_sha256": record["artifact_sha256"],
        "evaluation_sha256": record["evaluation_sha256"],
        "verifier_id": record["verifier_id"],
        "promotion_status": "not_promoted",
        "signature_verified": True,
    }


def verify_production_and_project(record_path: str | Path, signature_path: str | Path) -> dict[str, Any]:
    """Verify using the single production-pinned evaluator key, never a caller key."""
    key_file = PINNED_EVALUATOR_PUBLIC_KEY
    if key_file.is_symlink() or not key_file.is_file():
        raise ResearchFeedError("pinned evaluator public key is missing or unsafe")
    openssl = "/opt/homebrew/bin/openssl" if Path("/opt/homebrew/bin/openssl").exists() else (shutil.which("openssl") or "openssl")
    try:
        exported = subprocess.run(
            [openssl, "pkey", "-pubin", "-in", str(key_file), "-outform", "DER"],
            capture_output=True, check=False, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ResearchFeedError("could not inspect pinned evaluator public key") from exc
    if exported.returncode != 0:
        raise ResearchFeedError("pinned evaluator public key is invalid")
    import hashlib
    if hashlib.sha256(exported.stdout).hexdigest() != PINNED_EVALUATOR_PUBLIC_KEY_DER_SHA256:
        raise ResearchFeedError("pinned evaluator public key fingerprint mismatch")
    return verify_and_project(record_path, signature_path, key_file)

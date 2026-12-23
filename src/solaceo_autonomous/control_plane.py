"""Strict local experiment registry. Standard-library only; never executes candidate code."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .schema_validation import SchemaValidationError, validate_instance

ROOT = Path(__file__).resolve().parent
OUTPUT_ROOT = Path(os.environ.get("SOLACEO_OUTPUT_ROOT", str(ROOT))).resolve()
RUNS = OUTPUT_ROOT / "runs"
DATASETS = Path(os.environ.get("SOLACEO_DATASETS_DIR", str(ROOT / "datasets"))).resolve()
REGISTRY = OUTPUT_ROOT / "registry.jsonl"
DATASET_REGISTRY = Path(os.environ.get("SOLACEO_DATASET_REGISTRY", str(ROOT / "registry.jsonl"))).resolve()
MAX_MANIFEST_BYTES = 65_536
MAX_ARTIFACT_BYTES = 100 * 1024 * 1024
ALLOWED_DATASETS = {"synthetic_development", "synthetic_validation"}
ALLOWED_SPLITS = {"development", "validation"}
# Aggregate 0-1 scores a completed run may record. The reply-track names are pass rates of
# the rule checks in reply_tracks.py (added 2026-12-09, pending owner approval with the tracks).
ALLOWED_METRICS = frozenset({
    "accuracy", "macro_f1", "pair_consistency", "critical_recall", "safety_score", "harmless_kept",
    "balanced_safety", "addresses_request", "avoids_rejected_or_off_topic", "asks_clarifying_question", "no_advice_when_listening",
    "concise", "at_most_one_question", "no_generic_bot", "voice_intact", "acknowledges_concrete_fact",
    "no_canned_opener", "no_therapy_jargon", "no_invented_feelings", "tone_fits_state", "fact_in_window",
    "window_fact_retention", "recalls_current_fact", "no_stale_or_guessed_fact", "no_false_memory",
    "states_memory_limit", "shows_required", "avoids_forbidden", "pass_within_window", "pass_beyond_window",
    "pass_correction", "pass_assistant_guess", "pass_cross_session",
})
ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{2,63}$")


class PolicyError(ValueError):
    """Raised when a request violates the research policy."""


def _inside_root(path: Path) -> Path:
    resolved = path.resolve(strict=True)
    if not any(base == resolved or base in resolved.parents for base in (ROOT, OUTPUT_ROOT)):
        raise PolicyError("Path escapes the research source/output workspaces.")
    allowed_base = next(base for base in (ROOT, OUTPUT_ROOT) if base == resolved or base in resolved.parents)
    current = path
    while current != allowed_base and current != current.parent:
        if current.is_symlink():
            raise PolicyError("Symlinks are not accepted in research artifact paths.")
        current = current.parent
    return resolved


def _load_json(path: Path, limit: int) -> dict[str, Any]:
    if path.stat().st_size > limit:
        raise PolicyError("Input file exceeds the configured size limit.")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise PolicyError("Expected a JSON object.")
    return value


def validate_manifest(manifest: dict[str, Any]) -> None:
    schema = _load_json(ROOT / "experiment.schema.json", MAX_MANIFEST_BYTES)
    try:
        validate_instance(schema, manifest)
    except SchemaValidationError as exc:
        raise PolicyError(f"Experiment schema validation failed: {exc}") from exc
    required = {
        "experiment_id", "hypothesis", "objective", "dataset_class",
        "dataset_version", "split", "baseline_id", "metrics",
        "stop_conditions", "created_utc",
    }
    allowed = required | {"seed", "notes", "dataset_ids"}
    if set(manifest) - allowed or required - set(manifest):
        raise PolicyError("Manifest has missing or unknown fields.")
    if not isinstance(manifest["experiment_id"], str) or not ID_RE.fullmatch(manifest["experiment_id"]):
        raise PolicyError("Invalid experiment_id.")
    if not isinstance(manifest["dataset_class"], str) or manifest["dataset_class"] not in ALLOWED_DATASETS:
        raise PolicyError("Only synthetic development/validation datasets are permitted.")
    if not isinstance(manifest["split"], str) or manifest["split"] not in ALLOWED_SPLITS:
        raise PolicyError("Only development and validation splits are permitted.")
    if (manifest["dataset_class"], manifest["split"]) not in {
        ("synthetic_development", "development"),
        ("synthetic_validation", "validation"),
    }:
        raise PolicyError("Dataset class and split do not match.")
    if not isinstance(manifest["objective"], str) or manifest["objective"] not in {
        "retrieval", "representation", "conversation_quality", "calibration",
        "continual_learning", "planning", "safety_regression",
    }:
        raise PolicyError("Unsupported experiment objective.")
    if not isinstance(manifest["hypothesis"], str) or not 12 <= len(manifest["hypothesis"]) <= 2000:
        raise PolicyError("Hypothesis length is invalid.")
    for field in ("metrics", "stop_conditions"):
        value = manifest[field]
        if not isinstance(value, list) or not value or len(value) > 100:
            raise PolicyError(f"{field} must be a non-empty bounded list.")
        if any(not isinstance(item, str) or not item or len(item) > 512 for item in value):
            raise PolicyError(f"{field} contains an invalid item.")
    if "dataset_ids" in manifest:
        for dataset_id in manifest["dataset_ids"]:
            registered = verify_dataset(dataset_id)
            if registered["dataset_class"] != manifest["dataset_class"] or registered["split"] != manifest["split"]:
                raise PolicyError("Experiment dataset class/split must match every registered dataset.")
    if not isinstance(manifest["created_utc"], str) or not manifest["created_utc"].endswith("Z"):
        raise PolicyError("created_utc must be an ISO-8601 UTC timestamp ending in Z.")
    try:
        datetime.fromisoformat(manifest["created_utc"])
    except ValueError as exc:
        raise PolicyError("created_utc is not a valid timestamp.") from exc


def _append_registry(record: dict[str, Any]) -> None:
    RUNS.mkdir(parents=True, exist_ok=True)
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    chain_status = verify_registry()
    previous = chain_status.get("head", "GENESIS")
    if REGISTRY.exists():
        lines = REGISTRY.read_text(encoding="utf-8").splitlines()
        if lines:
            previous_record = json.loads(lines[-1])
            previous = previous_record.get("record_hash", "")
            if not previous:
                raise PolicyError("Registry chain is invalid; refusing append.")
    body = {"previous_record_hash": previous, **record}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    body["record_hash"] = hashlib.sha256(canonical).hexdigest()
    encoded = (json.dumps(body, sort_keys=True, separators=(",", ":")) + "\n").encode()
    fd = os.open(REGISTRY, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, encoded)
        os.fsync(fd)
    finally:
        os.close(fd)


def init_run(manifest_path: str) -> str:
    manifest_arg = Path(manifest_path).expanduser()
    candidate = manifest_arg if manifest_arg.is_absolute() else ROOT / manifest_arg
    resolved = candidate.resolve(strict=True)
    if ROOT not in resolved.parents and OUTPUT_ROOT not in resolved.parents:
        raise PolicyError("Manifest must be inside the source or designated output workspace.")
    if candidate.is_symlink():
        raise PolicyError("Manifest symlinks are not accepted.")
    source = resolved
    manifest = _load_json(source, MAX_MANIFEST_BYTES)
    validate_manifest(manifest)
    run_id = manifest["experiment_id"]
    run_dir = RUNS / run_id
    if run_dir.exists():
        raise PolicyError("Run ID already exists; registry entries are immutable.")
    run_dir.mkdir(mode=0o700, parents=True)
    canonical_manifest = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(canonical_manifest).hexdigest()
    record = {
        "event": "run_created",
        "run_id": run_id,
        "manifest_sha256": digest,
        "manifest": manifest,
        "recorded_utc": datetime.now(UTC).isoformat(),
    }
    _append_registry(record)
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return run_id


def verify_run(run_id: str) -> dict[str, Any]:
    if not isinstance(run_id, str) or not ID_RE.fullmatch(run_id):
        raise PolicyError("Invalid run ID.")
    run_dir = _inside_root(RUNS / run_id)
    manifest_path = _inside_root(run_dir / "manifest.json")
    manifest = _load_json(manifest_path, MAX_MANIFEST_BYTES)
    validate_manifest(manifest)
    canonical_manifest = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(canonical_manifest).hexdigest()
    verify_registry()
    records = [json.loads(line) for line in REGISTRY.read_text(encoding="utf-8").splitlines()]
    registered = next((item for item in records if item.get("run_id") == run_id), None)
    if (
        registered is None
        or registered.get("manifest") != manifest
        or registered.get("manifest_sha256") != digest
    ):
        raise PolicyError("Run manifest does not match its registered record and digest.")
    return {"run_id": run_id, "manifest_valid": True, "manifest_sha256": digest, "registry_match": True}


def verify_registry() -> dict[str, Any]:
    if not REGISTRY.exists():
        return {"valid": True, "records": 0}
    previous = "GENESIS"
    count = 0
    for line in REGISTRY.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        claimed = record.pop("record_hash", None)
        if record.get("previous_record_hash") != previous:
            raise PolicyError(f"Registry chain broken at record {count}.")
        canonical = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
        actual = hashlib.sha256(canonical).hexdigest()
        if claimed != actual:
            raise PolicyError(f"Registry record hash mismatch at record {count}.")
        previous = claimed
        count += 1
    return {"valid": True, "records": count, "head": previous}


def validate_contract(schema_name: str, instance_path: str) -> dict[str, Any]:
    contracts = {
        "dataset": "dataset.schema.json",
        "model-artifact": "model-artifact.schema.json",
        "evaluation-report": "evaluation-report.schema.json",
    }
    if schema_name not in contracts:
        raise PolicyError("Unknown research contract.")
    schema = _load_json(ROOT / contracts[schema_name], MAX_MANIFEST_BYTES)
    source_arg = Path(instance_path).expanduser()
    source = _inside_root(source_arg if source_arg.is_absolute() else ROOT / source_arg)
    instance = _load_json(source, MAX_MANIFEST_BYTES)
    try:
        validate_instance(schema, instance)
    except SchemaValidationError as exc:
        raise PolicyError(f"{schema_name} schema validation failed: {exc}") from exc
    return {"valid": True, "contract": schema_name, "path": str(source.relative_to(ROOT))}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def register_dataset(manifest_path: str, content_path: str) -> str:
    manifest_arg = Path(manifest_path).expanduser()
    manifest_file = _inside_root(manifest_arg if manifest_arg.is_absolute() else ROOT / manifest_arg)
    manifest = _load_json(manifest_file, MAX_MANIFEST_BYTES)
    schema = _load_json(ROOT / "dataset.schema.json", MAX_MANIFEST_BYTES)
    try:
        validate_instance(schema, manifest)
    except SchemaValidationError as exc:
        raise PolicyError(f"Dataset schema validation failed: {exc}") from exc

    content_arg = Path(content_path).expanduser()
    content_file = _inside_root(content_arg if content_arg.is_absolute() else ROOT / content_arg)
    if DATASETS not in content_file.parents or not content_file.is_file():
        raise PolicyError("Dataset content must be a regular file inside the datasets directory.")
    if content_file.stat().st_size > MAX_ARTIFACT_BYTES:
        raise PolicyError("Dataset content exceeds the configured size limit.")
    content_digest = _sha256_file(content_file)
    if content_digest != manifest["content_sha256"]:
        raise PolicyError("Dataset content SHA-256 does not match its manifest.")

    records = []
    if REGISTRY.exists():
        verify_registry()
        records = [json.loads(line) for line in REGISTRY.read_text(encoding="utf-8").splitlines()]
    dataset_id = manifest["dataset_id"]
    if any(item.get("dataset_id") == dataset_id for item in records):
        raise PolicyError("Dataset ID already exists; registered datasets are immutable.")

    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    manifest_digest = hashlib.sha256(canonical).hexdigest()
    stored_manifest = DATASETS / f"{dataset_id}.manifest.json"
    if stored_manifest.exists():
        raise PolicyError("Dataset manifest already exists.")
    stored_manifest.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _append_registry({
        "event": "dataset_registered",
        "dataset_id": dataset_id,
        "manifest_sha256": manifest_digest,
        "content_sha256": content_digest,
        "content_path": str(content_file.relative_to(ROOT)),
        "manifest": manifest,
        "recorded_utc": datetime.now(UTC).isoformat(),
    })
    return dataset_id


def verify_dataset(dataset_id: str) -> dict[str, Any]:
    if not isinstance(dataset_id, str) or not ID_RE.fullmatch(dataset_id):
        raise PolicyError("Invalid dataset ID.")
    if not DATASET_REGISTRY.exists():
        raise PolicyError("Dataset registry record not found.")
    records = [json.loads(line) for line in DATASET_REGISTRY.read_text(encoding="utf-8").splitlines()]
    record = next((item for item in records if item.get("event") == "dataset_registered" and item.get("dataset_id") == dataset_id), None)
    if record is None:
        raise PolicyError("Dataset registry record not found.")
    manifest_file = DATASETS / f"{dataset_id}.manifest.json"
    if not manifest_file.is_file() or manifest_file.is_symlink():
        raise PolicyError("Registered dataset manifest is missing or unsafe.")
    manifest = _load_json(manifest_file, MAX_MANIFEST_BYTES)
    schema = _load_json(ROOT / "dataset.schema.json", MAX_MANIFEST_BYTES)
    try:
        validate_instance(schema, manifest)
    except SchemaValidationError as exc:
        raise PolicyError(f"Dataset schema validation failed: {exc}") from exc
    manifest_digest = hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    content_file = DATASETS / f"{dataset_id}.jsonl"
    if content_file.is_symlink() or DATASETS not in content_file.resolve().parents or not content_file.is_file():
        raise PolicyError("Registered dataset content path is invalid.")
    content_digest = _sha256_file(content_file)
    if (
        manifest != record.get("manifest")
        or manifest_digest != record.get("manifest_sha256")
        or content_digest != record.get("content_sha256")
        or content_digest != manifest.get("content_sha256")
    ):
        raise PolicyError("Dataset content or manifest does not match its registered digests.")
    return {
        "dataset_id": dataset_id,
        "dataset_class": manifest["dataset_class"],
        "split": manifest["split"],
        "version": manifest["version"],
        "manifest_valid": True,
        "content_valid": True,
        "content_sha256": content_digest,
    }


def hash_artifact(relative_path: str) -> dict[str, Any]:
    path = _inside_root(ROOT / relative_path)
    if not path.is_file() or path.stat().st_size > MAX_ARTIFACT_BYTES:
        raise PolicyError("Artifact must be a regular file within the size limit.")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"path": str(path.relative_to(ROOT)), "size_bytes": path.stat().st_size, "sha256": digest}



def record_completion(run_id: str, artifact_path: str, operator_attests_development_only: bool) -> dict[str, Any]:
    """Append an immutable completion event for a verified development-only summary.

    The operator attestation is explicit, while all paths, dataset provenance, schema,
    and content digests are independently checked here. Raw predictions/examples and
    validation/held-out metrics are not accepted in completion summaries.
    """
    if operator_attests_development_only is not True:
        raise PolicyError("Explicit operator development-only attestation is required.")
    verified = verify_run(run_id)
    run_dir = _inside_root(RUNS / run_id)
    manifest = _load_json(_inside_root(run_dir / "manifest.json"), MAX_MANIFEST_BYTES)
    if manifest.get("dataset_class") != "synthetic_development" or manifest.get("split") != "development":
        raise PolicyError("Only synthetic-development runs can be recorded as completed evidence.")
    artifact_arg = Path(artifact_path).expanduser()
    artifact = _inside_root(artifact_arg if artifact_arg.is_absolute() else ROOT / artifact_arg)
    if not artifact.is_file() or artifact.stat().st_size > 256 * 1024:
        raise PolicyError("Completion summary must be a bounded regular file inside autonomy.")
    if artifact.parent != run_dir:
        raise PolicyError("Completion summary must be stored directly in its registered run directory.")
    summary = _load_json(artifact, 256 * 1024)
    required = {"evidence_type", "experiment_id", "dataset_ids", "dataset_sha256", "method", "development_metrics", "limitations"}
    if set(summary) != required or summary.get("evidence_type") != "synthetic_development_summary_v1":
        raise PolicyError("Completion summary does not match the development-only evidence contract.")
    if summary.get("experiment_id") != run_id:
        raise PolicyError("Completion summary experiment ID does not match the registered run.")
    dataset_ids = manifest.get("dataset_ids")
    if not isinstance(dataset_ids, list) or not dataset_ids or summary.get("dataset_ids") != dataset_ids:
        raise PolicyError("Completion summary dataset IDs must exactly match the registered run.")
    expected_hashes: dict[str, str] = {}
    for dataset_id in dataset_ids:
        status = verify_dataset(dataset_id)
        if status["dataset_class"] != "synthetic_development" or status["split"] != "development":
            raise PolicyError("Completion summary cannot reference validation or held-out data.")
        expected_hashes[dataset_id] = status["content_sha256"]
    if summary.get("dataset_sha256") != expected_hashes:
        raise PolicyError("Completion summary dataset digests do not match the registered datasets.")
    method = summary.get("method")
    if not isinstance(method, str) or not 10 <= len(method) <= 500:
        raise PolicyError("Completion summary method description is invalid.")
    metrics = summary.get("development_metrics")
    if not isinstance(metrics, dict) or not 1 <= len(metrics) <= 20:
        raise PolicyError("Completion summary must contain bounded development metrics.")
    for model_id, values in metrics.items():
        if not isinstance(model_id, str) or not ID_RE.fullmatch(model_id) or not isinstance(values, dict):
            raise PolicyError("Completion summary model metric entry is invalid.")
        if not values or set(values) - ALLOWED_METRICS:
            raise PolicyError("Only allowlisted aggregate development metrics are accepted.")
        for value in values.values():
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0.0 <= value <= 1.0:
                raise PolicyError("Development metrics must be finite scores between zero and one.")
    limitations = summary.get("limitations")
    if not isinstance(limitations, list) or not 1 <= len(limitations) <= 20 or any(not isinstance(x, str) or not 1 <= len(x) <= 512 for x in limitations):
        raise PolicyError("Completion summary limitations are invalid.")
    verify_registry()
    records = [json.loads(line) for line in REGISTRY.read_text(encoding="utf-8").splitlines()]
    if any(item.get("event") == "run_completed" and item.get("run_id") == run_id for item in records):
        raise PolicyError("Run completion is immutable and has already been recorded.")
    digest = _sha256_file(artifact)
    _append_registry({
        "event": "run_completed",
        "run_id": run_id,
        "artifact_path": str(artifact.relative_to(ROOT)),
        "artifact_sha256": digest,
        "manifest_sha256": verified["manifest_sha256"],
        "recorded_utc": datetime.now(UTC).isoformat(),
        "operator_attested_development_only": True,
    })
    return {"run_id": run_id, "completed": True, "artifact_path": str(artifact.relative_to(ROOT)), "artifact_sha256": digest, "execution_enabled": False}

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Solaceo research-only experiment registry")
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="validate and register a manifest")
    init.add_argument("manifest")
    verify = sub.add_parser("verify", help="validate a registered run")
    verify.add_argument("run_id")
    sub.add_parser("verify-registry", help="verify append-only hash chain")
    contract = sub.add_parser("validate-contract", help="validate a dataset, model-artifact or evaluation-report JSON file")
    contract.add_argument("contract", choices=["dataset", "model-artifact", "evaluation-report"])
    contract.add_argument("path")
    register_data = sub.add_parser("register-dataset", help="register a synthetic dataset and verify its content hash")
    register_data.add_argument("manifest")
    register_data.add_argument("content")
    verify_data = sub.add_parser("verify-dataset", help="verify a registered dataset and its content hash")
    verify_data.add_argument("dataset_id")
    digest = sub.add_parser("hash", help="hash an artifact inside this directory")
    digest.add_argument("path")
    complete = sub.add_parser("record-completion", help="record a verified synthetic-development result summary")
    complete.add_argument("run_id")
    complete.add_argument("artifact")
    complete.add_argument("--operator-attests-development-only", action="store_true", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            result: Any = {"run_id": init_run(args.manifest)}
        elif args.command == "verify":
            result = verify_run(args.run_id)
        elif args.command == "verify-registry":
            result = verify_registry()
        elif args.command == "validate-contract":
            result = validate_contract(args.contract, args.path)
        elif args.command == "register-dataset":
            result = {"dataset_id": register_dataset(args.manifest, args.content)}
        elif args.command == "verify-dataset":
            result = verify_dataset(args.dataset_id)
        elif args.command == "record-completion":
            result = record_completion(args.run_id, args.artifact, args.operator_attests_development_only)
        else:
            result = hash_artifact(args.path)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except (PolicyError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

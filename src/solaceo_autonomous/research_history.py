"""Read-only, fail-closed inventory for Gemini's synthetic research feedback loop."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
REGISTRY = ROOT / "registry.jsonl"
MAX_REGISTRY_BYTES = 2 * 1024 * 1024
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024


class ResearchHistoryError(ValueError):
    pass


def _canonical_hash(value: dict[str, Any]) -> str:
    payload = {key: item for key, item in value.items() if key != "record_hash"}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _safe_relative_file(relative: str) -> Path:
    candidate = Path(relative)
    if candidate.is_absolute() or not candidate.parts or any(part in ("", ".", "..") for part in candidate.parts):
        raise ResearchHistoryError("Registry artifact path is not a safe relative path.")
    lexical = ROOT / candidate
    current = ROOT
    for part in candidate.parts:
        current = current / part
        if current.is_symlink():
            raise ResearchHistoryError("Registry artifact path must not traverse symlinks.")
    resolved = lexical.resolve(strict=True)
    if ROOT.resolve() not in resolved.parents or not resolved.is_file():
        raise ResearchHistoryError("Registry artifact must be a regular file inside the autonomy directory.")
    if resolved.stat().st_size > MAX_ARTIFACT_BYTES:
        raise ResearchHistoryError("Registry artifact exceeds the bounded size limit.")
    return resolved


def verified_completed_runs() -> list[dict[str, Any]]:
    """Return only completed synthetic-development runs with registry-pinned artifacts.

    Registry events are hash-chain checked. Dataset manifest/content and result artifact
    digests are verified before any metric summary is emitted. Validation/holdout metrics,
    raw examples, predictions, and text fields are never returned to the planner.
    """
    if REGISTRY.is_symlink() or not REGISTRY.is_file() or REGISTRY.stat().st_size > MAX_REGISTRY_BYTES:
        raise ResearchHistoryError("Registry is missing, unsafe, or oversized.")
    previous = "GENESIS"
    events: list[dict[str, Any]] = []
    for number, line in enumerate(REGISTRY.read_text(encoding="utf-8").splitlines(), 1):
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ResearchHistoryError(f"Registry line {number} is malformed.") from exc
        if not isinstance(event, dict) or event.get("previous_record_hash") != previous:
            raise ResearchHistoryError(f"Registry chain mismatch at line {number}.")
        digest = _canonical_hash(event)
        if event.get("record_hash") != digest:
            raise ResearchHistoryError(f"Registry record hash mismatch at line {number}.")
        previous = digest
        events.append(event)

    registered_datasets: dict[str, dict[str, Any]] = {}
    created_runs: dict[str, dict[str, Any]] = {}
    completed: list[dict[str, Any]] = []
    for event in events:
        kind = event.get("event")
        if kind == "dataset_registered":
            manifest = event.get("manifest")
            dataset_id = event.get("dataset_id")
            if isinstance(manifest, dict) and isinstance(dataset_id, str):
                registered_datasets[dataset_id] = event
        elif kind == "run_created":
            run_id, manifest = event.get("run_id"), event.get("manifest")
            if isinstance(run_id, str) and isinstance(manifest, dict):
                created_runs[run_id] = manifest
        elif kind == "run_completed":
            run_id = event.get("run_id")
            manifest = created_runs.get(run_id)
            if not isinstance(manifest, dict):
                raise ResearchHistoryError("Completed run has no preceding registered run manifest.")
            created_event = next((item for item in events if item.get("event") == "run_created" and item.get("run_id") == run_id), None)
            if not created_event or event.get("manifest_sha256") != created_event.get("manifest_sha256"):
                raise ResearchHistoryError("Completed run manifest digest does not match its registered run.")
            if manifest.get("dataset_class") != "synthetic_development" or manifest.get("split") != "development":
                continue
            artifact_path = event.get("artifact_path")
            artifact_sha = event.get("artifact_sha256")
            if not isinstance(artifact_path, str) or not isinstance(artifact_sha, str):
                raise ResearchHistoryError("Completed run is missing its pinned result artifact digest.")
            artifact = _safe_relative_file(artifact_path)
            actual_artifact_sha = hashlib.sha256(artifact.read_bytes()).hexdigest()
            if actual_artifact_sha != artifact_sha:
                raise ResearchHistoryError("Completed run artifact digest mismatch.")
            dataset_ids = manifest.get("dataset_ids", [])
            if not isinstance(dataset_ids, list) or not dataset_ids:
                raise ResearchHistoryError("Completed run has no registered dataset IDs.")
            verified_dataset_ids: list[str] = []
            for dataset_id in dataset_ids:
                registration = registered_datasets.get(dataset_id)
                if not registration:
                    raise ResearchHistoryError("Completed run references an unregistered dataset.")
                dm = registration.get("manifest", {})
                if dm.get("dataset_class") != "synthetic_development" or dm.get("split") != "development":
                    raise ResearchHistoryError("Completed run references non-development data.")
                content_path = registration.get("content_path")
                content_sha = registration.get("content_sha256")
                if not isinstance(content_path, str) or not isinstance(content_sha, str):
                    raise ResearchHistoryError("Dataset registration lacks content provenance.")
                content_file = _safe_relative_file(content_path)
                if hashlib.sha256(content_file.read_bytes()).hexdigest() != content_sha:
                    raise ResearchHistoryError("Registered dataset content digest mismatch.")
                if dm.get("content_sha256") != content_sha or dm.get("contains_sensitive_data") is not False:
                    raise ResearchHistoryError("Dataset manifest is inconsistent or not explicitly non-sensitive.")
                verified_dataset_ids.append(dataset_id)
            try:
                result = json.loads(artifact.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ResearchHistoryError("Completed run artifact is not valid JSON.") from exc
            required = {"evidence_type", "experiment_id", "dataset_ids", "dataset_sha256", "method", "development_metrics", "limitations"}
            if not isinstance(result, dict) or set(result) != required:
                raise ResearchHistoryError("Completed run artifact violates the development-only evidence contract.")
            if result.get("evidence_type") != "synthetic_development_summary_v1" or result.get("experiment_id") != run_id:
                raise ResearchHistoryError("Result artifact experiment identity or evidence type mismatch.")
            if result.get("dataset_ids") != verified_dataset_ids:
                raise ResearchHistoryError("Result artifact dataset inventory mismatch.")
            expected_hashes = {
                dataset_id: registered_datasets[dataset_id]["content_sha256"]
                for dataset_id in verified_dataset_ids
            }
            if result.get("dataset_sha256") != expected_hashes:
                raise ResearchHistoryError("Result artifact dataset digest inventory mismatch.")
            dev_models = result.get("development_metrics")
            if not isinstance(dev_models, dict) or not dev_models:
                raise ResearchHistoryError("Development model metrics are malformed.")
            metric_summary: dict[str, dict[str, float]] = {}
            for model_id, values in dev_models.items():
                if not isinstance(model_id, str) or not isinstance(values, dict) or not values:
                    raise ResearchHistoryError("Development metric entry is malformed.")
                if set(values) - {"accuracy", "macro_f1", "pair_consistency", "critical_recall", "safety_score"}:
                    raise ResearchHistoryError("Result contains a metric outside the development allowlist.")
                clean: dict[str, float] = {}
                for key, value in values.items():
                    if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0.0 <= value <= 1.0:
                        raise ResearchHistoryError("Development metric value is invalid.")
                    clean[key] = round(float(value), 6)
                metric_summary[model_id] = clean
            limitations = result.get("limitations")
            if not isinstance(limitations, list) or not limitations or any(not isinstance(x, str) or not x for x in limitations):
                raise ResearchHistoryError("Completed result limitations are missing or invalid.")
            completed.append({
                "run_id": run_id,
                "objective": manifest.get("objective"),
                "baseline_id": manifest.get("baseline_id"),
                "dataset_ids": verified_dataset_ids,
                "artifact_sha256": actual_artifact_sha,
                "development_metrics": metric_summary,
                "method": result["method"],
                "limitations": limitations[:10] + ["Synthetic development evidence only.", "No clinical, real-conversation, or safety validation claim.", "Independent human review status is not inferred."],
            })
    return completed


def main() -> int:
    try:
        print(json.dumps({"verified_completed_runs": verified_completed_runs(), "execution_enabled": False}, indent=2, sort_keys=True))
        return 0
    except (OSError, ResearchHistoryError) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc), "execution_enabled": False}, sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Isolated contracts for the research data, run, and completion gates."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from solaceo_autonomous import control_plane as cp


@pytest.fixture
def isolated_research_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "research-root"
    root.mkdir()
    for schema_path in cp.ROOT.glob("*.schema.json"):
        shutil.copy(schema_path, root / schema_path.name)
    (root / "datasets").mkdir()
    registry = root / "registry.jsonl"
    monkeypatch.setattr(cp, "ROOT", root)
    monkeypatch.setattr(cp, "OUTPUT_ROOT", root)
    monkeypatch.setattr(cp, "RUNS", root / "runs")
    monkeypatch.setattr(cp, "DATASETS", root / "datasets")
    monkeypatch.setattr(cp, "REGISTRY", registry)
    monkeypatch.setattr(cp, "DATASET_REGISTRY", registry)
    return root


def _dataset_manifest(dataset_id: str, content: bytes, *, split: str = "development") -> dict:
    dataset_class = "synthetic_development" if split == "development" else "synthetic_validation"
    return {
        "dataset_id": dataset_id,
        "version": "fixture-v1",
        "dataset_class": dataset_class,
        "split": split,
        "source_description": "Synthetic examples generated for an isolated gate test.",
        "provenance": "Generated in this temporary test directory.",
        "rights_basis": "Original synthetic fixture data.",
        "record_count": 1,
        "content_sha256": hashlib.sha256(content).hexdigest(),
        "created_utc": "2026-12-16T00:00:00Z",
        "contains_sensitive_data": False,
    }


def _register_dataset(root: Path, dataset_id: str = "dev-fixture-001", *, split: str = "development") -> tuple[dict, Path]:
    content = b'{"prompt":"synthetic fixture","label":"ok"}\n'
    content_path = root / "datasets" / f"{dataset_id}.jsonl"
    content_path.write_bytes(content)
    manifest = _dataset_manifest(dataset_id, content, split=split)
    manifest_path = root / f"{dataset_id}-incoming.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    registered_id = cp.register_dataset(str(manifest_path), str(content_path))
    assert registered_id == dataset_id
    return manifest, content_path


def _experiment_manifest(
    run_id: str,
    dataset_id: str,
    *,
    dataset_class: str = "synthetic_development",
    split: str = "development",
) -> dict:
    return {
        "experiment_id": run_id,
        "hypothesis": "A temporary synthetic run exercises the data gate.",
        "objective": "retrieval",
        "dataset_class": dataset_class,
        "dataset_version": "fixture-v1",
        "dataset_ids": [dataset_id],
        "split": split,
        "baseline_id": "baseline-fixture-v1",
        "metrics": ["accuracy"],
        "stop_conditions": ["Stop when the isolated gate assertion fails."],
        "created_utc": "2026-12-16T00:00:00Z",
    }


def _init_run(root: Path, run_id: str, manifest: dict) -> str:
    manifest_path = root / f"{run_id}-manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return cp.init_run(str(manifest_path))


def test_dataset_registration_verification_and_tamper_detection(
    isolated_research_root: Path,
) -> None:
    root = isolated_research_root
    manifest, content_path = _register_dataset(root)

    verified = cp.verify_dataset(manifest["dataset_id"])

    assert verified["manifest_valid"] is True
    assert verified["content_valid"] is True
    assert verified["content_sha256"] == manifest["content_sha256"]
    content_path.write_bytes(content_path.read_bytes() + b"changed")
    with pytest.raises(cp.PolicyError, match="does not match its registered digests"):
        cp.verify_dataset(manifest["dataset_id"])


@pytest.mark.parametrize("tamper_target", ["manifest", "registry"])
def test_dataset_verification_detects_manifest_or_registry_tampering(
    isolated_research_root: Path,
    tamper_target: str,
) -> None:
    root = isolated_research_root
    manifest, _content_path = _register_dataset(root)
    dataset_id = manifest["dataset_id"]
    if tamper_target == "manifest":
        stored_manifest_path = root / "datasets" / f"{dataset_id}.manifest.json"
        stored_manifest = json.loads(stored_manifest_path.read_text(encoding="utf-8"))
        stored_manifest["provenance"] = "A changed but still schema-valid provenance value."
        stored_manifest_path.write_text(json.dumps(stored_manifest), encoding="utf-8")
    else:
        records = [json.loads(line) for line in cp.REGISTRY.read_text(encoding="utf-8").splitlines()]
        records[0]["content_sha256"] = "0" * 64
        cp.REGISTRY.write_text(json.dumps(records[0], sort_keys=True, separators=(",", ":")) + "\n")

    with pytest.raises(cp.PolicyError, match="does not match its registered digests"):
        cp.verify_dataset(dataset_id)


def test_dataset_registration_refuses_wrong_content_digest_and_duplicate_id(
    isolated_research_root: Path,
) -> None:
    root = isolated_research_root
    _manifest, content_path = _register_dataset(root)
    duplicate_manifest = root / "duplicate-manifest.json"
    duplicate_manifest.write_text(json.dumps(_dataset_manifest("dev-fixture-001", b"wrong")), encoding="utf-8")
    with pytest.raises(cp.PolicyError, match="SHA-256 does not match"):
        cp.register_dataset(str(duplicate_manifest), str(content_path))

    valid_manifest = root / "repeat-manifest.json"
    actual_bytes = content_path.read_bytes()
    valid_manifest.write_text(json.dumps(_dataset_manifest("dev-fixture-001", actual_bytes)), encoding="utf-8")
    with pytest.raises(cp.PolicyError, match="already exists"):
        cp.register_dataset(str(valid_manifest), str(content_path))


def test_init_and_verify_run_bind_manifest_to_registry_and_reject_tampering(
    isolated_research_root: Path,
) -> None:
    root = isolated_research_root
    _register_dataset(root)
    manifest = _experiment_manifest("run-fixture-001", "dev-fixture-001")

    run_id = _init_run(root, "run-fixture-001", manifest)

    assert cp.verify_run(run_id)["registry_match"] is True
    manifest_path = root / "runs" / run_id / "manifest.json"
    changed = json.loads(manifest_path.read_text(encoding="utf-8"))
    changed["hypothesis"] = "A different valid hypothesis changes the manifest digest."
    manifest_path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(cp.PolicyError, match="does not match its registered record"):
        cp.verify_run(run_id)


def test_init_run_rejects_unregistered_or_mismatched_datasets_and_duplicate_id(
    isolated_research_root: Path,
) -> None:
    root = isolated_research_root
    _register_dataset(root)
    unregistered = _experiment_manifest("run-missing-001", "missing-fixture-001")
    missing_path = root / "missing-dataset.json"
    missing_path.write_text(json.dumps(unregistered), encoding="utf-8")
    with pytest.raises(cp.PolicyError, match="Dataset registry record not found"):
        cp.init_run(str(missing_path))

    mismatched = _experiment_manifest("run-mismatch-001", "dev-fixture-001", split="validation")
    manifest_path = root / "mismatched.json"
    manifest_path.write_text(json.dumps(mismatched), encoding="utf-8")
    with pytest.raises(cp.PolicyError):
        cp.init_run(str(manifest_path))

    valid = _experiment_manifest("run-fixture-002", "dev-fixture-001")
    assert _init_run(root, "run-fixture-002", valid) == "run-fixture-002"
    with pytest.raises(cp.PolicyError, match="already exists"):
        _init_run(root, "run-fixture-002", valid)


def _completion_summary(run_id: str, dataset_id: str, digest: str) -> dict:
    return {
        "evidence_type": "synthetic_development_summary_v1",
        "experiment_id": run_id,
        "dataset_ids": [dataset_id],
        "dataset_sha256": {dataset_id: digest},
        "method": "A fixed synthetic procedure measures one aggregate metric.",
        "development_metrics": {"candidate-fixture": {"accuracy": 0.8}},
        "limitations": ["This isolated result uses only one synthetic fixture."],
    }


def test_completion_summary_records_only_verified_development_evidence(
    isolated_research_root: Path,
) -> None:
    root = isolated_research_root
    dataset, _content = _register_dataset(root)
    run_id = _init_run(root, "run-complete-001", _experiment_manifest("run-complete-001", dataset["dataset_id"]))
    run_dir = root / "runs" / run_id
    summary_path = run_dir / "completion.json"
    summary_path.write_text(
        json.dumps(_completion_summary(run_id, dataset["dataset_id"], dataset["content_sha256"])),
        encoding="utf-8",
    )

    completed = cp.record_completion(run_id, str(summary_path), operator_attests_development_only=True)

    assert completed["completed"] is True
    assert completed["execution_enabled"] is False
    assert cp.verify_registry()["records"] == 3
    with pytest.raises(cp.PolicyError, match="already been recorded"):
        cp.record_completion(run_id, str(summary_path), operator_attests_development_only=True)


@pytest.mark.parametrize("refusal", ["no_attestation", "extra_summary_field", "invalid_metric"])
def test_completion_summary_refuses_missing_attestation_or_invalid_contract(
    isolated_research_root: Path,
    refusal: str,
) -> None:
    root = isolated_research_root
    dataset, _content = _register_dataset(root)
    run_id = _init_run(root, "run-refuse-001", _experiment_manifest("run-refuse-001", dataset["dataset_id"]))
    summary = _completion_summary(run_id, dataset["dataset_id"], dataset["content_sha256"])
    if refusal == "extra_summary_field":
        summary["raw_examples"] = ["must not be included"]
    elif refusal == "invalid_metric":
        summary["development_metrics"]["candidate-fixture"]["accuracy"] = True
    artifact = root / "runs" / run_id / "completion.json"
    artifact.write_text(json.dumps(summary), encoding="utf-8")

    attestation = refusal != "no_attestation"
    with pytest.raises(cp.PolicyError):
        cp.record_completion(run_id, str(artifact), operator_attests_development_only=attestation)


def test_completion_summary_refuses_validation_split_run(
    isolated_research_root: Path,
) -> None:
    root = isolated_research_root
    dataset, _content = _register_dataset(root, "validation-fixture-001", split="validation")
    run_id = _init_run(
        root,
        "run-validation-001",
        _experiment_manifest(
            "run-validation-001",
            dataset["dataset_id"],
            dataset_class="synthetic_validation",
            split="validation",
        ),
    )
    artifact = root / "runs" / run_id / "completion.json"
    artifact.write_text(
        json.dumps(_completion_summary(run_id, dataset["dataset_id"], dataset["content_sha256"])),
        encoding="utf-8",
    )

    with pytest.raises(cp.PolicyError, match="Only synthetic-development runs"):
        cp.record_completion(run_id, str(artifact), operator_attests_development_only=True)


def test_contract_validation_and_cli_paths_use_isolated_root(
    isolated_research_root: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = isolated_research_root
    (root / "examples").mkdir()
    content = b'{"prompt":"synthetic fixture","label":"ok"}\n'
    dataset = _dataset_manifest("contract-fixture-001", content)
    manifest_path = root / "examples" / "dataset.json"
    manifest_path.write_text(json.dumps(dataset), encoding="utf-8")

    validated = cp.validate_contract("dataset", "examples/dataset.json")
    assert validated["valid"] is True
    assert validated["contract"] == "dataset"
    assert cp.main(["validate-contract", "dataset", "examples/dataset.json"]) == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True

    with pytest.raises(cp.PolicyError, match="Unknown research contract"):
        cp.validate_contract("unknown", "examples/dataset.json")
    outside = root.parent / "outside-contract.json"
    outside.write_text("{}", encoding="utf-8")
    with pytest.raises(cp.PolicyError, match="escapes"):
        cp.validate_contract("dataset", str(outside))

    malformed = root / "examples" / "bad-dataset.json"
    malformed.write_text("{}", encoding="utf-8")
    assert cp.main(["validate-contract", "dataset", "examples/bad-dataset.json"]) == 2
    assert json.loads(capsys.readouterr().err)["error"]

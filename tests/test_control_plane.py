import json

import pytest

from solaceo_autonomous import control_plane as cp


def valid_manifest():
    return {
        "experiment_id": "unit-test-001",
        "hypothesis": "A test manifest can be validated without external data.",
        "objective": "retrieval",
        "dataset_class": "synthetic_development",
        "dataset_version": "fixture-v1",
        "split": "development",
        "baseline_id": "baseline-v0",
        "metrics": ["fixture_pass"],
        "stop_conditions": ["Stop on policy violation."],
        "created_utc": "2026-12-06T00:00:00Z",
    }


def test_accepts_synthetic_development_manifest():
    cp.validate_manifest(valid_manifest())


def test_governance_schemas_are_valid_json_and_research_only():
    for name in (
        "experiment.schema.json",
        "dataset.schema.json",
        "model-artifact.schema.json",
        "evaluation-report.schema.json",
    ):
        schema = json.loads((cp.ROOT / name).read_text(encoding="utf-8"))
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
    dataset = json.loads((cp.ROOT / "dataset.schema.json").read_text())
    artifact = json.loads((cp.ROOT / "model-artifact.schema.json").read_text())
    report = json.loads((cp.ROOT / "evaluation-report.schema.json").read_text())
    assert dataset["properties"]["contains_sensitive_data"] == {"const": False}
    assert artifact["properties"]["research_only"] == {"const": True}
    assert report["properties"]["promotion_status"] == {"const": "not_promoted"}


@pytest.mark.parametrize("dataset_class,split", [
    ("production_user_data", "development"),
    ("member_conversations", "validation"),
    ("synthetic_development", "sealed_holdout"),
    ("synthetic_validation", "development"),
])
def test_rejects_nonpermitted_data_and_splits(dataset_class, split):
    manifest = valid_manifest()
    manifest["dataset_class"] = dataset_class
    manifest["split"] = split
    with pytest.raises(cp.PolicyError):
        cp.validate_manifest(manifest)


def test_rejects_unknown_fields():
    manifest = valid_manifest()
    manifest["can_change_permissions"] = True
    with pytest.raises(cp.PolicyError):
        cp.validate_manifest(manifest)


@pytest.mark.parametrize("field,value", [
    ("dataset_class", ["synthetic_development"]),
    ("split", ["development"]),
    ("objective", ["retrieval"]),
])
def test_rejects_untyped_manifest_enums(field, value):
    manifest = valid_manifest()
    manifest[field] = value
    with pytest.raises(cp.PolicyError):
        cp.validate_manifest(manifest)


def test_rejects_invalid_timestamp():
    manifest = valid_manifest()
    manifest["created_utc"] = "yesterday"
    with pytest.raises(cp.PolicyError):
        cp.validate_manifest(manifest)


def test_path_escape_is_rejected(tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(valid_manifest()))
    with pytest.raises(cp.PolicyError):
        cp._inside_root(outside)


def test_artifact_hash_is_deterministic(workspace):
    (workspace / "hash-fixture.tmp").write_text("synthetic fixture")
    first = cp.hash_artifact("hash-fixture.tmp")
    second = cp.hash_artifact("hash-fixture.tmp")
    assert first == second
    assert len(first["sha256"]) == 64


def test_registry_hash_chain_detects_tampering(tmp_path, monkeypatch):
    registry = tmp_path / "registry.jsonl"
    monkeypatch.setattr(cp, "REGISTRY", registry)
    cp._append_registry({"event": "test", "run_id": "abc"})
    assert cp.verify_registry()["valid"] is True
    registry.write_text(registry.read_text().replace('"event":"test"', '"event":"evil"'))
    with pytest.raises(cp.PolicyError):
        cp.verify_registry()

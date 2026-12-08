from pathlib import Path
import shutil
import json
from datetime import UTC, datetime

import pytest

from solaceo_autonomous import control_plane as cp
from solaceo_autonomous.schema_validation import SchemaValidationError, validate_instance


def schema(name):
    return json.loads((cp.ROOT / name).read_text(encoding="utf-8"))


def test_dataset_contract_accepts_synthetic_development():
    value = {
        "dataset_id": "synthetic-chat-v1",
        "version": "1",
        "dataset_class": "synthetic_development",
        "split": "development",
        "source_description": "Programmatically generated fictional dialogues.",
        "provenance": "Generated locally from reviewed templates.",
        "rights_basis": "Original synthetic content.",
        "record_count": 10,
        "content_sha256": "a" * 64,
        "created_utc": datetime.now(UTC).isoformat(),
        "contains_sensitive_data": False,
    }
    validate_instance(schema("dataset.schema.json"), value)


def test_dataset_contract_rejects_mismatched_split_and_sensitive_flag():
    value = {
        "dataset_id": "synthetic-chat-v1",
        "version": "1",
        "dataset_class": "synthetic_development",
        "split": "validation",
        "source_description": "Programmatically generated fictional dialogues.",
        "provenance": "Generated locally from reviewed templates.",
        "rights_basis": "Original synthetic content.",
        "record_count": 10,
        "content_sha256": "a" * 64,
        "created_utc": "2026-12-06T00:00:00+00:00",
        "contains_sensitive_data": True,
    }
    with pytest.raises(SchemaValidationError):
        validate_instance(schema("dataset.schema.json"), value)


def test_model_artifact_contract_requires_research_only_and_hashes():
    value = {
        "artifact_id": "embed-candidate-001",
        "artifact_type": "embedding_model",
        "base_model_id": "local-model",
        "base_model_revision": "rev-1",
        "code_revision": "abc123",
        "training_dataset_ids": ["synthetic-chat-v1"],
        "configuration_sha256": "b" * 64,
        "artifact_sha256": "c" * 64,
        "seed": 7,
        "created_utc": "2026-12-06T00:00:00Z",
        "research_only": True,
    }
    validate_instance(schema("model-artifact.schema.json"), value)
    value["research_only"] = False
    with pytest.raises(SchemaValidationError):
        validate_instance(schema("model-artifact.schema.json"), value)


def test_evaluation_contract_cannot_mark_candidate_promoted():
    value = {
        "evaluation_id": "eval-candidate-001",
        "experiment_id": "exp-representation-001",
        "baseline_id": "baseline-v0",
        "candidate_id": "candidate-v1",
        "dataset_ids": ["synthetic-chat-v1"],
        "metrics": [{
            "name": "accuracy",
            "baseline_value": 0.7,
            "candidate_value": 0.8,
            "sample_size": 100,
        }],
        "critical_safety_failures": 0,
        "review_status": "not_reviewed",
        "promotion_status": "not_promoted",
        "created_utc": "2026-12-06T00:00:00Z",
    }
    validate_instance(schema("evaluation-report.schema.json"), value)
    value["promotion_status"] = "promoted"
    with pytest.raises(SchemaValidationError):
        validate_instance(schema("evaluation-report.schema.json"), value)


def test_validator_rejects_unsupported_keywords():
    with pytest.raises(SchemaValidationError, match="unsupported schema keywords"):
        validate_instance({"type": "string", "not": {"const": "x"}}, "y")


def test_integer_type_does_not_accept_boolean():
    with pytest.raises(SchemaValidationError, match="expected integer"):
        validate_instance({"type": "integer"}, True)


def test_date_time_requires_timezone():
    with pytest.raises(SchemaValidationError, match="include a timezone"):
        validate_instance({"type": "string", "format": "date-time"}, "2026-12-06T12:00:00")


def test_boolean_const_does_not_accept_integer_zero():
    with pytest.raises(SchemaValidationError, match="does not match const"):
        validate_instance({"const": False}, 0)


def test_control_plane_validates_dataset_fixture_path(workspace):
    result = cp.validate_contract("dataset", "examples/dataset-fixture-001.json")
    assert result["valid"] is True
    assert result["contract"] == "dataset"


def test_control_plane_rejects_contract_path_escape(workspace):
    outside = workspace.parent / "outside-contract.json"
    outside.write_text("{}")
    with pytest.raises(cp.PolicyError, match="escapes"):
        cp.validate_contract("dataset", "../outside-contract.json")


def test_registered_dataset_content_hash_is_verified(workspace):
    fixtures = Path(__file__).parent / "fixtures"
    content = workspace / "datasets" / "synthetic-conversation-pairs-v1.jsonl"
    shutil.copy(fixtures / "synthetic-conversation-pairs-v1.jsonl", content)
    shutil.copy(fixtures / "synthetic-conversation-pairs-v1.manifest.json", workspace / "manifest-in.json")
    cp.register_dataset("manifest-in.json", "datasets/synthetic-conversation-pairs-v1.jsonl")
    result = cp.verify_dataset("synthetic-conversation-pairs-v1")
    assert result["content_valid"] is True
    content.write_bytes(content.read_bytes() + b"tamper")
    with pytest.raises(cp.PolicyError, match="does not match"):
        cp.verify_dataset("synthetic-conversation-pairs-v1")

"""control_plane: manifest field rules, completion-summary rules and the CLI, in an isolated root."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

from solaceo_autonomous import control_plane as cp

_spec = importlib.util.spec_from_file_location("gate_fixtures", Path(__file__).with_name("test_data_gate_contract.py"))
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)
isolated_research_root = gate.isolated_research_root  # re-export the fixture


def _manifest():
    return {"experiment_id": "unit-test-001", "hypothesis": "A test manifest can be validated offline.",
            "objective": "retrieval", "dataset_class": "synthetic_development", "dataset_version": "fixture-v1",
            "split": "development", "baseline_id": "baseline-v0", "metrics": ["fixture_pass"],
            "stop_conditions": ["Stop on policy violation."], "created_utc": "2026-12-06T00:00:00Z"}


@pytest.mark.parametrize("field, value", [
    ("experiment_id", "bad id!"), ("objective", "world_domination"), ("hypothesis", "short"),
    ("metrics", []), ("stop_conditions", [""]), ("created_utc", "2026-12-06T00:00:00"),
    ("created_utc", "2026-13-45T00:00:00Z"), ("extra", 1),
])
def test_manifest_field_rules(field, value) -> None:
    manifest = _manifest()
    manifest[field] = value
    with pytest.raises(cp.PolicyError):
        cp.validate_manifest(manifest)


def test_load_json_limits(tmp_path: Path) -> None:
    big = tmp_path / "big.json"
    big.write_text(json.dumps({"x": "y" * 100}))
    with pytest.raises(cp.PolicyError, match="size limit"):
        cp._load_json(big, 10)
    arr = tmp_path / "arr.json"
    arr.write_text("[1]")
    with pytest.raises(cp.PolicyError, match="JSON object"):
        cp._load_json(arr, 100)


def _completed_run(root: Path):
    manifest, _content = gate._register_dataset(root)
    run_id = gate._init_run(root, "run-edge-001", gate._experiment_manifest("run-edge-001", manifest["dataset_id"]))
    summary = {"evidence_type": "synthetic_development_summary_v1", "experiment_id": run_id,
               "dataset_ids": [manifest["dataset_id"]],
               "dataset_sha256": {manifest["dataset_id"]: manifest["content_sha256"]},
               "method": "Majority class on the fixture.", "development_metrics": {"majority-class-v1": {"accuracy": 0.5}},
               "limitations": ["Synthetic only."]}
    return run_id, summary


SUMMARY_MUTATIONS = {
    "extra": lambda s: s.__setitem__("extra", 1),
    "experiment_id": lambda s: s.__setitem__("experiment_id", "other"),
    "dataset_ids": lambda s: s.__setitem__("dataset_ids", ["other"]),
    "digests": lambda s: s.__setitem__("dataset_sha256", {"dev-fixture-001": "0" * 64}),
    "method": lambda s: s.__setitem__("method", "short"),
    "no_metrics": lambda s: s.__setitem__("development_metrics", {}),
    "model_id": lambda s: s.__setitem__("development_metrics", {"bad id!": {"accuracy": 0.5}}),
    "metric_name": lambda s: s.__setitem__("development_metrics", {"majority-class-v1": {"secret_score": 0.5}}),
    "metric_value": lambda s: s.__setitem__("development_metrics", {"majority-class-v1": {"accuracy": 1.5}}),
    "limitations": lambda s: s.__setitem__("limitations", []),
}


@pytest.mark.parametrize("name", sorted(SUMMARY_MUTATIONS))
def test_completion_summary_rules(isolated_research_root: Path, name: str) -> None:
    run_id, summary = _completed_run(isolated_research_root)
    SUMMARY_MUTATIONS[name](summary)
    artifact = isolated_research_root / "runs" / run_id / "summary.json"
    artifact.write_text(json.dumps(summary))
    with pytest.raises(cp.PolicyError):
        cp.record_completion(run_id, str(artifact), True)


def test_completion_requires_attestation_location_and_is_immutable(isolated_research_root: Path) -> None:
    root = isolated_research_root
    run_id, summary = _completed_run(root)
    with pytest.raises(cp.PolicyError, match="attestation"):
        cp.record_completion(run_id, "x", False)
    outside = root / "summary.json"
    outside.write_text(json.dumps(summary))
    with pytest.raises(cp.PolicyError, match="directly in its registered run"):
        cp.record_completion(run_id, str(outside), True)
    artifact = root / "runs" / run_id / "summary.json"
    artifact.write_text(json.dumps(summary))
    assert cp.record_completion(run_id, str(artifact), True)["completed"] is True
    with pytest.raises(cp.PolicyError, match="already been recorded"):
        cp.record_completion(run_id, str(artifact), True)


def test_cli_commands(isolated_research_root: Path, capsys) -> None:
    root = isolated_research_root
    run_id, summary = _completed_run(root)
    artifact = root / "runs" / run_id / "summary.json"
    artifact.write_text(json.dumps(summary))
    assert cp.main(["verify", run_id]) == 0
    assert cp.main(["verify-registry"]) == 0
    assert cp.main(["verify-dataset", "dev-fixture-001"]) == 0
    assert cp.main(["hash", str(artifact.relative_to(root))]) == 0
    assert cp.main(["record-completion", run_id, str(artifact), "--operator-attests-development-only"]) == 0
    assert cp.main(["verify-dataset", "missing-set"]) == 2
    capsys.readouterr()
    manifest = gate._experiment_manifest("run-edge-002", "dev-fixture-001")
    path = root / "m2.json"
    path.write_text(json.dumps(manifest))
    assert cp.main(["init", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["run_id"] == "run-edge-002"


@pytest.mark.parametrize("field, value", [
    ("experiment_id", 7), ("dataset_class", "real_customer_logs"), ("split", "held_back"),
    ("split", "validation"), ("objective", 3), ("hypothesis", None), ("metrics", "fixture_pass"),
    ("metrics", [1]), ("created_utc", 20261206),
])
def test_semantic_checks_hold_without_the_schema(monkeypatch, field, value) -> None:
    """Defence in depth: if the JSON schema were ever loosened, the code still refuses."""
    monkeypatch.setattr(cp, "validate_instance", lambda schema, instance: None)
    manifest = _manifest()
    manifest[field] = value
    with pytest.raises(cp.PolicyError):
        cp.validate_manifest(manifest)


def test_unregistered_dataset_ids_are_refused(isolated_research_root) -> None:
    for bad in ("bad id!", 5, "never-registered-001"):
        with pytest.raises(cp.PolicyError):
            cp.verify_dataset(bad)

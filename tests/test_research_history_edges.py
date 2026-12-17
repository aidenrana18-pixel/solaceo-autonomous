"""Every refusal in research_history.verified_completed_runs, on a real isolated registry.

Each case builds a valid chain with control_plane, changes one thing, re-chains the hashes
so only the semantic check can catch it, and expects a ResearchHistoryError.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from solaceo_autonomous import control_plane as cp
from solaceo_autonomous import research_history as rh

_spec = importlib.util.spec_from_file_location("gate_fixtures", Path(__file__).with_name("test_data_gate_contract.py"))
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


@pytest.fixture
def root(tmp_path: Path, monkeypatch) -> Path:
    root = gate.isolated_research_root.__wrapped__(tmp_path, monkeypatch)
    monkeypatch.setattr(rh, "ROOT", root)
    monkeypatch.setattr(rh, "REGISTRY", root / "registry.jsonl")
    manifest, _ = gate._register_dataset(root)
    run_id = gate._init_run(root, "run-hist-001", gate._experiment_manifest("run-hist-001", manifest["dataset_id"]))
    summary = {"evidence_type": "synthetic_development_summary_v1", "experiment_id": run_id,
               "dataset_ids": [manifest["dataset_id"]],
               "dataset_sha256": {manifest["dataset_id"]: manifest["content_sha256"]},
               "method": "Majority class on the fixture.",
               "development_metrics": {"majority-class-v1": {"accuracy": 0.5}}, "limitations": ["Synthetic."]}
    artifact = root / "runs" / run_id / "summary.json"
    artifact.write_text(json.dumps(summary))
    cp.record_completion(run_id, str(artifact), True)
    return root


def _events(root: Path) -> list[dict]:
    return [json.loads(line) for line in (root / "registry.jsonl").read_text().splitlines()]


def _write_chain(root: Path, events: list[dict]) -> None:
    previous = "GENESIS"
    lines = []
    for event in events:
        event["previous_record_hash"] = previous
        event["record_hash"] = rh._canonical_hash(event)
        previous = event["record_hash"]
        lines.append(json.dumps(event, sort_keys=True))
    (root / "registry.jsonl").write_text("\n".join(lines) + "\n")


def _by(events, kind):
    return next(e for e in events if e["event"] == kind)


def _artifact(root: Path, mutate) -> None:
    events = _events(root)
    done = _by(events, "run_completed")
    path = root / done["artifact_path"]
    summary = json.loads(path.read_text())
    mutate(summary)
    path.write_text(json.dumps(summary))
    done["artifact_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    _write_chain(root, events)


def test_valid_chain_yields_one_run(root: Path) -> None:
    runs = rh.verified_completed_runs()
    assert [r["run_id"] for r in runs] == ["run-hist-001"]
    assert runs[0]["development_metrics"] == {"majority-class-v1": {"accuracy": 0.5}}


EVENT_MUTATIONS = {
    "no_created_run": lambda ev: ev.remove(_by(ev, "run_created")),
    "manifest_digest": lambda ev: _by(ev, "run_completed").__setitem__("manifest_sha256", "0" * 64),
    "artifact_fields": lambda ev: _by(ev, "run_completed").__setitem__("artifact_sha256", 5),
    "artifact_path": lambda ev: _by(ev, "run_completed").__setitem__("artifact_path", "../escape.json"),
    "artifact_digest": lambda ev: _by(ev, "run_completed").__setitem__("artifact_sha256", "0" * 64),
    "no_dataset_ids": lambda ev: _by(ev, "run_created")["manifest"].__setitem__("dataset_ids", []),
    "unregistered": lambda ev: ev.remove(_by(ev, "dataset_registered")),
    "non_dev_data": lambda ev: _by(ev, "dataset_registered")["manifest"].__setitem__("split", "validation"),
    "no_content": lambda ev: _by(ev, "dataset_registered").__setitem__("content_sha256", None),
    "content_digest": lambda ev: _by(ev, "dataset_registered").__setitem__("content_sha256", "0" * 64),
    "sensitive": lambda ev: _by(ev, "dataset_registered")["manifest"].__setitem__("contains_sensitive_data", True),
}


@pytest.mark.parametrize("name", sorted(EVENT_MUTATIONS))
def test_event_refusals(root: Path, name: str) -> None:
    events = _events(root)
    EVENT_MUTATIONS[name](events)
    _write_chain(root, events)
    with pytest.raises(rh.ResearchHistoryError):
        rh.verified_completed_runs()


ARTIFACT_MUTATIONS = {
    "fields": lambda s: s.__setitem__("extra", 1),
    "identity": lambda s: s.__setitem__("experiment_id", "other"),
    "inventory": lambda s: s.__setitem__("dataset_ids", ["other"]),
    "digests": lambda s: s.__setitem__("dataset_sha256", {}),
    "metrics": lambda s: s.__setitem__("development_metrics", {}),
    "entry": lambda s: s.__setitem__("development_metrics", {"m": {}}),
    "allowlist": lambda s: s.__setitem__("development_metrics", {"m": {"secret": 0.1}}),
    "value": lambda s: s.__setitem__("development_metrics", {"m": {"accuracy": True}}),
    "limitations": lambda s: s.__setitem__("limitations", [""]),
}


@pytest.mark.parametrize("name", sorted(ARTIFACT_MUTATIONS))
def test_artifact_refusals(root: Path, name: str) -> None:
    _artifact(root, ARTIFACT_MUTATIONS[name])
    with pytest.raises(rh.ResearchHistoryError):
        rh.verified_completed_runs()


def test_chain_level_refusals_and_cli(root: Path, capsys) -> None:
    registry = root / "registry.jsonl"
    good = registry.read_text()
    registry.write_text(good + "not json\n")
    with pytest.raises(rh.ResearchHistoryError, match="malformed"):
        rh.verified_completed_runs()
    events = _events_text(good)
    events[1]["previous_record_hash"] = "x"
    registry.write_text("\n".join(json.dumps(e) for e in events) + "\n")
    with pytest.raises(rh.ResearchHistoryError, match="chain mismatch"):
        rh.verified_completed_runs()
    events = _events_text(good)
    events[0]["record_hash"] = "x"
    registry.write_text("\n".join(json.dumps(e) for e in events) + "\n")
    with pytest.raises(rh.ResearchHistoryError, match="record hash"):
        rh.verified_completed_runs()
    assert rh.main() == 2 and "blocked" in capsys.readouterr().out
    registry.write_text(good)
    assert rh.main() == 0


def _events_text(text: str) -> list[dict]:
    return [json.loads(line) for line in text.splitlines()]


def test_non_development_runs_are_skipped(root: Path) -> None:
    events = _events(root)
    _by(events, "run_created")["manifest"]["split"] = "validation"
    _write_chain(root, events)
    assert rh.verified_completed_runs() == []


def test_artifact_must_be_json_inside_root(root: Path) -> None:
    _artifact(root, lambda s: None)
    events = _events(root)
    done = _by(events, "run_completed")
    path = root / done["artifact_path"]
    path.write_text("{not json")
    done["artifact_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    _write_chain(root, events)
    with pytest.raises(rh.ResearchHistoryError, match="not valid JSON"):
        rh.verified_completed_runs()
    link = path.parent / "link.json"
    link.symlink_to(path)
    with pytest.raises(rh.ResearchHistoryError, match="symlinks"):
        rh._safe_relative_file(str(link.relative_to(root)))

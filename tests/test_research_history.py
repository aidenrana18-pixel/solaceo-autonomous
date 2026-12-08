from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from solaceo_autonomous import research_history as history


def _event(payload: dict, previous: str) -> dict:
    value = {**payload, "previous_record_hash": previous}
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    value["record_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return value


def test_missing_registry_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(history, "REGISTRY", tmp_path / "registry.jsonl")
    with pytest.raises(history.ResearchHistoryError):
        history.verified_completed_runs()


def test_registry_chain_tampering_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    registry = tmp_path / "registry.jsonl"
    monkeypatch.setattr(history, "REGISTRY", registry)
    event = _event({"event": "noop"}, "GENESIS")
    event["event"] = "tampered"
    registry.write_text(json.dumps(event) + "\n", encoding="utf-8")
    with pytest.raises(history.ResearchHistoryError, match="hash mismatch"):
        history.verified_completed_runs()


def test_completed_run_without_artifact_digest_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    registry = tmp_path / "registry.jsonl"
    monkeypatch.setattr(history, "REGISTRY", registry)
    first = _event({"event": "run_created", "run_id": "run-001", "manifest": {"dataset_class": "synthetic_development", "split": "development"}}, "GENESIS")
    second = _event({"event": "run_completed", "run_id": "run-001"}, first["record_hash"])
    registry.write_text("\n".join(json.dumps(x) for x in (first, second)) + "\n", encoding="utf-8")
    with pytest.raises(history.ResearchHistoryError, match="artifact digest"):
        history.verified_completed_runs()


def test_path_traversal_is_rejected() -> None:
    with pytest.raises(history.ResearchHistoryError, match="safe relative"):
        history._safe_relative_file("../outside.json")

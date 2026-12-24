"""Facts Solaceo saves about itself carry their source's date, and re-reading a source adds nothing."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from solaceo_autonomous import grounded_memory as gm
from solaceo_autonomous import research_history


def entries(path):
    return {e["topic_key"]: e for e in gm._load_entries(path) if e["status"] != "superseded"}


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "docs").mkdir()
    (tmp_path / "src" / "solaceo_autonomous" / "runs").mkdir(parents=True)
    runs = []
    monkeypatch.setattr(research_history, "verified_completed_runs", lambda: runs)

    def add(run_id, accuracy):
        runs.append({"run_id": run_id, "dataset_ids": ["dev-a"], "development_metrics": {"m": {"accuracy": accuracy}}})

    def sync():
        return gm.sync_downstream_failure_memories(repo_root=tmp_path, memory_path=tmp_path / "m.jsonl")["newly_recorded"]

    return tmp_path, add, sync


def test_a_regression_is_dated_recorded_once_and_ends_on_recovery(repo):
    root, add, sync = repo
    topic = "downstream/regression-dev-a"
    for run in (("a-20261201T000000", 0.9), ("b-20261202T000000", 0.7), ("c-20261203T000000", 0.6)):
        add(*run)
    assert [sync(), sync()] == [1, 0]
    entry = entries(root / "m.jsonl")[topic]
    assert "latest=0.6000 vs best=0.9000" in entry["claim"]
    assert entry["observed_utc"] == "2026-12-03T00:00:00+00:00"
    add("d-20261204T000000", 0.95)
    assert [sync(), sync()] == [1, 0]
    entry = entries(root / "m.jsonl")[topic]
    assert entry["kind"] == "fact" and "recovered" in entry["claim"]


def test_a_dataset_that_already_recovered_is_not_mentioned(repo):
    root, add, sync = repo
    add("a-20261201T000000", 0.9)
    add("b-20261202T000000", 0.7)
    add("c", 0.92)
    assert sync() == 0 and entries(root / "m.jsonl") == {}


def test_scorecard_claims_use_the_measured_date_when_it_is_usable(repo):
    root, _, sync = repo
    ahead = (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()
    text = "x" * 179 + " cut here"  # the 180th character is a space
    (root / "docs" / "scorecard.json").write_text(json.dumps({"categories": [
        {"id": "a", "score": 4, "today": text, "measured_utc": "2026-12-13"},
        {"id": "b", "score": 4, "today": "ahead of UTC", "measured_utc": ahead},
        {"id": "c", "score": 4, "today": "no date"}]}))
    assert [sync(), sync()] == [3, 0]
    found = entries(root / "m.jsonl")
    assert found["downstream/scorecard-a"]["observed_utc"] == "2026-12-13T00:00:00+00:00"
    assert "observed_utc" not in found["downstream/scorecard-b"] and "observed_utc" not in found["downstream/scorecard-c"]


def test_the_newest_benchmark_report_wins_over_file_name_order(tmp_path, monkeypatch):
    results = tmp_path / "benchmarks" / "results"
    results.mkdir(parents=True)

    def report(name, made, k):
        (results / name).write_text(json.dumps({"reports": {"agent": {
            "agent_id": "agent", "created_utc": made, "overall": {"k": k, "n": 8, "rate": k / 8}}}}))

    monkeypatch.setattr(gm, "_validate_development_report",
                        lambda *a, **k: {"suite_id": "dev", "evaluator_sha256": "0" * 64})
    report("a_final.json", "2026-12-16T00:00:00Z", 7)
    report("b_first.json", "2026-12-15T00:00:00Z", 3)
    path = tmp_path / "m.jsonl"
    counts = [gm.sync_repository_memory(repo_root=tmp_path, memory_path=path)["newly_recorded"] for _ in range(3)]
    entry = entries(path)["benchmark/dev/agent"]
    assert counts == [1, 0, 0] and "scored 7/8" in entry["claim"]
    assert entry["observed_utc"] == "2026-12-16T00:00:00+00:00"

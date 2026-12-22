import json
from datetime import datetime, timezone

from solaceo_autonomous import neural_status as ns


def test_real_registry_gives_every_region_a_bounded_percentage():
    status = ns.build_status(now=datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc))
    assert status["registry"]["intact"] is True
    assert [r["id"] for r in status["regions"]] == [r[0] for r in ns.REGIONS]
    for region in status["regions"]:
        assert region["percent"] is None or 0 <= region["percent"] <= 100
    assert 0 <= status["overall_percent"] <= 100
    text = json.dumps(status)
    assert "GEMINI" not in text and "api_key" not in text.lower()


def test_loop_activity_fades_when_idle():
    later = ns.build_status(now=datetime(2027, 1, 30, tzinfo=timezone.utc))
    loop = next(r for r in later["regions"] if r["id"] == "loop")
    assert loop["percent"] == 0


def test_gate_table_is_parsed(tmp_path):
    doc = tmp_path / "gates.md"
    doc.write_text(
        "# Gates\n\n## Current standing\n\n| Gate | Candidate | Status |\n|---|---|---|\n"
        "| G1 recall | x | **Pass** |\n| G2 false alarms | x | **Fail** |\n| G3 regressions | x | Pass by design |\n"
        "| G4 labels | x | **Partial** |\n| G5 robustness | x | **Not started** |\n| G6 operational | x | Partial |\n"
        "| G7–G8 | Not started | — |\n", encoding="utf-8")
    standing = ns.gate_standing(doc)
    assert standing == {"G1": "pass", "G2": "fail", "G3": "pass", "G4": "partial",
                        "G5": "not_started", "G6": "partial", "G7": "not_started", "G8": "not_started"}


def test_tampered_registry_is_reported_and_bad_artifacts_are_skipped(tmp_path):
    (tmp_path / "runs" / "r-001").mkdir(parents=True)
    (tmp_path / "runs" / "r-001" / "summary.json").write_text("{}", encoding="utf-8")
    event = {"event": "run_completed", "run_id": "r-001", "previous_record_hash": "GENESIS",
             "record_hash": "0" * 64, "artifact_path": "runs/r-001/summary.json",
             "artifact_sha256": "f" * 64, "recorded_utc": "2026-12-09T00:00:00+00:00"}
    (tmp_path / "registry.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
    events, intact = ns.load_registry(tmp_path)
    assert not intact
    assert ns.completed_runs(tmp_path, events) == []
    status = ns.build_status(tmp_path, gates_doc=tmp_path / "missing.md")
    assert status["registry"]["intact"] is False
    assert all(r["percent"] in (None, 0.0) for r in status["regions"])


def test_intent_ignores_the_loop_dataset_variable(monkeypatch):
    monkeypatch.setenv("SOLACEO_DATASET", "solaceo-challenge-v9")
    intent = next(r for r in ns.build_status()["regions"] if r["id"] == "intent")
    assert intent["percent"] is not None and "contrastive-dev" in intent["detail"]


def test_reply_track_regions_prefer_held_back_over_practice():
    from datetime import datetime, timezone
    t = lambda h: datetime(2026, 12, 9, h, tzinfo=timezone.utc)
    runs = [
        {"run_id": "p", "recorded": t(1), "datasets": ["solaceo-memory-dev-v1"], "metrics": {"m": {"accuracy": 0.6}}, "method": ""},
        {"run_id": "h", "recorded": t(0), "datasets": ["solaceo-memory-v1"], "metrics": {"m": {"accuracy": 0.4}}, "method": ""},
    ]
    region = ns.reply_track_region(runs, "memory")
    assert region["percent"] == 40.0 and "held-back" in region["detail"]
    assert ns.reply_track_region(runs[:1], "memory")["percent"] == 60.0
    assert ns.reply_track_region(runs, "personality") is None


def test_new_regions_have_a_place_on_the_brain():
    layout = (ns.REPO_ROOT / "site" / "neural" / "brain.js").read_text()
    for rid, *_ in ns.REGIONS:
        assert f"  {rid}: {{ pos:" in layout


def test_lab_runs_are_newest_first_and_hold_aggregates_only():
    runs = ns.build_status()["lab_runs"]
    assert runs and [r["created"] for r in runs] == sorted((r["created"] for r in runs), reverse=True)
    allowed = {"split", "version", "created", "cases", "turns", "groups", "failures", "flags", "calls",
               "peak_mb", "memory", "p50", "p95", "cpu", "elapsed"}  # the page is public
    for r in runs:
        assert set(r) == allowed
        assert all(set(f) == {"id", "group", "reason"} for f in r["failures"])

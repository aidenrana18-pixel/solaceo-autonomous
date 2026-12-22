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


def _lab(created, **extra):
    return {"split": "development", "version": 1, "created": created, "cases": 2, "turns": 4, "calls": 4,
            "groups": {"grief": {"cases": 2, "failed": 1, "turns": 4}}, "flags": {"already_tried": 1},
            "failures": [{"id": "grief-0001", "group": "grief", "reason": "note mismatch"}],
            "peak_mb": 31.5, "memory": [31.5], "p50": 1.3, "p95": 1.4, "cpu": 1.0, "elapsed": 1.1, **extra}


def test_new_lab_report_joins_the_published_ones_without_free_text(tmp_path):
    old = _lab("2026-12-21T00:00:00+00:00")
    leaky = _lab("2026-12-22T00:00:00+00:00", transcript="private words",
                 failures=[{"id": "grief-0001", "group": "grief", "reason": "said: 'private words'"}])
    (tmp_path / "previous.json").write_text(json.dumps({"lab_runs": [old]}))
    (tmp_path / "development-1.json").write_text(json.dumps(leaky))
    out = tmp_path / "out.json"
    assert ns.main(["--previous", str(tmp_path / "previous.json"), "--lab", str(tmp_path), "--out", str(out)]) == 0
    runs = json.loads(out.read_text())["lab_runs"]
    assert [r["created"][:10] for r in runs] == ["2026-12-22", "2026-12-21"]
    assert runs[1] == old and "private" not in out.read_text()
    assert runs[0]["failures"][0]["reason"] == "other"


def test_lab_history_keeps_the_last_20_per_split():
    runs = [_lab(f"2026-12-{d:02d}T00:00:00+00:00") for d in range(1, 26)]
    kept = ns.merge_lab_runs(runs[-1:], runs)
    assert len(kept) == 20 and kept[0]["created"].startswith("2026-12-25")

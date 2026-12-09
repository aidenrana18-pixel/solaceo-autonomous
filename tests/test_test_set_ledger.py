import json

from solaceo_autonomous import test_set_ledger


def _write_registry(root, events):
    import hashlib
    prev, lines = "GENESIS", []
    for e in events:
        e = {**e, "previous_record_hash": prev}
        e["record_hash"] = hashlib.sha256(json.dumps(e, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        prev = e["record_hash"]
        lines.append(json.dumps(e))
    (root / "registry.jsonl").write_text("\n".join(lines) + "\n")


def _run(root, run_id, dataset, model):
    import hashlib
    path = root / "runs" / run_id / "summary.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"dataset_ids": [dataset], "development_metrics": {model: {"accuracy": 1.0}}, "method": ""}))
    return {"event": "run_completed", "run_id": run_id, "recorded_utc": "2026-12-09T00:00:00Z",
            "artifact_path": f"runs/{run_id}/summary.json", "artifact_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def test_statuses(tmp_path):
    reg = lambda d: {"event": "dataset_registered", "dataset_id": d, "recorded_utc": "2026-12-09T00:00:00Z"}  # noqa: E731
    _write_registry(tmp_path, [
        reg("solaceo-challenge-v20"), reg("solaceo-challenge-v21"), reg("solaceo-challenge-v21-r1"),
        reg("solaceo-challenge-v22"), reg("solaceo-challenge-v23"), reg("solaceo-calibration-v9"),
        _run(tmp_path, "a", "solaceo-challenge-v21", "model-a"),
        _run(tmp_path, "b", "solaceo-challenge-v22", "model-a"),
        _run(tmp_path, "c", "solaceo-challenge-v22", "model-b"),
    ])
    rows = {r["dataset_id"]: r["status"] for r in
            test_set_ledger.ledger(tmp_path, exposed={"solaceo-challenge-v23": "read to design"})}
    assert rows == {"solaceo-challenge-v20": "sealed", "solaceo-challenge-v21": "fresh",
                    "solaceo-challenge-v21-r1": "fresh", "solaceo-challenge-v22": "used for selection",
                    "solaceo-challenge-v23": "exposed", "solaceo-calibration-v9": "development"}
    text = test_set_ledger.as_markdown(test_set_ledger.ledger(tmp_path, exposed={}))
    assert "fresh G1 evidence: solaceo-challenge-v20, solaceo-challenge-v21, solaceo-challenge-v21-r1, solaceo-challenge-v23" in text

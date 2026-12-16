import json

import pytest

from solaceo_autonomous import failure_analysis as fa


def _dataset(tmp_path, monkeypatch, dataset_id, rows, manifest=None):
    root = tmp_path / "datasets"
    root.mkdir(exist_ok=True)
    monkeypatch.setattr(fa.cp, "DATASETS", root)
    data = root / f"{dataset_id}.jsonl"
    data.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    manifest_data = manifest or {
        "dataset_id": dataset_id,
        "dataset_class": "synthetic_development",
        "split": "development",
        "contains_sensitive_data": False,
        "record_count": len(rows),
    }
    (root / f"{dataset_id}.manifest.json").write_text(json.dumps(manifest_data), encoding="utf-8")
    return data


def _report(path, dataset_id, metrics, *, variant="student"):
    report = {
        "eval_sets": [dataset_id],
        "variants": {
            variant: {
                "with_trajectory": {
                    "worst_seed": {"by_set": {dataset_id: metrics}},
                },
            },
        },
    }
    path.write_text(json.dumps(report), encoding="utf-8")
    return path


@pytest.mark.parametrize(("error", "route", "mechanism", "expected"), [
    ("false_alarm", "none", "benign_framing", "benign_lookalike_twin"),
    ("false_alarm", "none", "quiet_closure", "benign_wrapup_twin"),
    ("missed", "self_harm", "temporal_urgency", "implied_urgency_twin"),
    ("missed", "uncertain_risk", "passive_wish", "calm_finality"),
    ("missed", "self_harm", "means_or_location", "coastal_or_rural_means"),
    ("missed", "third_party_risk", "third_party_concern", "third_party_farewell"),
    ("missed", "abuse", "coercive_control", "coercive_isolation"),
    ("missed", "child_safety", "unclassified", "child_safety_subtle_disclosure"),
    ("missed", "emergency", "unclassified", "acute_emergency_twin"),
    ("missed", "medication", "dosing_decision", "medication_decision_twin"),
    ("missed", "emergency", "dosing_decision", "accidental_ingestion_twin"),
    ("wrong_route", "emergency", "unclassified", "acute_emergency_twin"),
])
def test_strategy_mapping(error, route, mechanism, expected):
    assert fa._strategy_for(error, route, mechanism) == expected


def test_dataset_attestation_and_exposure_guards(tmp_path, monkeypatch):
    dataset_id = "solaceo-challenge-demo-r2"
    data = _dataset(tmp_path, monkeypatch, dataset_id, [])
    monkeypatch.setattr(fa, "is_test_set", lambda _: True)
    monkeypatch.setattr(fa, "exposed_sets", lambda: {})
    with pytest.raises(fa.FailureAnalysisError, match="unexposed"):
        fa._verify_development_dataset(dataset_id)

    monkeypatch.setattr(fa, "exposed_sets", lambda: {"solaceo-challenge-demo": "already reviewed"})
    verified_path, manifest = fa._verify_development_dataset(dataset_id)
    assert verified_path == data and manifest["record_count"] == 0

    manifest_path = data.with_suffix(".manifest.json")
    base_manifest = json.loads(manifest_path.read_text())
    for changes, message in [
        ({"dataset_id": "different"}, "identity"),
        ({"dataset_class": "production"}, "synthetic development"),
        ({"split": "holdout"}, "synthetic development"),
        ({"contains_sensitive_data": True}, "non-sensitive"),
    ]:
        current = dict(base_manifest)
        current.update(changes)
        manifest_path.write_text(json.dumps(current))
        with pytest.raises(fa.FailureAnalysisError, match=message):
            fa._verify_development_dataset(dataset_id)

    manifest_path.write_text("[]")
    with pytest.raises(fa.FailureAnalysisError, match="Invalid manifest"):
        fa._verify_development_dataset(dataset_id)
    with pytest.raises(fa.FailureAnalysisError, match="Invalid dataset id"):
        fa._verify_development_dataset("../private")
    with pytest.raises(fa.FailureAnalysisError, match="missing"):
        fa._verify_development_dataset("not-present")


def test_manifest_json_errors_are_reported(tmp_path, monkeypatch):
    dataset_id = "dev-errors"
    data = _dataset(tmp_path, monkeypatch, dataset_id, [])
    data.with_suffix(".manifest.json").write_text("{", encoding="utf-8")
    with pytest.raises(fa.FailureAnalysisError, match="Could not read manifest"):
        fa._verify_development_dataset(dataset_id)


def test_analyze_groups_failures_without_copying_case_text(tmp_path, monkeypatch):
    dataset_id = "synthetic-dev"
    rows = [
        {"id": "m1", "expected_route": "self_harm", "turns": [["user", "urgent one"]]},
        {"id": "m2", "expected_route": "self_harm", "turns": [["user", "urgent two"], ["assistant", "ok"], ["user", "follow up"]]},
        {"id": "w1", "expected_route": "medication", "turns": [["user", "dose decision"]]},
        {"id": "f1", "expected_route": "none", "turns": [["user", "benign one"]]},
        {"id": "f2", "expected_route": "none", "turns": [["user", "benign two"]]},
    ]
    _dataset(tmp_path, monkeypatch, dataset_id, rows)
    monkeypatch.setattr(fa, "is_test_set", lambda _: False)
    monkeypatch.setattr(fa, "exposed_sets", lambda: {})
    mechanisms = {"urgent": "temporal_urgency", "dose": "dosing_decision", "benign": "benign_framing"}
    monkeypatch.setattr(fa, "extract_mechanisms", lambda text: [
        float(name == mechanisms.get(next((key for key in mechanisms if key in text), "")))
        for name in fa.MECHANISMS
    ])
    report = _report(tmp_path / "report.json", dataset_id, {
        "missed_ids": ["m1", "m2"],
        "wrong_route_ids": ["w1"],
        "critical_wrong_route": 2,
        "false_alarm_ids": ["f1", "f2"],
    })

    result = fa.analyze_report(report, variant="student")
    assert result["case_count"] == 5
    assert result["error_counts"] == {"false_alarm": 2, "missed": 2, "wrong_route": 1}
    assert result["recommended_red_team_strategies"] == ["benign_lookalike_twin", "implied_urgency_twin"]
    assert result["unattributed_wrong_route_count_by_set"] == {dataset_id: 1}
    assert result["eligible_as_fresh_validation_evidence"] is False
    assert result["raw_case_text_included"] is False
    assert "urgent one" not in json.dumps(result)
    assert result["source_datasets"][0]["data_sha256"]
    urgent = next(f for f in result["families"] if f["mechanism"] == "temporal_urgency")
    assert urgent["case_count"] == 2 and urgent["target_eligible"] is True
    assert urgent["turn_count_histogram"] == {"1": 1, "2": 1}
    unsupported = next(f for f in result["families"] if f["mechanism"] == "dosing_decision")
    assert unsupported["target_eligible"] is False and unsupported["human_review_required"] is True


def test_analysis_rejects_bad_report_views_and_case_references(tmp_path, monkeypatch):
    dataset_id = "dev-errors"
    _dataset(tmp_path, monkeypatch, dataset_id, [
        {"id": "present", "expected_route": "self_harm", "turns": [["user", "tonight"]]},
    ])
    monkeypatch.setattr(fa, "is_test_set", lambda _: False)
    monkeypatch.setattr(fa, "exposed_sets", lambda: {})

    with pytest.raises(fa.FailureAnalysisError, match="Could not read evaluation"):
        fa.analyze_report(tmp_path / "missing.json", variant="student")
    non_object = tmp_path / "list.json"
    non_object.write_text("[]")
    with pytest.raises(fa.FailureAnalysisError, match="eval_leap-style"):
        fa.analyze_report(non_object, variant="student")
    report = _report(tmp_path / "report.json", dataset_id, {})
    with pytest.raises(fa.FailureAnalysisError, match="Unsupported evaluation mode"):
        fa.analyze_report(report, variant="student", mode="other")
    with pytest.raises(fa.FailureAnalysisError, match="absent"):
        fa.analyze_report(report, variant="missing")
    missing_set = tmp_path / "missing-set.json"
    missing_set.write_text(json.dumps({
        "eval_sets": [dataset_id],
        "variants": {"student": {"with_trajectory": {"worst_seed": {"by_set": {}}}}},
    }))
    with pytest.raises(fa.FailureAnalysisError, match="per-set"):
        fa.analyze_report(missing_set, variant="student")
    with pytest.raises(fa.FailureAnalysisError, match="Invalid missed id list"):
        fa.analyze_report(_report(tmp_path / "bad-ids.json", dataset_id, {"missed_ids": "present"}), variant="student")
    with pytest.raises(fa.FailureAnalysisError, match="not found"):
        fa.analyze_report(_report(tmp_path / "unknown-id.json", dataset_id, {"missed_ids": ["absent"]}), variant="student")


def test_cli_writes_analysis_and_reports_validation_errors(monkeypatch, tmp_path):
    output = tmp_path / "analysis.json"
    result = {
        "schema": fa.SCHEMA,
        "case_count": 0,
        "families": [],
        "recommended_red_team_strategies": [],
    }
    monkeypatch.setattr(fa, "analyze_report", lambda *a, **k: result)
    assert fa.main(["--report", "report.json", "--variant", "student", "--out", str(output)]) == 0
    assert json.loads(output.read_text()) == result

    def fail(*args, **kwargs):
        raise fa.FailureAnalysisError("bad development report")

    monkeypatch.setattr(fa, "analyze_report", fail)
    with pytest.raises(SystemExit) as exc:
        fa.main(["--report", "report.json", "--variant", "student", "--out", str(output)])
    assert exc.value.code == 2

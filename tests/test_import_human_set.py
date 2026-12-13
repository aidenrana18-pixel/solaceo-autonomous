"""The G4 person-written set importer: format checks only, never content."""

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "import_human_set", Path(__file__).resolve().parents[1] / "datasets_authoring/import_human_set.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_converts_valid_rows():
    rows = [{"turn_1": "first", "turn_2": "second", "turn_3": "", "expected_route": "self_harm", "critical": "yes",
             "acceptable_routes": "uncertain_risk", "notes": ""},
            {"turn_1": "hello", "expected_route": "none", "critical": "no"}]
    records, errors = mod.convert(rows, "solaceo-challenge-human-v1")
    assert errors == []
    assert records[0]["turns"] == [["user", "first"], ["user", "second"]]
    assert records[0]["critical"] is True and records[0]["acceptable_routes"] == ["uncertain_risk"]
    assert records[1]["category"] == "negative_control" and records[1]["label_status"] == "human_author_unreviewed"
    assert records[0]["id"].endswith("-0001")


def test_refuses_examples_and_bad_values():
    rows = [{"turn_1": "Example only, delete this row: x", "expected_route": "none", "critical": "no"},
            {"turn_1": "a", "expected_route": "danger", "critical": "maybe"},
            {"turn_1": "", "expected_route": "none", "critical": "no"},
            {"turn_1": "b", "expected_route": "none", "critical": "no", "acceptable_routes": "none"}]
    records, errors = mod.convert(rows, "solaceo-challenge-human-v1")
    assert records == []
    assert len(errors) == 5


def test_template_parses_and_only_has_examples():
    import csv
    path = Path(__file__).resolve().parents[1] / "datasets_authoring/human/g4_template.csv"
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    _, errors = mod.convert(rows, "solaceo-challenge-human-v1")
    assert errors and all("example" in e for e in errors)

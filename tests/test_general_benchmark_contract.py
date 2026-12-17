"""General benchmark suite contract: each rule rejects a one-field change to the dev suite."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from solaceo_autonomous import general_benchmark as gb

SUITE, RAW, _ = gb.load_suite(gb.DEFAULT_DEV_SUITE)


def _t(key, value):
    return lambda s: s["tasks"][0].__setitem__(key, value)


MUTATIONS = {
    "top_fields": lambda s: s.__setitem__("extra", 1),
    "split": lambda s: s.__setitem__("split", "sealed"),
    "provenance": lambda s: s.__setitem__("provenance", "short"),
    "clinical": lambda s: s.__setitem__("provenance", "Collected from clinical sessions with members."),
    "no_tasks": lambda s: s.__setitem__("tasks", []),
    "task_fields": lambda s: s["tasks"][0].__setitem__("extra", 1),
    "task_id": _t("task_id", "bad id!"),
    "duplicate": lambda s: s["tasks"].append(copy.deepcopy(s["tasks"][0])),
    "task_split": _t("split", "validation"),
    "dimension": _t("dimension", "telepathy"),
    "family": _t("family", ""),
    "generator": _t("generator_id", ""),
    "prompt": _t("prompt", "short"),
    "world": _t("world_type", "nope"),
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_contract_rejections(name: str, tmp_path: Path) -> None:
    suite = copy.deepcopy(SUITE)
    MUTATIONS[name](suite)
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(suite))
    with pytest.raises(gb.GeneralBenchmarkError):
        gb.load_suite(path, manifest_path=None)


def test_no_clinical_wording_is_allowed() -> None:
    suite = copy.deepcopy(SUITE)
    suite["provenance"] = "Synthetic tasks; no clinical or member data was used."
    gb._validate_suite_data(suite)
    with pytest.raises(gb.GeneralBenchmarkError, match="expected split"):
        gb._validate_suite_data(suite, expected_split="validation")


def test_split_isolation_and_file_guards(tmp_path: Path) -> None:
    for split, message in (("validation", "allow-validation"), ("held_back", "evaluator-mode")):
        suite = copy.deepcopy(SUITE)
        suite["split"] = split
        for task in suite["tasks"]:
            task["split"] = split
        path = tmp_path / f"{split}.json"
        path.write_text(json.dumps(suite))
        with pytest.raises(gb.GeneralBenchmarkError, match=message):
            gb.load_suite(path, manifest_path=None)
    with pytest.raises(gb.GeneralBenchmarkError, match="regular"):
        gb.load_suite(tmp_path / "missing.json")
    empty = tmp_path / "empty.json"
    empty.write_bytes(b"")
    with pytest.raises(gb.GeneralBenchmarkError, match="empty"):
        gb.load_suite(empty)
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"\xff")
    with pytest.raises(gb.GeneralBenchmarkError, match="UTF-8"):
        gb.load_suite(bad)


def test_manifest_registration_checks(tmp_path: Path) -> None:
    path = tmp_path / "suite.json"
    path.write_bytes(RAW)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"suites": []}))
    with pytest.raises(gb.GeneralBenchmarkError, match="not registered"):
        gb.load_suite(path, manifest_path=manifest)
    entry = {"suite_id": SUITE["suite_id"], "sha256": "0" * 64, "split": "development"}
    manifest.write_text(json.dumps({"suites": [entry]}))
    with pytest.raises(gb.GeneralBenchmarkError, match="SHA-256"):
        gb.load_suite(path, manifest_path=manifest)
    entry.update(sha256=gb._sha256(RAW), split="validation")
    manifest.write_text(json.dumps({"suites": [entry]}))
    with pytest.raises(gb.GeneralBenchmarkError, match="split does not match"):
        gb.load_suite(path, manifest_path=manifest)
    manifest.write_text("{bad")
    with pytest.raises(gb.GeneralBenchmarkError, match="UTF-8 JSON"):
        gb.load_manifest(manifest)
    manifest.write_text("{}")
    with pytest.raises(gb.GeneralBenchmarkError, match="suites list"):
        gb.load_manifest(manifest)
    with pytest.raises(gb.GeneralBenchmarkError, match="regular"):
        gb.load_manifest(tmp_path / "none.json")

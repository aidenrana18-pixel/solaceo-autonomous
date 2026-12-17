"""Small modules: research feed refusals before signature checks, and CLI paths with temp outputs."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from solaceo_autonomous import challenge_intake, read_only_research_feed as feed, research_planner, test_set_ledger


def _files(tmp_path: Path, record, sig_len: int = 64):
    rec, sig, key = tmp_path / "r.json", tmp_path / "r.sig", tmp_path / "k.pem"
    rec.write_text(record if isinstance(record, str) else json.dumps(record))
    sig.write_bytes(b"x" * sig_len)
    key.write_text("key")
    return rec, sig, key


GOOD = {"evidence_state": "independently_verified", "promotion_status": "not_promoted", "record_id": "rec-001",
        "experiment_id": "exp-001", "dataset_id": "set-001", "summary": "ok", "artifact_sha256": "a" * 64,
        "evaluation_sha256": "b" * 64, "verifier_id": "someone-else"}


@pytest.mark.parametrize("over, message", [
    ({"evidence_state": "pending"}, "independently_verified or rejected"),
    ({"promotion_status": "promoted"}, "promoted"),
    ({"summary": " "}, "missing required field"),
    ({"record_id": "bad id!"}, "invalid record identity"),
    ({"artifact_sha256": "x"}, "artifact SHA-256"),
    ({"evaluation_sha256": "x"}, "evaluation SHA-256"),
    ({}, "untrusted verifier"),
])
def test_feed_refusals(tmp_path: Path, over, message) -> None:
    with pytest.raises(feed.ResearchFeedError, match=message):
        feed.verify_and_project(*_files(tmp_path, {**GOOD, **over}))


def test_feed_file_guards(tmp_path: Path) -> None:
    with pytest.raises(feed.ResearchFeedError, match="regular non-symlink"):
        feed.verify_and_project(tmp_path / "a", tmp_path / "b", tmp_path / "c")
    with pytest.raises(feed.ResearchFeedError, match="64 bytes"):
        feed.verify_and_project(*_files(tmp_path, GOOD, sig_len=10))
    with pytest.raises(feed.ResearchFeedError, match="invalid signed record JSON"):
        feed.verify_and_project(*_files(tmp_path, "{bad"))


def test_research_planner_cli_reports_bad_input(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        research_planner.main([str(tmp_path / "missing.json")])


def test_challenge_intake_cli_without_a_folder(tmp_path: Path, capsys) -> None:
    assert challenge_intake.main(["--auto-dir", str(tmp_path / "none")]) == 0
    assert json.loads(capsys.readouterr().out) == {"registered": []}


def test_ledger_cli_writes_markdown(tmp_path: Path, capsys) -> None:
    out = tmp_path / "ledger.md"
    assert test_set_ledger.main(["--write", str(out)]) == 0
    assert out.read_text() == capsys.readouterr().out.rstrip("\n") + "\n"

"""Discovery: input guards, registry reading and the ideas/challenge/digest CLI (model stubbed)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from solaceo_autonomous import continuous, cycle, discovery as dc, research_history
from solaceo_autonomous import planner_provider
from solaceo_autonomous.research_planner import PlannerError


def test_ask_rejects_non_json() -> None:
    class Model:
        def complete_json_text(self, *a, **k):
            return "not json"
    with pytest.raises(PlannerError, match="valid JSON"):
        dc._ask(Model(), "p", {}, 10, 0.1)


def test_leaderboard_skips_non_numeric_accuracy() -> None:
    runs = [{"run_id": "r", "dataset_ids": ["d"], "development_metrics": {
        "m1": {"accuracy": "n/a"}, "m2": {"accuracy": 0.5}}}]
    assert [e["model_id"] for e in dc.leaderboard(runs)["d"]] == ["m2"]


def test_catalogues_and_messages_skip_unreadable_rows(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(dc.cp, "DATASETS", tmp_path)
    (tmp_path / "bad.manifest.json").write_text("{")
    (tmp_path / "set.jsonl").write_text("not json\n" + json.dumps(
        {"turns": [["user", "hi"], ["assistant", "yo"]], "text": "plain"}) + "\n")
    assert dc._dataset_catalogue() == {}
    assert dc.existing_messages() == ["hi", "plain"]


def test_check_idea_rejects_unknown_kinds() -> None:
    with pytest.raises(PlannerError, match="kind"):
        dc._check_idea({"kind": "spaceship"}, set(), set())


def test_completion_times_reads_only_completed_runs(tmp_path: Path, monkeypatch) -> None:
    registry = tmp_path / "registry.jsonl"
    monkeypatch.setattr(dc.cp, "REGISTRY", registry)
    assert dc.completion_times() == {}
    registry.write_text("\n".join([
        json.dumps({"event": "run_completed", "run_id": "a", "recorded_utc": "2026-12-01T00:00:00+00:00"}),
        json.dumps({"event": "run_started", "run_id": "b"}),
        json.dumps({"event": "run_completed", "run_id": "c"}),
        "garbage"]) + "\n")
    assert list(dc.completion_times()) == ["a"]


@pytest.fixture
def cli(monkeypatch):
    monkeypatch.setattr(continuous, "kill_switch_engaged", lambda: False)
    monkeypatch.setattr(planner_provider.OllamaProposalProvider, "from_project_config", staticmethod(lambda: object()))
    monkeypatch.setattr(research_history, "verified_completed_runs", lambda: [])
    monkeypatch.setattr(cycle, "_load_policy", lambda: {})
    return monkeypatch


IDEA = {"idea_id": "idea-1", "kind": "new_method", "title": "Try a thing", "idea": "Do X",
        "expected_effect": "Better", "risks": "None", "builds_on": ["m1"], "test_on": "d1"}


def test_cli_ideas_writes_issue_files(tmp_path: Path, cli, capsys) -> None:
    cli.setattr(dc, "draft_ideas", lambda model, runs, policy, count: [IDEA])
    out, issues = tmp_path / "ideas.json", tmp_path / "issues"
    assert dc.main(["ideas", "--out", str(out), "--issue-dir", str(issues)]) == 0
    assert json.loads(out.read_text())[0]["idea_id"] == "idea-1"
    assert (issues / "idea-1.title").read_text().startswith("Idea (new method)")
    assert "<!-- idea-1 -->" in (issues / "idea-1.md").read_text()


def test_cli_challenge_and_failures(tmp_path: Path, cli, capsys) -> None:
    cli.setattr(dc, "draft_challenge", lambda model, count: {
        "dataset_id": "chal-1", "jsonl": "{}\n", "manifest": {"dataset_id": "chal-1"}, "rows": [], "rejected": 2})
    assert dc.main(["challenge", "--out-dir", str(tmp_path / "out")]) == 3
    assert (tmp_path / "out" / "chal-1.manifest.json").exists()

    def boom(model, count):
        raise PlannerError("model offline")
    cli.setattr(dc, "draft_challenge", boom)
    assert dc.main(["challenge", "--out-dir", str(tmp_path / "out")]) == 3
    assert "model offline" in capsys.readouterr().out.splitlines()[-1]
    cli.setattr(continuous, "kill_switch_engaged", lambda: True)
    assert dc.main(["challenge", "--out-dir", str(tmp_path / "out")]) == 0
    assert "kill_switch_engaged" in capsys.readouterr().out


def test_cli_digest(tmp_path: Path, cli) -> None:
    waiting = tmp_path / "waiting.json"
    waiting.write_text(json.dumps({"Ideas": ["idea-1"], "Empty": []}))
    out = tmp_path / "digest.md"
    assert dc.main(["digest", "--waiting-json", str(waiting), "--out", str(out)]) == 0
    text = out.read_text()
    assert "**Ideas**" in text and "- idea-1" in text and "**Empty**" not in text

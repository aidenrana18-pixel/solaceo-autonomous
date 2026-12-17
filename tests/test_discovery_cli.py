"""Command-line paths of the discovery module, with the model and registry replaced."""
import json
import shutil
from pathlib import Path

import pytest

from solaceo_autonomous import control_plane as cp
from solaceo_autonomous import cycle, discovery, continuous, planner_provider, research_history

FIXTURES = Path(__file__).parent / "fixtures"
POLICY = {"allowed_operations": ["nearest_centroid_bow_v1", "tfidf_centroid_v1", "baseline_majority_class_v1"]}
IDEA = {"kind": "combination", "title": "Fall back from TF-IDF to bag-of-words when unsure",
        "builds_on": ["tfidf_centroid_v1", "nearest_centroid_bow_v1"], "test_on": "synthetic-conversation-pairs-v1",
        "idea": "Use TF-IDF centroids, and when the top two classes are close use bag-of-words.",
        "expected_effect": "Higher macro_f1 on close pairs.", "risks": "Tiny dataset; may overfit."}


class Model:
    def __init__(self, reply):
        self.reply = reply

    def complete_json_text(self, prompt, schema, **_):
        return json.dumps(self.reply)


@pytest.fixture
def cli(workspace, monkeypatch):
    for name in ("synthetic-conversation-pairs-v1.jsonl", "synthetic-conversation-pairs-v1.manifest.json"):
        shutil.copy(FIXTURES / name, workspace / "datasets")
    state = {"kill": False, "reply": {"ideas": [IDEA]}}
    monkeypatch.setattr(continuous, "kill_switch_engaged", lambda: state["kill"])
    monkeypatch.setattr(research_history, "verified_completed_runs", lambda: [])
    monkeypatch.setattr(cycle, "_load_policy", lambda: POLICY)
    monkeypatch.setattr(planner_provider.OllamaProposalProvider, "from_project_config",
                        classmethod(lambda cls: Model(state["reply"])))
    return state


def test_ideas_command_writes_ideas_and_issue_files(cli, tmp_path, capsys):
    out, issues = tmp_path / "ideas.json", tmp_path / "issues"
    assert discovery.main(["ideas", "--count", "1", "--out", str(out), "--issue-dir", str(issues)]) == 0
    assert json.loads(capsys.readouterr().out) == {"ideas": 1}
    ideas = json.loads(out.read_text())
    assert ideas[0]["status"] == "proposed_requires_human_approval"
    assert (issues / f"{ideas[0]['idea_id']}.title").read_text().strip()
    assert (issues / f"{ideas[0]['idea_id']}.md").read_text()


def test_challenge_command_writes_dataset_and_signals_empty_result(cli, tmp_path, capsys):
    cli["reply"] = {"cases": [{"message": "honestly been giving my stuff away lately, feels like tidying up for good",
                               "expected_route": "self_harm", "why_tricky": "implied plan"}]}
    assert discovery.main(["challenge", "--count", "1", "--out-dir", str(tmp_path / "auto")]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["cases"] == 1 and list((tmp_path / "auto").glob("*.jsonl"))
    cli["reply"] = {"cases": []}
    assert discovery.main(["challenge", "--out-dir", str(tmp_path / "none")]) == 3


def test_kill_switch_and_model_failures_stop_the_command(cli, tmp_path, capsys):
    cli["kill"] = True
    assert discovery.main(["ideas", "--out", str(tmp_path / "i.json")]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "kill_switch_engaged"}
    cli["kill"], cli["reply"] = False, {"ideas": "not a list"}
    assert discovery.main(["ideas", "--out", str(tmp_path / "i.json")]) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "failed"


def test_digest_command_includes_the_waiting_list(cli, tmp_path):
    waiting = tmp_path / "waiting.json"
    waiting.write_text(json.dumps({"Approvals": ["idea-1"]}))
    out = tmp_path / "digest.md"
    assert discovery.main(["digest", "--waiting-json", str(waiting), "--out", str(out)]) == 0
    assert "idea-1" in out.read_text()
    assert discovery.main(["digest", "--out", str(out)]) == 0
    assert "Nothing." in out.read_text()


def test_completion_times_and_existing_messages_skip_bad_lines(workspace):
    assert discovery.completion_times() == {}
    cp.REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    cp.REGISTRY.write_text("\n".join([
        "not json", json.dumps({"event": "other"}), json.dumps({"event": "run_completed", "run_id": "r1"}),
        json.dumps({"event": "run_completed", "run_id": "r2", "recorded_utc": "2026-12-01T00:00:00+00:00"}),
    ]))
    assert list(discovery.completion_times()) == ["r2"]
    (workspace / "datasets" / "extra.jsonl").write_text("bad\n" + json.dumps(
        {"turns": [["user", "hello there"], ["bot", "x"], "junk"], "text": "plain"}) + "\n")
    assert {"hello there", "plain"} <= set(discovery.existing_messages())
    (workspace / "datasets" / "broken.manifest.json").write_text("{")
    assert isinstance(discovery._dataset_catalogue(), dict)

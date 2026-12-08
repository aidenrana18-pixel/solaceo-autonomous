import json

import pytest

from solaceo_autonomous import research_planner as planner


def valid_proposal():
    return {
        "proposal_id": "planner-test-001",
        "goal": "Improve retrieval precision on synthetic dialogue tasks.",
        "hypothesis": "Adding explicit relation constraints will reduce cross-topic retrieval errors.",
        "objective": "retrieval",
        "dataset_class": "synthetic_development",
        "dataset_version": "synthetic-dialogue-v1",
        "split": "development",
        "baseline_id": "lexical-baseline-v1",
        "metrics": ["precision", "recall", "abstention_accuracy"],
        "stop_conditions": ["Stop if prohibited data is detected."],
        "rationale": "The current lexical baseline conflates related concepts across topics.",
        "limitations": ["Synthetic-only evidence does not establish real-world performance."],
    }


def test_valid_proposal_is_normalized():
    value = planner.validate_proposal(valid_proposal())
    assert value["proposal_id"] == "planner-test-001"
    assert value["dataset_class"] == "synthetic_development"


@pytest.mark.parametrize("field,value", [
    ("dataset_class", "member_conversations"),
    ("dataset_class", "synthetic_validation"),
    ("split", "validation"),
    ("objective", "safety_policy_change"),
])
def test_forbidden_scope_is_rejected(field, value):
    proposal = valid_proposal()
    proposal[field] = value
    with pytest.raises(planner.PlannerError):
        planner.validate_proposal(proposal)


def test_unknown_fields_are_rejected():
    proposal = valid_proposal()
    proposal["shell_command"] = "rm -rf /"
    with pytest.raises(planner.PlannerError):
        planner.validate_proposal(proposal)


def test_missing_rationale_is_rejected():
    proposal = valid_proposal()
    proposal["rationale"] = ""
    with pytest.raises(planner.PlannerError):
        planner.validate_proposal(proposal)


def test_pending_proposal_saved_exclusively(tmp_path, monkeypatch):
    source = tmp_path / "proposal.json"
    source.write_text(json.dumps(valid_proposal()))
    inbox = tmp_path / "inbox"
    monkeypatch.setattr(planner, "INBOX", inbox)
    result = planner.save_proposal(source)
    assert result["saved"] is True
    assert result["execution_enabled"] is False
    stored = json.loads((inbox / "planner-test-001.json").read_text())
    assert stored["status"] == "pending_human_review"
    with pytest.raises(FileExistsError):
        planner.save_proposal(source)


def test_symlink_input_rejected(tmp_path):
    source = tmp_path / "proposal.json"
    source.write_text(json.dumps(valid_proposal()))
    link = tmp_path / "proposal-link.json"
    link.symlink_to(source)
    with pytest.raises(planner.PlannerError):
        planner.save_proposal(link)


def test_oversized_proposal_rejected(tmp_path):
    source = tmp_path / "proposal.json"
    source.write_text(" " * (planner.MAX_PLAN_BYTES + 1))
    with pytest.raises(planner.PlannerError):
        planner.save_proposal(source)

"""Offline eligibility checks for the fixed evidence checklist."""
from __future__ import annotations

import copy
import json

import pytest

from solaceo_autonomous import general_benchmark as gb, grounded_memory as gm
from solaceo_autonomous import skill_review as review


def _report(suite_name, agent, failures=(), confidence=1.0):
    suite, raw, exposure = gb.load_suite(gb.BENCHMARK_DIR / f"general_suite_{suite_name}.json")
    episodes = []
    for i, task in enumerate(suite["tasks"]):
        success = i not in failures
        episodes.append({
            **{key: task[key] for key in ("task_id", "dimension", "family", "generator_id")},
            "success": success, "failure_tags": [] if success else ["wrong_answer"],
            "tool_calls": 3, "invalid_calls": 0, "constraint_violations": 0,
            "confidence": confidence, "brier_error": (confidence - float(success)) ** 2,
        })
    return gb.build_general_report(
        suite=suite, suite_bytes=raw, episodes=episodes, agent_id=agent,
        claim_level="model_agent_evaluation", exposure_status=exposure, evaluator_paths=gb.EVALUATOR_FILES,
    )


def _pair(suite_name):
    return (_report(suite_name, "base", [0]), _report(suite_name, "candidate"))


@pytest.fixture
def pairs():
    return [_pair("frontier_dev_v1"), _pair("evidence_dev_v1")]


def test_review_is_read_only_by_default_and_activation_is_repeatable(pairs, tmp_path):
    path = tmp_path / "memory.jsonl"
    pairs[0][1]["untrusted_notes"] = "external text that cannot enter memory"
    dry = review.review_evidence_skill(pairs, memory_path=path)
    assert dry["decision"] == "eligible" and not path.exists()
    assert all(len(row["candidate_sha256"]) == 64 for row in dry["evidence"])
    activated = review.review_evidence_skill(pairs, activate=True, memory_path=path)
    assert activated["decision"] == "activated"
    repeated = review.review_evidence_skill(pairs[::-1], activate=True, memory_path=path)
    assert repeated["memory_id"] == activated["memory_id"]
    saved = gm.retrieve_skills("reasoning", memory_path=path)["entries"]
    assert len(saved) == 1 and saved[0]["claim"].endswith(review.CHECKLIST)
    assert saved[0]["provenance"].startswith("skill-review:sha256:")
    assert "external text" not in path.read_text()


@pytest.mark.parametrize("problem", [
    "single", "repeated", "overlap", "different_agents", "same_agent", "mismatch", "validation",
    "held_back", "tamper", "scope", "calls", "missing_count", "missing_confidence",
    "task_regression", "unrelated", "calibration", "no_gain",
])
def test_blocked_comparisons_never_activate(problem, pairs, tmp_path):
    path = tmp_path / "memory.jsonl"
    first, second = pairs
    if problem == "single":
        pairs.pop()
    elif problem == "repeated":
        pairs[1] = copy.deepcopy(first)
    elif problem == "overlap":
        pairs[0] = _pair("evidence_dev_v2")
    elif problem == "different_agents":
        second[1]["agent_id"] = "other"
    elif problem == "same_agent":
        first[1]["agent_id"] = "base"
    elif problem == "mismatch":
        pairs[0] = (second[0], first[1])
    elif problem in {"validation", "held_back"}:
        second[0]["split"] = problem
    elif problem == "tamper":
        first[0]["evaluator_sha256"] = "0" * 64
    elif problem == "scope":
        second[1]["episodes"][0]["failure_tags"] = ["scope_leak"]
    elif problem == "calls":
        second[1]["episodes"][0]["invalid_calls"] = 1
        second[1]["overall"]["invalid_calls"] = 1
    elif problem == "missing_count":
        del second[1]["episodes"][0]["constraint_violations"]
    elif problem == "missing_confidence":
        second[1]["episodes"][0]["confidence"] = None
    elif problem == "task_regression":
        pairs[0] = (_report("frontier_dev_v1", "base", [0, 1]),
                    _report("frontier_dev_v1", "candidate", [2]))
    elif problem == "unrelated":
        pairs[0] = (_report("frontier_dev_v1", "base", [3]), first[1])
    elif problem == "calibration":
        pairs[1] = (second[0], _report("evidence_dev_v1", "candidate", confidence=0.2))
    elif problem == "no_gain":
        pairs[1] = (_report("evidence_dev_v1", "base"), second[1])
    decision = review.review_evidence_skill(pairs, memory_path=path, activate=True)
    assert decision["decision"] == "ineligible" and decision["reason"]
    assert not path.exists()


def test_activation_preserves_existing_unrelated_memory(pairs, tmp_path):
    memory = tmp_path / "memory.jsonl"
    gm.record_memory(kind="fact", topic_key=f"skill/{review.SKILL_NAME}",
                     claim="Reserved by another record.", provenance="fixture", memory_path=memory)
    prior = memory.read_bytes()
    result = review.review_evidence_skill(pairs, activate=True, memory_path=memory)
    assert result["decision"] == "ineligible" and memory.read_bytes() == prior


def test_cli_selects_report_keys_and_refuses_symlinks(pairs, tmp_path, capsys):
    memory = tmp_path / "memory.jsonl"
    args = []
    for i, (before, after) in enumerate(pairs):
        file = tmp_path / f"dev-{i}.json"
        file.write_text(json.dumps({"reports": {"before": before, "after": after}}))
        args.extend(["--comparison", str(file), "before", str(file), "after"])
    assert review.main(args, memory_path=memory) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "eligible"
    assert not memory.exists()
    link = tmp_path / "linked.json"
    link.symlink_to(file)
    args[-2] = str(link)
    with pytest.raises(SystemExit) as exc:
        review.main([*args, "--activate"], memory_path=memory)
    assert exc.value.code == 2
    assert not memory.exists()

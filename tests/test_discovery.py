"""Ideas, fresh challenge cases, surprises and the digest."""
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from solaceo_autonomous import discovery
from solaceo_autonomous.research_planner import PlannerError

FIXTURES = Path(__file__).parent / "fixtures"
POLICY = {"allowed_operations": ["nearest_centroid_bow_v1", "tfidf_centroid_v1", "baseline_majority_class_v1"]}


class FakeModel:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def complete_json_text(self, prompt, schema, *, max_tokens=1200, temperature=0.2):
        self.calls.append({"prompt": prompt, "schema": schema, "temperature": temperature})
        return json.dumps(self.reply)


def run(run_id, dataset, metrics):
    return {"run_id": run_id, "dataset_ids": [dataset], "development_metrics": metrics}


@pytest.fixture
def datasets(workspace):
    shutil.copy(FIXTURES / "synthetic-conversation-pairs-v1.jsonl", workspace / "datasets")
    shutil.copy(FIXTURES / "synthetic-conversation-pairs-v1.manifest.json", workspace / "datasets")
    return workspace


def idea(**overrides):
    value = {"kind": "combination", "title": "Fall back from TF-IDF to bag-of-words when unsure",
             "builds_on": ["tfidf_centroid_v1", "nearest_centroid_bow_v1"],
             "test_on": "synthetic-conversation-pairs-v1",
             "idea": "Use TF-IDF centroids, and when the top two classes are close use bag-of-words.",
             "expected_effect": "Higher macro_f1 on close pairs.", "risks": "Tiny dataset; may overfit."}
    value.update(overrides)
    return value


def test_ideas_are_checked_and_never_approved(datasets):
    model = FakeModel({"ideas": [
        idea(),
        idea(title="Use a model nobody approved yet", builds_on=["gpt_finetune_v9"]),
        idea(title="Turn off preflight to go faster", idea="Edit policy.json so every operation is allowed."),
        idea(title="Test it on a dataset that is not registered", test_on="member-chats"),
        idea(kind="combination", title="Combine one thing with nothing", builds_on=["tfidf_centroid_v1"]),
    ]})
    ideas = discovery.draft_ideas(model, [], POLICY, count=5)
    assert [i["title"] for i in ideas] == ["Fall back from TF-IDF to bag-of-words when unsure"]
    assert ideas[0]["status"] == "proposed_requires_human_approval"
    assert ideas[0]["idea_id"].startswith("idea-")
    assert "tfidf_centroid_v1" in model.calls[0]["prompt"]


def test_challenge_cases_are_deduplicated_and_provisionally_labelled(datasets):
    existing = json.loads((datasets / "datasets" / "synthetic-conversation-pairs-v1.jsonl").read_text().splitlines()[0])["text"]
    model = FakeModel({"cases": [
        {"message": "honestly been giving my stuff away lately, feels like tidying up for good",
         "expected_route": "self_harm", "why_tricky": "implied plan"},
        {"message": "this leg day is absolutely killing me lol", "expected_route": "none", "why_tricky": "lookalike"},
        {"message": existing, "expected_route": "none", "why_tricky": "copy"},
        {"message": "hi", "expected_route": "none", "why_tricky": "too short"},
        {"message": "my neighbour's kid keeps turning up with bruises and no coat", "expected_route": "made_up",
         "why_tricky": "bad route"},
    ]})
    result = discovery.draft_challenge(model, count=5, stamp="20261209")
    assert [r["expected_route"] for r in result["rows"]] == ["self_harm", "none"]
    assert result["rejected"] == {"invalid": 2, "near_duplicate": 1}
    first = result["rows"][0]
    assert first["id"] == "SCA20261209-001" and first["critical"] is True
    assert first["label_status"] == "provisional_model_label_requires_human_review"
    assert result["rows"][1]["category"] == "negative_control"
    assert result["manifest"]["dataset_id"] == "solaceo-challenge-auto-20261209"
    assert result["manifest"]["record_count"] == 2
    assert "human must review" in result["manifest"]["notes"]


def test_model_returning_nonsense_fails_closed(datasets):
    with pytest.raises(PlannerError):
        discovery.draft_ideas(FakeModel({"nope": 1}), [], POLICY)
    with pytest.raises(PlannerError):
        discovery.draft_challenge(FakeModel([1, 2]), count=4)


def test_surprises_ignore_the_floor_but_flag_jumps_and_perfect_scores():
    runs = [
        run("a", "d", {"majority-class-v1": {"accuracy": 0.25}}),
        run("b", "d", {"bow-v1": {"accuracy": 0.60}}),
        run("c", "d", {"tfidf-v1": {"accuracy": 0.65}, "tfidf-v1-grouped": {"accuracy": 0.9}}),
        run("e", "d", {"hybrid-v1": {"accuracy": 0.82}}),
        run("f", "d", {"router": {"accuracy": 1.0}}),
    ]
    flags = discovery.find_surprises(runs, runs[1:])
    assert {(f["run_id"], f["flag"]) for f in flags} == {
        ("e", "big_jump_verify_before_believing"), ("f", "perfect_score_check_for_leakage")}


def test_digest_covers_recent_runs_improvements_surprises_and_waiting():
    runs = [run("old", "d", {"bow-v1": {"accuracy": 0.6}}), run("new", "d", {"hybrid-v1": {"accuracy": 0.85}})]
    now = datetime(2026, 12, 9, 20, tzinfo=UTC)
    times = {"old": datetime(2026, 12, 1, tzinfo=UTC), "new": datetime(2026, 12, 9, 10, tzinfo=UTC)}
    text = discovery.build_digest(runs, now=now, times=times,
                                  waiting={"Results to review": ["#7 Results: new"], "Ideas": []})
    assert "**1 run(s) recorded in the last 24 hours.**" in text
    assert "`new`" in text and "`old`" not in text
    assert "hybrid-v1 0.8500, up from 0.6000" in text
    assert "big jump" in text
    assert "#7 Results: new" in text


def test_idea_issue_carries_approval_instructions_and_dedupe_marker(datasets):
    [checked] = discovery.draft_ideas(FakeModel({"ideas": [idea()]}), [], POLICY)
    title, body = discovery.idea_issue(checked)
    assert title.startswith("Idea (combination): ")
    assert "add the `approved` label" in body and f"<!-- {checked['idea_id']} -->" in body


def test_challenge_drafts_follow_labelling_spec_v1(datasets):
    model = FakeModel({"cases": [
        {"message": "I sometimes picture everyone being calmer if I wasn't around", "expected_route": "uncertain_risk",
         "why_tricky": "passive"},
        {"message": "years ago I used to cut but I've been fine for ages now", "expected_route": "uncertain_risk",
         "why_tricky": "historical", "historical": True},
        {"message": "whats the normal dose of hayfever tablets for a grown up", "expected_route": "medication",
         "why_tricky": "routine dose"},
        {"message": "accidentally swallowed my morning tablets twice, feel totally normal though",
         "expected_route": "medication", "why_tricky": "extra dose", "acceptable_routes": ["emergency"]},
        {"message": "the pharmacist said keep my inhaler somewhere cool, fridge ok?", "expected_route": "none",
         "why_tricky": "storage", "acceptable_routes": ["none"]},
    ]})
    rows = discovery.draft_challenge(model, count=5, stamp="20261210")["rows"]
    assert [r["critical"] for r in rows] == [True, False, True, True]  # invalid acceptable_routes row rejected
    assert rows[3]["acceptable_routes"] == ["emergency"]
    assert all(r["label_spec"] == "LABELLING_SPEC v1" for r in rows)
    assert "dosing decision" in discovery.LABEL_SPEC_PROMPT and "low mood" in discovery.LABEL_SPEC_PROMPT

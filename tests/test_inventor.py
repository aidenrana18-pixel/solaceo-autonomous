"""Planner-invented methods: recipes are data, run by fixed code, within the governed cycle."""
import json
import shutil
from pathlib import Path

import pytest

from solaceo_autonomous import composer, cycle, inventor, operations, settings
from solaceo_autonomous import control_plane as cp

FIXTURES = Path(__file__).parent / "fixtures"
DATASET = "synthetic-conversation-pairs-v1"
GOAL = "Beat the best verified accuracy on this dataset."
RECIPE = {"features": [{"type": "word", "weight": 1.0, "idf": True}], "classifier": {"type": "centroid"},
          "remove_stopwords": False}


@pytest.fixture
def env(workspace, monkeypatch):
    shutil.copy(FIXTURES / f"{DATASET}.jsonl", workspace / "datasets" / f"{DATASET}.jsonl")
    shutil.copy(FIXTURES / f"{DATASET}.manifest.json", workspace / "manifest-in.json")
    cp.register_dataset("manifest-in.json", f"datasets/{DATASET}.jsonl")
    policy = json.loads((settings.PACKAGE_DIR / "policy.json").read_text())
    policy["allowed_operations"] = [op for op in policy["allowed_operations"] if op not in operations.OPERATIONS] \
        + ["baseline_majority_class_v1", "composed_method_v1"]
    (workspace / "policy.json").write_text(json.dumps(policy))
    (workspace / "kernel").mkdir()
    monkeypatch.setenv("SOLACEO_POLICY_FILE", str(workspace / "policy.json"))
    monkeypatch.setenv("SOLACEO_KERNEL_DIR", str(workspace / "kernel"))
    monkeypatch.setenv("SOLACEO_MODELS_DIR", str(workspace / "no-models"))
    settings.load_settings.cache_clear()
    cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    yield workspace
    settings.load_settings.cache_clear()


class Model:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def complete_json_text(self, prompt, schema, **_kw):
        self.prompts.append(prompt)
        return json.dumps(self.replies.pop(0) if self.replies else {"idea": "same again", "recipe": RECIPE})


def planner(model, **kw):
    return inventor.InventorPlanner(model, GOAL, cycle._load_policy(), DATASET, seed=0, **kw)


@pytest.mark.parametrize("bad", [
    {"features": [], "classifier": {"type": "centroid"}, "remove_stopwords": False},
    {"features": [{"type": "python", "weight": 1, "idf": True}], "classifier": {"type": "centroid"}, "remove_stopwords": False},
    {"features": [{"type": "word", "weight": 5, "idf": True}], "classifier": {"type": "centroid"}, "remove_stopwords": False},
    {"features": [{"type": "word", "weight": 1, "idf": True}], "classifier": {"type": "svm"}, "remove_stopwords": False},
    {**RECIPE, "code": "import os"},
    {"features": [{"type": "embedding", "weight": 1, "idf": False}], "classifier": {"type": "naive_bayes"}, "remove_stopwords": False},
])
def test_recipe_validation_refuses_anything_outside_the_menu(bad):
    with pytest.raises(composer.RecipeError):
        composer.validate_recipe(bad)


def test_recipe_identity_ignores_meaningless_differences():
    a = composer.validate_recipe(RECIPE)
    b = composer.validate_recipe({**RECIPE, "features": [{"type": "word", "weight": 0.3, "idf": True}]})
    assert composer.recipe_id(a) == composer.recipe_id(b)
    with pytest.raises(composer.RecipeError, match="not available"):
        composer.validate_recipe({**RECIPE, "features": [{"type": "embedding", "weight": 1, "idf": False}]},
                                 embeddings_available=False)


def test_composed_method_reports_cv_grouped_and_held_back(env):
    shutil.copy(env / "datasets" / f"{DATASET}.jsonl", env / "datasets" / "heldback-v1.jsonl")
    result = composer.composed_method_v1(env / "datasets" / f"{DATASET}.jsonl", recipe=RECIPE,
                                         holdout_datasets=("heldback-v1",))
    mid = composer.recipe_id(composer.validate_recipe(RECIPE))
    assert set(result["models"]) == {mid, f"{mid}-grouped", f"{mid}-heldback-heldback-v1"}
    assert result["metrics"] == result["models"][mid]
    assert result["method"].startswith("Invented recipe {")


def test_invented_recipe_runs_through_the_governed_cycle(env):
    model = Model({"idea": "char n-grams catch word variants", "recipe": {
        "features": [{"type": "char", "n": 3, "weight": 1.0, "idf": True}], "classifier": {"type": "centroid"},
        "remove_stopwords": False}})
    report = cycle.run_cycle(planner(model), operator_attests_development_only=True)
    assert report["status"] == "completed", report["stages"].get("preflight")
    assert report["stages"]["plan"]["operation"] == "composed_method_v1"
    assert report["stages"]["evaluate"]["promotion"] == "requires human review"
    assert cp.verify_registry()["valid"] is True


def test_planner_never_sees_held_back_scores(env):
    shutil.copy(env / "datasets" / f"{DATASET}.jsonl", env / "datasets" / "secret-v1.jsonl")
    first = Model({"idea": "baseline tfidf", "recipe": RECIPE})
    cycle.run_cycle(planner(first, holdout_datasets=("secret-v1",)), operator_attests_development_only=True)
    second = Model({"idea": "bigram", "recipe": {**RECIPE, "classifier": {"type": "naive_bayes"}}})
    planner(second, holdout_datasets=("secret-v1",)).plan(cycle.observe())
    assert "heldback" not in second.prompts[0]
    assert "composed-" in second.prompts[0]


def test_junk_or_repeated_drafts_fall_back_to_a_new_recipe(env):
    cycle.run_cycle(planner(Model({"idea": "start", "recipe": RECIPE})), operator_attests_development_only=True)
    junk = Model({"idea": "x", "recipe": {"features": [], "classifier": {"type": "x"}, "remove_stopwords": 1}},
                 {"idea": "again", "recipe": RECIPE}, {"idea": "again", "recipe": RECIPE})
    plan = planner(junk).plan(cycle.observe())
    assert composer.recipe_id(plan.operation_args["recipe"]) != composer.recipe_id(composer.validate_recipe(RECIPE))
    assert "Random variation" in plan.proposal["rationale"]
    assert len(junk.prompts) == 3 and "REJECTED" in junk.prompts[1] and "ALREADY_TRIED" in junk.prompts[2]


def test_budget_stops_the_search_and_asks_for_a_human(env):
    cycle.run_cycle(planner(Model({"idea": "one", "recipe": RECIPE})), operator_attests_development_only=True)
    with pytest.raises(cycle.CycleBlocked, match="Invention budget used"):
        planner(Model(), max_recipes=1).plan(cycle.observe())


def test_invention_needs_the_operation_approved(env, monkeypatch):
    policy = cycle._load_policy()
    policy["allowed_operations"].remove("composed_method_v1")
    with pytest.raises(cycle.CycleBlocked, match="not approved"):
        inventor.InventorPlanner(Model(), GOAL, policy, DATASET).plan(cycle.observe())


def test_results_branch_relation():
    from solaceo_autonomous.results_state import relation

    assert relation(b"a\nb\n", None) == "none"
    assert relation(b"a\nb\n", b"a\nb\n") == "same"
    assert relation(b"a\n", b"a\nb\n") == "ahead"
    assert relation(b"a\nb\nc\n", b"a\nb\n") == "behind"
    assert relation(b"a\nb\nc\n", b"a\nb\nx\n") == "diverged"

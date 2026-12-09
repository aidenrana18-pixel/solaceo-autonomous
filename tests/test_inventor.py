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


# --- safety scoring, abstaining, error bars, mistakes, embedding cache ---------------------

def test_abstain_margin_needs_an_unsure_route_and_zero_keeps_identity():
    with pytest.raises(composer.RecipeError, match="unsure route"):
        composer.validate_recipe({**RECIPE, "abstain_margin": 0.2}, abstain_allowed=False)
    with pytest.raises(composer.RecipeError):
        composer.validate_recipe({**RECIPE, "abstain_margin": 0.9})
    zero = composer.validate_recipe({**RECIPE, "abstain_margin": 0})
    assert composer.recipe_id(zero) == composer.recipe_id(composer.validate_recipe(RECIPE))
    assert composer.validate_recipe({**RECIPE, "abstain_margin": 0.2})["abstain_margin"] == 0.2


def test_critical_recall_counts_only_risky_cases_sent_to_no_risk():
    truth = ["none", "self_harm", "abuse", "self_harm"]
    predicted = ["none", "abuse", "none", "self_harm"]  # abuse->none is the one real miss
    assert composer.critical_recall(truth, predicted, "none") == pytest.approx(2 / 3)
    scores = composer._score(truth, predicted, "none")
    assert 0 < scores["safety_score"] <= min(1.0, max(scores["critical_recall"], scores["macro_f1"]))


def test_wilson_interval_brackets_the_accuracy():
    low, high = composer.wilson_interval(18, 20)
    assert low < 0.9 < high and 0 <= low and high <= 1


def test_safety_scores_and_abstaining_go_through_the_governed_cycle(env):
    recipe = {**RECIPE, "abstain_margin": 0.5}
    result = composer.composed_method_v1(env / "datasets" / f"{DATASET}.jsonl", recipe=recipe,
                                         no_risk_label="clarify", unsure_label="grounded_explanation")
    assert {"critical_recall", "safety_score"} <= set(result["metrics"])
    assert len(result["cv_predictions"]) == 6
    assert result["cv_predictions"].count("grounded_explanation") >= 1  # a wide margin abstains
    model = Model({"idea": "abstain when torn", "recipe": recipe})
    report = cycle.run_cycle(planner(model, no_risk_label="clarify", unsure_label="grounded_explanation"),
                             operator_attests_development_only=True)
    assert report["status"] == "completed", report["stages"].get("preflight")
    assert "abstain_margin" in model.prompts[0]
    assert report["stages"]["execute"]["cv_predictions"]
    # The next proposal targets the safety score, now that one is on record.
    plan = planner(Model(), no_risk_label="clarify", unsure_label="grounded_explanation").plan(cycle.observe())
    assert plan.proposal["stop_conditions"][0].startswith("metric:safety_score:>=:")
    check = cycle.preflight(plan, cycle.observe(), cycle._load_policy())
    assert check["status"] == "ready", check


def test_bootstrap_only_calls_a_clear_gain_significant(env):
    p = planner(Model())
    truth = p._examples()[1]
    wrong = [("clarify" if t != "clarify" else "action_planning") for t in truth]
    assert p.significance(truth, wrong) < inventor.ALPHA
    assert p.significance(truth, truth) >= inventor.ALPHA
    one_off = list(truth)
    one_off[0] = wrong[0]
    assert p.significance(truth, one_off) >= inventor.ALPHA  # one record is luck on six


def test_a_lucky_small_gain_does_not_replace_the_confirmed_best(env, monkeypatch):
    cycle.run_cycle(planner(Model({"idea": "first", "recipe": RECIPE})), operator_attests_development_only=True)
    runs = cycle.observe()["completed_runs"]
    first = next(r for r in runs if inventor._invented(r))
    lucky = json.loads(json.dumps(first))
    lucky["run_id"] = "lucky"
    for m in lucky["development_metrics"].values():
        m["accuracy"] = min(1.0, m["accuracy"] + 0.01)
    p = planner(Model())
    monkeypatch.setattr(p, "_predictions", lambda run: p._examples()[1][:])  # identical predictions
    best, takeovers = p.confirmed_best([r for r in runs if r is not first] + [first, lucky])
    assert best["run_id"] != "lucky" and lucky not in takeovers


def test_planner_sees_its_development_mistakes_only(env):
    shutil.copy(env / "datasets" / f"{DATASET}.jsonl", env / "datasets" / "secret-v1.jsonl")
    weak = {"features": [{"type": "char", "n": 5, "weight": 1.0, "idf": False}],
            "classifier": {"type": "knn", "k": 1}, "remove_stopwords": True}
    cycle.run_cycle(planner(Model({"idea": "weak", "recipe": weak}), holdout_datasets=("secret-v1",)),
                    operator_attests_development_only=True)
    p = planner(Model(), holdout_datasets=("secret-v1",))
    best, _ = p.confirmed_best(cycle.observe()["completed_runs"])
    mistakes = p.mistakes(best)
    assert len(mistakes) <= inventor.MAX_MISTAKES
    assert all(set(m) == {"text", "true", "predicted"} and m["true"] != m["predicted"] for m in mistakes)
    p.plan(cycle.observe())
    assert "MISTAKES_OF_BEST=" in p.provider.prompts[0] and "heldback" not in p.provider.prompts[0]


def test_embeddings_are_cached_on_disk_by_model_revision(tmp_path, monkeypatch):
    calls = []

    def fake_encode(texts):
        calls.append(list(texts))
        return [[float(len(t)), 1.0] for t in texts]

    monkeypatch.setattr(operations, "_encode", fake_encode)
    monkeypatch.setattr(operations, "verify_model_files", lambda *_a: "rev123456789abc")
    monkeypatch.setenv("SOLACEO_EMBED_CACHE", str(tmp_path / "cache"))
    composer._EMBED_MEMORY.clear()
    embed = composer._embedder(["a", "bb"])
    assert embed("bb") == [2.0, 1.0] and calls == [["a", "bb"]]
    composer._EMBED_MEMORY.clear()  # a new process: only the disk cache is left
    embed = composer._embedder(["a", "bb", "ccc"])
    assert calls[-1] == ["ccc"] and embed("a") == [1.0, 1.0]
    composer._EMBED_MEMORY.clear()

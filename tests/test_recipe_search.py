"""The systematic recipe search, and how the inventor uses it (no model, no network)."""
from __future__ import annotations

import json

import pytest
from test_inventor import (  # noqa: F401 - fixtures
    DATASET,
    RECIPE,
    Model,
    env,
    planner,
    router,
    router_planner,
)

from solaceo_autonomous import composer, cycle, inventor, recipe_search
from solaceo_autonomous import control_plane as cp

FLAGS = {"embeddings": True, "abstain": True, "multi_turn": True}


def _kinds(recipe):
    return {f["type"] for f in recipe["features"]}


def test_menu_holds_only_valid_distinct_recipes_and_respects_what_is_available():
    recipes = list(recipe_search.menu(**FLAGS))
    ids = {composer.recipe_id(r) for r in recipes}
    assert len(ids) == len(recipes) > 1000
    assert all(composer.validate_recipe(r) == r for r in recipes)
    small = list(recipe_search.menu(embeddings=False, abstain=False, multi_turn=False))
    assert not any(_kinds(r) & {"embedding", "last_turn"} or "abstain_margin" in r for r in small)


def test_search_opens_with_every_classifier_then_follows_the_scores():
    tried, scored = set(), []
    for _ in range(5):
        recipe = recipe_search.suggest(scored, "d", tried, **FLAGS)
        tried.add(composer.recipe_id(recipe))
        scored.append(("d", recipe, 0.9 if recipe["classifier"]["type"] == "logreg" else 0.3))
    assert {r["classifier"]["type"] for _, r, _ in scored} == set(composer.CLASSIFIER_TYPES)
    assert all("embedding" in _kinds(r) for _, r, _ in scored)
    following = recipe_search.suggest(scored, "d", tried, **FLAGS)
    assert following["classifier"]["type"] == "logreg" and composer.recipe_id(following) not in tried
    assert recipe_search.suggest(scored, "d", tried, **FLAGS) == following  # deterministic


def test_scores_from_another_dataset_guide_a_new_one_without_their_level_mattering():
    openers = recipe_search.opening(embeddings=True, abstain=True)
    tried = {composer.recipe_id(r) for r in openers}
    here = [("new", r, 0.5) for r in openers]
    knn = [("old", r, 0.2 + 0.1 * (r["classifier"]["type"] == "knn")) for r in openers]
    assert recipe_search.suggest(here + knn, "new", tried, **FLAGS)["classifier"]["type"] == "knn"


def test_search_ends_when_the_whole_menu_was_tried(monkeypatch):
    monkeypatch.setattr(recipe_search, "BLOCKS", recipe_search.BLOCKS[:3])
    flags = {"embeddings": False, "abstain": False, "multi_turn": False}
    everything = {composer.recipe_id(r) for r in recipe_search.menu(**flags)}
    everything |= {composer.recipe_id(r) for r in recipe_search.opening(embeddings=False, abstain=False)}
    assert recipe_search.suggest([], "d", everything, **flags) is None


def test_every_other_recipe_comes_from_the_search_and_the_model_is_not_called_for_it(env):  # noqa: F811
    model = Model({"idea": "mine", "recipe": {**RECIPE, "classifier": {"type": "knn", "k": 1}}})
    for expected in (0, 1, 1):
        report = cycle.run_cycle(planner(model, search_every=2), operator_attests_development_only=True)
        assert report["status"] == "completed", report["stages"].get("preflight")
        assert len(model.prompts) == expected
    assert "Systematic search" in report["stages"]["plan"]["proposal"]["rationale"]


def test_random_variation_is_still_there_when_the_search_has_nothing_left(env, monkeypatch):  # noqa: F811
    cycle.run_cycle(planner(Model({"idea": "start", "recipe": RECIPE})), operator_attests_development_only=True)
    monkeypatch.setattr(recipe_search, "suggest", lambda *_a, **_k: None)
    plan = planner(Model(), search_every=1).plan(cycle.observe())
    assert "Random variation" in plan.proposal["rationale"]


def test_the_search_never_sees_held_back_scores(env, monkeypatch):  # noqa: F811
    cycle.run_cycle(planner(Model({"idea": "x", "recipe": RECIPE})), operator_attests_development_only=True)
    observed = cycle.observe()
    run = observed["completed_runs"][-1]
    model_id = next(k for k in run["development_metrics"] if k.startswith("composed-"))
    run["development_metrics"][f"{model_id}-heldback-secret"] = {"accuracy": 0.987, "macro_f1": 0.987}
    seen = []
    monkeypatch.setattr(recipe_search, "suggest", lambda scored, *_a, **_k: seen.extend(scored))
    planner(Model())._search(observed["completed_runs"], set())
    assert len(seen) == 1 and seen[0][2] != 0.987


def test_a_dataset_too_small_to_show_a_gain_stops_before_any_recipe_is_drafted(env, monkeypatch):  # noqa: F811
    cycle.run_cycle(planner(Model({"idea": "x", "recipe": RECIPE})), operator_attests_development_only=True)
    model = Model()
    for needed in ((3, 4), (3, 2)):
        monkeypatch.setattr(inventor.InventorPlanner, "fixes_needed", lambda _self, _run, needed=needed: needed)
        with pytest.raises(cycle.CycleBlocked, match="Invention plateau.*too small to show a gain"):
            planner(model, max_fix_share=0.5).plan(cycle.observe())
    assert model.prompts == []
    monkeypatch.setattr(inventor.InventorPlanner, "fixes_needed", lambda _self, _run: (2, 4))
    assert planner(model, max_fix_share=0.5).plan(cycle.observe())


@pytest.mark.parametrize(("size", "wrong", "most"), [(32, 4, 4), (300, 100, 12)])
def test_fixes_needed_is_a_small_share_only_on_larger_sets(monkeypatch, size, wrong, most):
    p = inventor.InventorPlanner(None, "g", {}, "d")
    p._texts, p._truth = ["t"] * size, ["a", "b"] * (size // 2)
    predicted = ["b" if i < wrong and t == "a" else "a" if i < wrong else t for i, t in enumerate(p._truth)]
    monkeypatch.setattr(p, "_predictions", lambda _run: predicted)
    needed, mistakes = p.fixes_needed({"development_metrics": {"composed-x": {"accuracy": 0.5}}})
    assert mistakes == wrong and 3 <= needed <= most
    assert p.fixes_needed({"development_metrics": {"baseline": {}}}) is None


def test_long_ensemble_recipes_are_read_back_in_full(env):  # noqa: F811
    members = [{"features": [{"type": t, "weight": w, "idf": True}
                             for t, w in (("word", 0.3), ("word_bigram", 0.7), ("last_turn", 0.5))],
                "classifier": {"type": c}, "remove_stopwords": True} for c in ("centroid", "naive_bayes", "logreg")]
    recipe = composer.validate_recipe({"ensemble": members})
    result = composer.composed_method_v1(env / "datasets" / f"{DATASET}.jsonl", recipe=recipe)
    run = {"run_id": "invent-long", "method": result["method"]}
    assert inventor._recipe_from_method(run["method"]) is None  # cut at 500 characters
    assert inventor._recipe_of(run) is None  # no cycle report
    (cp.RUNS / "invent-long").mkdir(parents=True)
    (cp.RUNS / "invent-long" / "cycle-report.json").write_text(json.dumps({"stages": {"execute": result}}))
    assert inventor._recipe_of(run) == recipe


def test_an_old_stall_does_not_count_until_the_searchs_opening_was_tried(env, monkeypatch):  # noqa: F811
    cycle.run_cycle(planner(Model({"idea": "x", "recipe": RECIPE})), operator_attests_development_only=True)
    # Nothing takes over from here on, so the dataset has stalled after one more recipe.
    monkeypatch.setattr(inventor.InventorPlanner, "confirmed_best", lambda _self, runs: (runs[0], []))
    with pytest.raises(cycle.CycleBlocked, match="Invention plateau: none of the last 1"):
        planner(Model(), plateau=1).plan(cycle.observe())
    model = Model()
    openers = {composer.recipe_id(r) for r in recipe_search.opening(embeddings=inventor.embeddings_available(), abstain=False)}
    for _ in openers:
        plan = planner(model, plateau=1, search_every=2).plan(cycle.observe())
        assert composer.recipe_id(plan.operation_args["recipe"]) in openers
        assert cycle.run_cycle(planner(model, plateau=1, search_every=2),
                               operator_attests_development_only=True)["status"] == "completed"
    with pytest.raises(cycle.CycleBlocked, match="Invention plateau: none of the last 1"):
        planner(model, plateau=1, search_every=2).plan(cycle.observe())
    assert model.prompts == []


def test_flagging_everybody_no_longer_pays():
    truth = ["none"] * 6 + ["self_harm"] * 3 + ["abuse"] * 3
    careful = ["none"] * 5 + ["abuse"] + ["self_harm"] * 3 + ["abuse", "abuse", "none"]
    alarmist = ["none"] + ["abuse"] * 5 + ["self_harm"] * 3 + ["abuse"] * 3
    a, b = (composer._score(truth, p, "none") for p in (careful, alarmist))
    assert a["harmless_kept"] == pytest.approx(5 / 6, abs=1e-6) and b["harmless_kept"] == pytest.approx(1 / 6, abs=1e-6)
    assert a["balanced_safety"] > b["balanced_safety"] and b["critical_recall"] == 1.0
    assert composer._score(["none"] * 2 + ["abuse"], ["abuse"] * 3, "none")["balanced_safety"] == 0.0
    assert composer.harmless_kept(["abuse"], ["none"], "none") == 1.0


def test_older_runs_are_ranked_on_false_alarms_from_their_saved_predictions(router, monkeypatch):  # noqa: F811
    p = router_planner(Model(), router)
    truth = p._examples()[1]
    old = {"run_id": "invent-old", "dataset_ids": [router], "method": "Invented recipe {}",
           "development_metrics": {"composed-aa": {"accuracy": 0.5, "macro_f1": 0.5, "critical_recall": 1.0, "safety_score": 0.9}}}
    monkeypatch.setattr(p, "_predictions", lambda _run: ["abuse" if t == "none" else t for t in truth])
    assert p.score(old) == 0.0 and p.score(old, "safety_score") == 0.9  # every harmless case was flagged
    assert p.score({**old, "dataset_ids": ["another"]}) == -1.0

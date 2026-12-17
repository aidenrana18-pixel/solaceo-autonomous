"""Inventor search helpers: recipe parsing, traits, random neighbours and recipe ensembles."""
from __future__ import annotations

import json

import pytest

from solaceo_autonomous import composer, inventor
from solaceo_autonomous.cycle import CycleBlocked


def _planner(seed: int = 0, **kw) -> inventor.InventorPlanner:
    return inventor.InventorPlanner(None, "goal text here", {}, "set-1", seed=seed, **kw)


def test_recipe_from_method() -> None:
    assert inventor._recipe_from_method("Something else") is None
    assert inventor._recipe_from_method("Invented recipe [1, 2]") is None
    assert inventor._recipe_from_method("Invented recipe {broken") is None
    assert inventor._recipe_from_method('Invented recipe {"a": 1} trailing words') == {"a": 1}


def test_traits_name_each_choice() -> None:
    recipe = {"features": [{"type": "word"}], "classifier": {"type": "centroid"}, "abstain_margin": 0.1,
              "tune": True, "remove_stopwords": True}
    assert inventor._traits(recipe) == ["classifier centroid", "feature word", "abstaining when unsure",
                                        "tune: true", "removing stopwords"]
    assert inventor._traits({"ensemble": [], "abstain_margin": 0.2}) == ["an ensemble of recipes",
                                                                       "abstaining when unsure"]


@pytest.mark.parametrize("seed", range(12))
@pytest.mark.parametrize("flags", [(False, False, False), (True, True, True)])
def test_mutations_are_valid_and_untried(seed: int, flags) -> None:
    embeddings, abstain, tune = flags
    planner = _planner(seed)
    tried: set[str] = set()
    history = []
    for _ in range(8):
        recipe = planner._mutate(history, tried, embeddings, abstain, tune)
        assert composer.validate_recipe(recipe, embeddings_available=embeddings, abstain_allowed=abstain,
                                        tune_allowed=tune) == recipe
        rid = composer.recipe_id(recipe)
        assert rid not in tried
        tried.add(rid)
        history.append({"recipe": recipe, "scores": {"m": {"accuracy": planner.rng.random()}}})


def test_mutation_starts_from_an_ensemble_member() -> None:
    member = {"features": [{"type": "word", "weight": 1.0, "idf": True}], "classifier": {"type": "centroid"},
              "remove_stopwords": False}
    history = [{"recipe": {"ensemble": [member, member]}, "scores": {}, "confirmed_best": True}]
    assert "ensemble" not in _planner(1)._mutate(history, set(), False)


def test_mutation_plateau_raises(monkeypatch) -> None:
    monkeypatch.setattr(composer, "recipe_id", lambda recipe: "always-the-same")
    with pytest.raises(CycleBlocked):
        _planner()._mutate([], {"always-the-same"}, False)


def test_top_ensemble_needs_three_distinct_recipes() -> None:
    planner = _planner(3)
    tried: set[str] = set()
    history = []
    for i in range(3):
        recipe = planner._mutate(history, tried, False)
        tried.add(composer.recipe_id(recipe))
        history.append({"recipe": recipe, "scores": {"composed-x": {"accuracy": 0.5 + i / 10}}})
        if i < 2:
            assert planner._top_ensemble(history, tried, False, False) is None
    ensemble = planner._top_ensemble(history, tried, False, False)
    assert ensemble is not None and len(ensemble["ensemble"]) == 3
    tried.add(composer.recipe_id(ensemble))
    assert planner._top_ensemble(history, tried, False, False) is None


def test_saved_predictions_must_match_the_dataset(tmp_path, monkeypatch) -> None:
    from solaceo_autonomous import control_plane as cp
    monkeypatch.setattr(cp, "RUNS", tmp_path)
    planner = _planner()
    planner._texts, planner._truth = ["a", "b"], ["x", "y"]
    assert planner._predictions({"run_id": "missing"}) is None
    (tmp_path / "r1").mkdir()
    (tmp_path / "r1" / "cycle-report.json").write_text(json.dumps(
        {"stages": {"execute": {"cv_predictions": ["x"]}}}))
    assert planner._predictions({"run_id": "r1"}) is None
    (tmp_path / "r1" / "cycle-report.json").write_text(json.dumps(
        {"stages": {"execute": {"cv_predictions": ["x", "x"]}}}))
    assert planner._predictions({"run_id": "r1"}) == ["x", "x"]

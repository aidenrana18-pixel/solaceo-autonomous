"""composer recipe rules, text loading guards, and ensemble set-separation guards."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from solaceo_autonomous import composer, ensemble

BASE = {"features": [{"type": "word", "weight": 1.0, "idf": True}], "classifier": {"type": "centroid"}}


def _with(**over):
    recipe = json.loads(json.dumps(BASE))
    recipe.update(over)
    return recipe


@pytest.mark.parametrize("recipe", [
    {"ensemble": [BASE, BASE], "extra": 1},
    {"ensemble": [BASE]},
    {"ensemble": [BASE, {**BASE, "tune": True}]},
    _with(features=[]),
    _with(features=[{"type": "word", "weight": 1.0, "bogus": 1}]),
    _with(features=[{"type": "telepathy", "weight": 1.0}]),
    _with(features=[{"type": "word", "weight": 2.0}]),
    _with(features=[{"type": "word", "weight": 1.0, "idf": "yes"}]),
    _with(features=[{"type": "char", "weight": 1.0, "n": 9}]),
    _with(features=[{"type": "word", "weight": 0.5}, {"type": "word", "weight": 0.5}]),
    _with(classifier={"type": "oracle"}),
    _with(classifier={"type": "knn", "k": 20}),
    _with(features=[{"type": "keywords", "weight": 1.0}], classifier={"type": "naive_bayes"}),
    _with(remove_stopwords="yes"),
    _with(tune="yes"),
])
def test_invalid_recipes(recipe) -> None:
    with pytest.raises(composer.RecipeError):
        composer.validate_recipe(recipe)


def test_embedding_needs_the_model() -> None:
    with pytest.raises(composer.RecipeError, match="not available"):
        composer.validate_recipe(_with(features=[{"type": "embedding", "weight": 1.0}]), embeddings_available=False)


def test_text_loading_guards(tmp_path: Path, monkeypatch) -> None:
    with pytest.raises(ValueError, match="no turns"):
        composer._text_of({"turns": "x"}, "turns")
    with pytest.raises(ValueError, match="lacks text field"):
        composer._text_of({}, "text")
    assert composer._text_of({"turns": [["user", "a"], ["assistant", "b"], ["user", "c"]]}, "turns") \
        == composer.TURN_SEPARATOR.join(["a", "c"])
    data = tmp_path / "d.jsonl"
    data.write_text("\n".join(json.dumps({"text": f"t{i}", "label": "x", "g": "g1"}) for i in range(3)) + "\n\n")
    with pytest.raises(ValueError, match="at least four"):
        composer.load_examples(data, "label", "text")
    data.write_text(json.dumps({"text": "t"}) + "\n")
    with pytest.raises(ValueError, match="no string"):
        composer.load_examples(data, "label", "text")
    monkeypatch.setattr(composer, "MAX_RECORDS", 1)
    data.write_text("\n".join(json.dumps({"text": "t", "label": "x"}) for _ in range(3)) + "\n")
    with pytest.raises(ValueError, match="record limit"):
        composer.load_examples(data, "label", "text")


def test_single_fold_cannot_be_evaluated() -> None:
    recipe = composer.validate_recipe(BASE)
    with pytest.raises(ValueError, match="single fold"):
        composer._cv_predictions(recipe, ["a", "b"], ["x", "y"], ["k", "k"], None)


def test_ensemble_refuses_sealed_or_overlapping_sets() -> None:
    with pytest.raises(ValueError, match="sealed"):
        ensemble.evaluate(eval_sets=(ensemble.SEALED_SETS[0],))
    with pytest.raises(ValueError, match="must all differ"):
        ensemble.evaluate(eval_sets=("set-a",), calibration_sets=("set-a",), traffic_sets=())
    assert ensemble._percentile([], 0.95) is None

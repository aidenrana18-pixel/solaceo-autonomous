"""Pick the next recipe to try from the whole approved menu, using what past recipes scored.

The local model's own drafts tend to circle one corner of the menu: of the 20 recipes invented for the two
safety training sets, none of the 19 still readable in full used the ``embedding`` feature. This module ranks every recipe in a fixed
grid over the menu by an optimistic estimate (a Gaussian process with an upper confidence bound): high when
similar recipes did well, and high when nothing similar has been tried. So it covers the menu first and then
closes in on what works.

It only proposes recipes; ``composer.validate_recipe`` still checks each one. It sees development scores
only (the caller filters held-back ones out). Deterministic, standard library only.
"""
from __future__ import annotations

import math
from collections.abc import Iterator
from itertools import combinations
from typing import Any

from . import composer

BLOCKS: tuple[dict[str, Any], ...] = (
    {"type": "word"}, {"type": "word_bigram"}, {"type": "char", "n": 3}, {"type": "char", "n": 4},
    {"type": "embedding"}, {"type": "last_turn"}, {"type": "keywords"})
CLASSIFIERS: tuple[dict[str, Any], ...] = (
    {"type": "centroid"}, {"type": "knn", "k": 5}, {"type": "naive_bayes"}, {"type": "logreg"}, {"type": "linear_svm"})
MARGINS = (0.0, 0.1, 0.2)
SUPPORT = 0.4  # weight of the other blocks when one leads
NOISE = 0.05
OTHER_DATASET = 0.5  # how far a score on another dataset carries over
EXPLORE = 1.0


def menu(*, embeddings: bool, abstain: bool, multi_turn: bool) -> Iterator[dict[str, Any]]:
    """Every valid recipe on the grid: 1-3 blocks (equal weights, or one leading), classifier, margin."""
    blocks = [b for b in BLOCKS if (embeddings or b["type"] != "embedding")
              and (multi_turn or b["type"] != "last_turn")]  # on one-turn text last_turn is the same as word
    for size in (1, 2, 3):
        for chosen in combinations(blocks, size):
            leads: list[int | None] = [None] if size == 1 else [None, *range(size)]
            for lead in leads:
                features = [{**b, "weight": 1.0 if lead in (None, i) else SUPPORT,
                             "idf": b["type"] not in ("embedding", "keywords")} for i, b in enumerate(chosen)]
                for classifier in CLASSIFIERS:
                    for margin in MARGINS if abstain else (0.0,):
                        try:
                            yield composer.validate_recipe(
                                {"features": features, "classifier": classifier, "remove_stopwords": False,
                                 "abstain_margin": margin}, embeddings_available=embeddings, abstain_allowed=abstain)
                        except composer.RecipeError:
                            continue


def opening(*, embeddings: bool, abstain: bool) -> list[dict[str, Any]]:
    """The first tries on a dataset: every classifier once, on the broadest features the menu has."""
    broad = [BLOCKS[4], BLOCKS[0]] if embeddings else [BLOCKS[2], BLOCKS[0]]
    features = [{**b, "weight": 1.0, "idf": b["type"] != "embedding"} for b in broad]
    return [composer.validate_recipe({"features": features, "classifier": c, "remove_stopwords": False},
                                     embeddings_available=embeddings, abstain_allowed=abstain) for c in CLASSIFIERS]


Traits = tuple[dict[str, float], dict[str, float], float]


def _traits(recipe: dict[str, Any]) -> Traits:
    members = recipe.get("ensemble", [recipe])
    features: dict[str, float] = {}
    classifiers: dict[str, float] = {}
    for member in members:
        total = sum(f["weight"] for f in member["features"])
        for f in member["features"]:
            features[f["type"]] = features.get(f["type"], 0.0) + f["weight"] / total / len(members)
        kind = member["classifier"]["type"]
        classifiers[kind] = classifiers.get(kind, 0.0) + 1 / len(members)
    return features, classifiers, recipe.get("abstain_margin", 0.0)


def _near(a: dict[str, float], b: dict[str, float]) -> float:
    return math.exp(-sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in a.keys() | b.keys()))


def _similarity(a: Traits, b: Traits) -> float:
    """Features, classifier and margin each carry over on their own, and most when all three match."""
    parts = (_near(a[0], b[0]), _near(a[1], b[1]), math.exp(-5 * abs(a[2] - b[2])))
    return (sum(parts) + math.prod(parts)) / 4


def _cholesky(matrix: list[list[float]]) -> list[list[float]]:
    lower: list[list[float]] = []
    for i, row in enumerate(matrix):
        new: list[float] = []
        for j in range(i + 1):
            rest = row[j] - sum(x * y for x, y in zip(new, lower[j] if j < i else new, strict=False))
            new.append(math.sqrt(max(rest, 1e-9)) if i == j else rest / lower[j][j])
        lower.append(new)
    return lower


def _forward(lower: list[list[float]], values: list[float]) -> list[float]:
    out: list[float] = []
    for row, value in zip(lower, values, strict=True):
        out.append((value - sum(x * y for x, y in zip(row, out, strict=False))) / row[-1])
    return out


def suggest(scored: list[tuple[str, dict[str, Any], float]], dataset: str, tried: set[str], *,
            embeddings: bool, abstain: bool, multi_turn: bool) -> dict[str, Any] | None:
    """The most promising untried recipe for ``dataset``; None when the whole menu has been tried.

    ``scored`` holds (dataset, recipe, development score) for past recipes on any dataset. Scores are
    compared within their own dataset only, so an easy dataset does not make its recipes look good.
    """
    for recipe in opening(embeddings=embeddings, abstain=abstain):
        if composer.recipe_id(recipe) not in tried:
            return recipe
    by_dataset: dict[str, list[float]] = {}
    for name, _, score in scored:
        by_dataset.setdefault(name, []).append(score)
    scale = {}
    for name, values in by_dataset.items():
        mean = sum(values) / len(values)
        scale[name] = (mean, max(0.02, math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))))
    seen = [(name, _traits(recipe), (score - scale[name][0]) / scale[name][1]) for name, recipe, score in scored]

    def link(a: str, b: str) -> float:
        return 1.0 if a == b else OTHER_DATASET

    lower = _cholesky([[link(n1, n2) * _similarity(t1, t2) + (NOISE if i == j else 0.0)
                        for j, (n2, t2, _) in enumerate(seen)] for i, (n1, t1, _) in enumerate(seen)])
    targets = _forward(lower, [value for _, _, value in seen])
    best: tuple[float, str, dict[str, Any]] | None = None
    for recipe in menu(embeddings=embeddings, abstain=abstain, multi_turn=multi_turn):
        rid = composer.recipe_id(recipe)
        if rid in tried:
            continue
        traits = _traits(recipe)
        solved = _forward(lower, [link(dataset, name) * _similarity(traits, t) for name, t, _ in seen])
        mean = sum(x * y for x, y in zip(solved, targets, strict=True))
        spread = math.sqrt(max(0.0, 1.0 - sum(x * x for x in solved)))
        value = round(mean + EXPLORE * spread, 9)
        if best is None or (-value, len(recipe["features"]), rid) < (-best[0], len(best[2]["features"]), best[1]):
            best = (value, rid, recipe)
    return best[2] if best else None

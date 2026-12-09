"""composed_method_v1: run a text classifier that the planner invented, as data.

The planner invents a *recipe*: which features to extract, how to weight them, and which
classifier to use. A recipe is a small JSON object checked by ``validate_recipe``. It is
never code: this module is the only thing that executes, and it is fixed, reviewed and
approved once in ``policy.json``. Within that space the planner may try any recipe it
likes without per-recipe approval.

Evaluation is always done here, outside the planner's reach:

* cross-validation on the development dataset (leave-one-out up to 200 records, otherwise
  5-fold; grouped by ``pair_id`` too when the dataset has it), and
* optionally, train on the whole development set and score on held-back datasets. These
  scores are reported for humans and are hidden from the planner, so it cannot tune
  recipes to the held-back sets.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

FEATURE_TYPES = ("word", "word_bigram", "char", "embedding")
CLASSIFIER_TYPES = ("centroid", "knn", "naive_bayes")
_STOPWORDS = frozenset(
    ["a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "from", "has", "have", "i", "i'm", "im", "in", "is", "it", "its", "me", "my", "of", "on", "or", "so", "that", "the", "this", "to", "was", "we", "were", "with", "you", "your"]
)
_TOKEN = re.compile(r"[a-z0-9']+")
MAX_FOLD_RECORDS_LOO = 200
MAX_RECORDS = 100_000  # same limit as operations.MAX_RECORDS


def _macro_f1(truth: list[str], predicted: list[str]) -> float:
    """Same definition as operations._macro_f1 (kept here to avoid a circular import)."""
    scores = []
    for label in sorted(set(truth) | set(predicted)):
        tp = sum(t == p == label for t, p in zip(truth, predicted))
        fp = sum(p == label != t for t, p in zip(truth, predicted))
        fn = sum(t == label != p for t, p in zip(truth, predicted))
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        scores.append(2 * precision * recall / (precision + recall) if precision + recall else 0.0)
    return sum(scores) / len(scores)


class RecipeError(ValueError):
    pass


# --------------------------------------------------------------------------- recipe

RECIPE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "features": {"type": "array", "minItems": 1, "maxItems": 3, "items": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": list(FEATURE_TYPES)},
                "n": {"type": "integer", "minimum": 2, "maximum": 5},
                "weight": {"type": "number", "minimum": 0.1, "maximum": 1.0},
                "idf": {"type": "boolean"},
            },
            "required": ["type", "weight", "idf"],
            "additionalProperties": False,
        }},
        "classifier": {"type": "object", "properties": {
            "type": {"type": "string", "enum": list(CLASSIFIER_TYPES)},
            "k": {"type": "integer", "minimum": 1, "maximum": 9},
        }, "required": ["type"], "additionalProperties": False},
        "remove_stopwords": {"type": "boolean"},
    },
    "required": ["features", "classifier", "remove_stopwords"],
    "additionalProperties": False,
}


def validate_recipe(value: Any, *, embeddings_available: bool = True) -> dict[str, Any]:
    """Return a canonical recipe or raise RecipeError. Unknown keys are refused."""
    if not isinstance(value, dict) or set(value) - {"features", "classifier", "remove_stopwords"}:
        raise RecipeError("Recipe must have only features, classifier and remove_stopwords.")
    features = value.get("features")
    if not isinstance(features, list) or not 1 <= len(features) <= 3:
        raise RecipeError("Recipe needs 1 to 3 feature blocks.")
    clean_features = []
    for block in features:
        if not isinstance(block, dict) or set(block) - {"type", "n", "weight", "idf"}:
            raise RecipeError("Feature block has unknown keys.")
        kind = block.get("type")
        if kind not in FEATURE_TYPES:
            raise RecipeError(f"Unknown feature type: {kind!r}.")
        if kind == "embedding" and not embeddings_available:
            raise RecipeError("The embedding feature is not available on this machine.")
        weight = block.get("weight")
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not 0.1 <= weight <= 1.0:
            raise RecipeError("Feature weight must be between 0.1 and 1.0.")
        idf = block.get("idf", False)
        if not isinstance(idf, bool):
            raise RecipeError("idf must be true or false.")
        clean: dict[str, Any] = {"type": kind, "weight": round(float(weight), 2), "idf": idf and kind != "embedding"}
        if kind == "char":
            n = block.get("n", 3)
            if isinstance(n, bool) or not isinstance(n, int) or not 2 <= n <= 5:
                raise RecipeError("Character n-gram size must be 2 to 5.")
            clean["n"] = n
        clean_features.append(clean)
    if len(clean_features) == 1:
        clean_features[0]["weight"] = 1.0  # a lone block is normalised anyway; weight is meaningless
    if len({json.dumps(f, sort_keys=True) for f in clean_features}) != len(clean_features):
        raise RecipeError("Duplicate feature blocks.")
    classifier = value.get("classifier")
    if not isinstance(classifier, dict) or set(classifier) - {"type", "k"} or classifier.get("type") not in CLASSIFIER_TYPES:
        raise RecipeError("Classifier must be centroid, knn or naive_bayes.")
    clean_classifier: dict[str, Any] = {"type": classifier["type"]}
    if classifier["type"] == "knn":
        k = classifier.get("k", 3)
        if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= 9:
            raise RecipeError("knn k must be 1 to 9.")
        clean_classifier["k"] = k
    if classifier["type"] == "naive_bayes" and all(f["type"] == "embedding" for f in clean_features):
        raise RecipeError("naive_bayes needs at least one count feature.")
    stop = value.get("remove_stopwords", False)
    if not isinstance(stop, bool):
        raise RecipeError("remove_stopwords must be true or false.")
    return {"features": clean_features, "classifier": clean_classifier, "remove_stopwords": stop}


def recipe_id(recipe: dict[str, Any]) -> str:
    canonical = json.dumps(recipe, sort_keys=True, separators=(",", ":"))
    return "composed-" + hashlib.sha256(canonical.encode()).hexdigest()[:10]


def describe(recipe: dict[str, Any]) -> str:
    return json.dumps(recipe, sort_keys=True, separators=(",", ":"))


# --------------------------------------------------------------------------- features

def _words(text: str, stop: bool) -> list[str]:
    tokens = _TOKEN.findall(text.casefold())
    return [t for t in tokens if t not in _STOPWORDS] if stop else tokens


def _block_counts(text: str, block: dict[str, Any], stop: bool) -> Counter[str]:
    kind = block["type"]
    if kind == "word":
        return Counter(_words(text, stop))
    if kind == "word_bigram":
        words = _words(text, stop)
        return Counter(f"{a} {b}" for a, b in pairwise(words))
    n = block["n"]
    padded = f" {' '.join(_TOKEN.findall(text.casefold()))} "
    return Counter(padded[i:i + n] for i in range(max(0, len(padded) - n + 1)))


def _normalise(vector: dict[str, float]) -> dict[str, float]:
    norm = math.sqrt(sum(v * v for v in vector.values())) or 1.0
    return {k: v / norm for k, v in vector.items()}


class _Featuriser:
    """Fold-local featuriser: IDF is learned only from the training texts it is fitted on."""

    def __init__(self, recipe: dict[str, Any], embed: Callable[[str], list[float]] | None) -> None:
        self.recipe = recipe
        self.embed = embed
        self.idf: list[dict[str, float]] = []

    def fit(self, texts: list[str]) -> _Featuriser:
        stop = self.recipe["remove_stopwords"]
        self.idf = []
        for block in self.recipe["features"]:
            if block["type"] == "embedding" or not block["idf"]:
                self.idf.append({})
                continue
            df: Counter[str] = Counter()
            for text in texts:
                df.update(set(_block_counts(text, block, stop)))
            n = len(texts)
            self.idf.append({term: math.log((1 + n) / (1 + count)) + 1 for term, count in df.items()})
        return self

    def counts(self, text: str) -> Counter[str]:
        stop = self.recipe["remove_stopwords"]
        out: Counter[str] = Counter()
        for index, block in enumerate(self.recipe["features"]):
            if block["type"] != "embedding":
                out.update({f"{index}:{k}": v for k, v in _block_counts(text, block, stop).items()})
        return out

    def vector(self, text: str) -> dict[str, float]:
        stop = self.recipe["remove_stopwords"]
        combined: dict[str, float] = {}
        for index, block in enumerate(self.recipe["features"]):
            if block["type"] == "embedding":
                assert self.embed is not None
                raw = {str(d): v for d, v in enumerate(self.embed(text))}
            else:
                idf = self.idf[index]
                raw = {k: v * idf.get(k, 1.0) if block["idf"] else float(v)
                       for k, v in _block_counts(text, block, stop).items()}
            for key, value in _normalise(raw).items():
                combined[f"{index}:{key}"] = value * block["weight"]
        return _normalise(combined)


def _dot(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())


def _train(recipe: dict[str, Any], texts: list[str], labels: list[str],
           embed: Callable[[str], list[float]] | None) -> Callable[[str], str]:
    featuriser = _Featuriser(recipe, embed).fit(texts)
    kind = recipe["classifier"]["type"]
    if kind == "naive_bayes":
        totals: dict[str, Counter[str]] = {}
        for text, label in zip(texts, labels):
            totals.setdefault(label, Counter()).update(featuriser.counts(text))
        vocab = {term for counts in totals.values() for term in counts}
        priors = Counter(labels)
        sizes = {label: sum(c.values()) for label, c in totals.items()}

        def predict_nb(text: str) -> str:
            counts = featuriser.counts(text)
            scores = {}
            for label, label_counts in totals.items():
                score = math.log(priors[label] / len(labels))
                for term, count in counts.items():
                    score += count * math.log((label_counts[term] + 1) / (sizes[label] + len(vocab) + 1))
                scores[label] = score
            return min(scores, key=lambda label: (-scores[label], label))

        return predict_nb
    vectors = [featuriser.vector(t) for t in texts]
    if kind == "centroid":
        sums: dict[str, dict[str, float]] = {}
        for vector, label in zip(vectors, labels):
            acc = sums.setdefault(label, {})
            for k, v in vector.items():
                acc[k] = acc.get(k, 0.0) + v
        centroids = {label: _normalise(acc) for label, acc in sums.items()}

        def predict_centroid(text: str) -> str:
            vector = featuriser.vector(text)
            scores = {label: _dot(vector, c) for label, c in centroids.items()}
            return min(scores, key=lambda label: (-scores[label], label))

        return predict_centroid
    k = recipe["classifier"]["k"]

    def predict_knn(text: str) -> str:
        vector = featuriser.vector(text)
        nearest = sorted(((-_dot(vector, v), label) for v, label in zip(vectors, labels)))[:k]
        votes = Counter(label for _, label in nearest)
        best = max(votes.values())
        # Ties go to the label of the nearest neighbour among the tied labels.
        return next(label for _, label in nearest if votes[label] == best)

    return predict_knn


# --------------------------------------------------------------------------- data and evaluation

def _text_of(row: dict[str, Any], text_field: str) -> str:
    if text_field == "turns":
        turns = row.get("turns")
        if not isinstance(turns, list):
            raise ValueError("Record has no turns.")
        return " ".join(str(t[1]) for t in turns if isinstance(t, list) and len(t) == 2 and t[0] == "user")
    value = row.get(text_field)
    if not isinstance(value, str):
        raise ValueError(f"Record lacks text field {text_field!r}.")  # noqa: TRY004 - a data error, reported as a failed run
    return value


def load_examples(dataset: Path, label_field: str, text_field: str,
                  group_field: str | None = None) -> tuple[list[str], list[str], list[str] | None]:
    texts, labels, groups = [], [], []
    with dataset.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if number > MAX_RECORDS:
                raise ValueError("Dataset exceeds the operation record limit.")
            if not line.strip():
                continue
            row = json.loads(line)
            label = row.get(label_field)
            if not isinstance(label, str) or not label:
                raise ValueError(f"Record {number} has no string {label_field!r} label.")
            texts.append(_text_of(row, text_field))
            labels.append(label)
            groups.append(row.get(group_field) if group_field else None)
    if len(texts) < 4:
        raise ValueError("Need at least four records.")
    usable_groups = groups if group_field and all(isinstance(g, str) and g for g in groups) else None
    return texts, labels, usable_groups


def _cross_validate(recipe: dict[str, Any], texts: list[str], labels: list[str], keys: list[str],
                    embed: Callable[[str], list[float]] | None) -> dict[str, float]:
    truth, predicted = [], []
    for key in sorted(set(keys)):
        train = [i for i, k in enumerate(keys) if k != key]
        if not train:
            raise ValueError("A single fold holds every record; cannot evaluate.")
        predict = _train(recipe, [texts[i] for i in train], [labels[i] for i in train], embed)
        for i, k in enumerate(keys):
            if k == key:
                truth.append(labels[i])
                predicted.append(predict(texts[i]))
    return _score(truth, predicted)


def _score(truth: list[str], predicted: list[str]) -> dict[str, float]:
    accuracy = sum(t == p for t, p in zip(truth, predicted)) / len(truth)
    return {"accuracy": round(accuracy, 6), "macro_f1": round(_macro_f1(truth, predicted), 6)}


def _embedder(texts: list[str]) -> Callable[[str], list[float]]:
    from .operations import _encode

    unique = sorted(set(texts))
    table = dict(zip(unique, _encode(unique)))
    return lambda text: table[text]


def composed_method_v1(dataset: Path, *, recipe: dict[str, Any], label_field: str = "strategy",
                       text_field: str = "text", group_field: str = "pair_id",
                       holdout_datasets: tuple[str, ...] = (),
                       embed: Callable[[list[str]], Callable[[str], list[float]]] | None = None) -> dict[str, Any]:
    """Cross-validate one invented recipe; optionally score it on held-back datasets."""
    from . import control_plane as cp

    recipe = validate_recipe(recipe)
    model_id = recipe_id(recipe)
    texts, labels, groups = load_examples(dataset, label_field, text_field, group_field)
    holdouts = []
    for name in holdout_datasets:
        h_texts, h_labels, _ = load_examples(cp.DATASETS / f"{name}.jsonl", label_field, text_field)
        holdouts.append((name, h_texts, h_labels))
    needs_embedding = any(f["type"] == "embedding" for f in recipe["features"])
    all_texts = texts + [t for _, h, _ in holdouts for t in h]
    embed_fn = (embed or _embedder)(all_texts) if needs_embedding else None

    n = len(texts)
    keys = [str(i) for i in range(n)] if n <= MAX_FOLD_RECORDS_LOO else [str(i % 5) for i in range(n)]
    protocol = "leave-one-out" if n <= MAX_FOLD_RECORDS_LOO else "5-fold"
    models = {model_id: _cross_validate(recipe, texts, labels, keys, embed_fn)}
    if groups:
        models[model_id + "-grouped"] = _cross_validate(recipe, texts, labels, groups, embed_fn)
    if holdouts:
        predict = _train(recipe, texts, labels, embed_fn)
        for name, h_texts, h_labels in holdouts:
            models[f"{model_id}-heldback-{name}"] = _score(h_labels, [predict(t) for t in h_texts])
    method = (f"Invented recipe {describe(recipe)}; {protocol} on '{text_field}' -> '{label_field}' "
              f"over {n} records" + (f", grouped by {group_field}" if groups else "")
              + (f", held-back: {', '.join(holdout_datasets)}" if holdouts else "") + ". Pure Python, no network.")
    return {"model_id": model_id, "metrics": models[model_id], "models": models, "method": method[:500]}

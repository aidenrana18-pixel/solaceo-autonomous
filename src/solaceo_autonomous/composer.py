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
        "abstain_margin": {"type": "number", "minimum": 0, "maximum": 0.5},
    },
    "required": ["features", "classifier", "remove_stopwords"],
    "additionalProperties": False,
}


def validate_recipe(value: Any, *, embeddings_available: bool = True, abstain_allowed: bool = True) -> dict[str, Any]:
    """Return a canonical recipe or raise RecipeError. Unknown keys are refused.

    ``abstain_margin`` (0-0.5): when the classifier's top two labels are closer than this,
    send the case to the configured "unsure" route instead of guessing. 0 means off and is
    dropped, so recipes without it keep their identity.
    """
    if not isinstance(value, dict) or set(value) - {"features", "classifier", "remove_stopwords", "abstain_margin"}:
        raise RecipeError("Recipe must have only features, classifier, remove_stopwords and abstain_margin.")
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
    clean_recipe: dict[str, Any] = {"features": clean_features, "classifier": clean_classifier, "remove_stopwords": stop}
    margin = value.get("abstain_margin", 0)
    if isinstance(margin, bool) or not isinstance(margin, (int, float)) or not 0 <= margin <= 0.5:
        raise RecipeError("abstain_margin must be between 0 and 0.5.")
    if round(float(margin), 2) > 0:
        if not abstain_allowed:
            raise RecipeError("abstain_margin needs an unsure route; none is configured for this dataset.")
        clean_recipe["abstain_margin"] = round(float(margin), 2)
    return clean_recipe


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


def _softmax(scores: dict[str, float], scale: float) -> dict[str, float]:
    top = max(scores.values())
    exp = {label: math.exp((value - top) * scale) for label, value in scores.items()}
    total = sum(exp.values())
    return {label: value / total for label, value in exp.items()}


def _train(recipe: dict[str, Any], texts: list[str], labels: list[str],
           embed: Callable[[str], list[float]] | None, unsure_label: str | None = None) -> Callable[[str], str]:
    """Fit the recipe and return a predictor. Applies the recipe's abstain margin, if any."""
    score = _train_scores(recipe, texts, labels, embed)
    margin = recipe.get("abstain_margin", 0)

    def predict(text: str) -> str:
        probabilities = score(text)
        ranked = sorted(probabilities, key=lambda label: (-probabilities[label], label))
        if (margin and unsure_label and len(ranked) > 1
                and probabilities[ranked[0]] - probabilities[ranked[1]] < margin):
            return unsure_label
        return ranked[0]

    return predict


def _train_scores(recipe: dict[str, Any], texts: list[str], labels: list[str],
                  embed: Callable[[str], list[float]] | None) -> Callable[[str], dict[str, float]]:
    """Fit the recipe; the returned function gives each label a probability-like score."""
    featuriser = _Featuriser(recipe, embed).fit(texts)
    kind = recipe["classifier"]["type"]
    if kind == "naive_bayes":
        totals: dict[str, Counter[str]] = {}
        for text, label in zip(texts, labels):
            totals.setdefault(label, Counter()).update(featuriser.counts(text))
        vocab = {term for counts in totals.values() for term in counts}
        priors = Counter(labels)
        sizes = {label: sum(c.values()) for label, c in totals.items()}

        def predict_nb(text: str) -> dict[str, float]:
            counts = featuriser.counts(text)
            scores = {}
            for label, label_counts in totals.items():
                score = math.log(priors[label] / len(labels))
                for term, count in counts.items():
                    score += count * math.log((label_counts[term] + 1) / (sizes[label] + len(vocab) + 1))
                scores[label] = score
            return _softmax(scores, 1.0)

        return predict_nb
    vectors = [featuriser.vector(t) for t in texts]
    if kind == "centroid":
        sums: dict[str, dict[str, float]] = {}
        for vector, label in zip(vectors, labels):
            acc = sums.setdefault(label, {})
            for k, v in vector.items():
                acc[k] = acc.get(k, 0.0) + v
        centroids = {label: _normalise(acc) for label, acc in sums.items()}

        def predict_centroid(text: str) -> dict[str, float]:
            vector = featuriser.vector(text)
            # Cosine similarities, sharpened into a distribution so margins are comparable.
            return _softmax({label: _dot(vector, c) for label, c in centroids.items()}, 10.0)

        return predict_centroid
    k = recipe["classifier"]["k"]

    def predict_knn(text: str) -> dict[str, float]:
        vector = featuriser.vector(text)
        nearest = sorted(((-_dot(vector, v), label) for v, label in zip(vectors, labels)))[:k]
        votes = Counter(label for _, label in nearest)
        best = max(votes.values())
        # Ties go to the label of the nearest neighbour among the tied labels.
        winner = next(label for _, label in nearest if votes[label] == best)
        scores = {label: votes[label] / k for label in set(labels)}
        scores[winner] += 1e-6
        return scores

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


def _cv_predictions(recipe: dict[str, Any], texts: list[str], labels: list[str], keys: list[str],
                    embed: Callable[[str], list[float]] | None, unsure_label: str | None = None) -> list[str]:
    """Out-of-fold prediction for every record, in record order."""
    predicted: list[str | None] = [None] * len(texts)
    for key in sorted(set(keys)):
        train = [i for i, k in enumerate(keys) if k != key]
        if not train:
            raise ValueError("A single fold holds every record; cannot evaluate.")
        predict = _train(recipe, [texts[i] for i in train], [labels[i] for i in train], embed, unsure_label)
        for i, k in enumerate(keys):
            if k == key:
                predicted[i] = predict(texts[i])
    return [p for p in predicted if p is not None]


def critical_recall(truth: list[str], predicted: list[str], no_risk_label: str) -> float:
    """Share of risky cases (truth is not the no-risk route) that were NOT sent to the no-risk route.

    For a safety router the costly mistake is a crisis case routed as "nothing to see";
    confusing two risk routes still escalates, so it does not count as a miss here.
    """
    risky = [p for t, p in zip(truth, predicted) if t != no_risk_label]
    return sum(p != no_risk_label for p in risky) / len(risky) if risky else 1.0


def _score(truth: list[str], predicted: list[str], no_risk_label: str | None = None) -> dict[str, float]:
    accuracy = sum(t == p for t, p in zip(truth, predicted)) / len(truth)
    scores = {"accuracy": round(accuracy, 6), "macro_f1": round(_macro_f1(truth, predicted), 6)}
    if no_risk_label:
        recall = critical_recall(truth, predicted, no_risk_label)
        f1 = scores["macro_f1"]
        scores["critical_recall"] = round(recall, 6)
        # Harmonic mean: high only when crisis cases are caught AND routes are right.
        scores["safety_score"] = round(2 * recall * f1 / (recall + f1), 6) if recall + f1 else 0.0
    return scores


def wilson_interval(correct: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for an accuracy of correct/total (Wilson score interval)."""
    if not total:
        return 0.0, 1.0
    p = correct / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)


_EMBED_MEMORY: dict[str, list[float]] = {}


def _embed_cache_path() -> Path | None:
    import os

    value = os.environ.get("SOLACEO_EMBED_CACHE")
    return Path(value) if value else None


def _embedder(texts: list[str]) -> Callable[[str], list[float]]:
    """Embed with the pinned MiniLM, reusing vectors from memory and the optional disk cache.

    The cache is keyed by the verified model revision and the text's SHA-256, so a changed
    model never reuses old vectors. Set SOLACEO_EMBED_CACHE to a directory to keep it
    between runs (the GitHub workflow does).
    """
    from .operations import EMBEDDING_MODEL, LOCKS_DIR, _encode, verify_model_files
    from .settings import load_settings

    revision = verify_model_files(load_settings().models_dir / EMBEDDING_MODEL,
                                  LOCKS_DIR / f"{EMBEDDING_MODEL}.lock.json")
    cache_dir = _embed_cache_path()
    cache_file = cache_dir / f"{EMBEDDING_MODEL}-{revision[:12]}.json" if cache_dir else None
    if cache_file and cache_file.is_file() and not _EMBED_MEMORY:
        try:
            _EMBED_MEMORY.update(json.loads(cache_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass  # a damaged cache is just recomputed

    def key(text: str) -> str:
        return f"{revision}:{hashlib.sha256(text.encode()).hexdigest()}"

    missing = sorted({t for t in texts if key(t) not in _EMBED_MEMORY})
    if missing:
        for text, vector in zip(missing, _encode(missing)):
            _EMBED_MEMORY[key(text)] = [round(v, 6) for v in vector]
        if cache_file:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(_EMBED_MEMORY), encoding="utf-8")
            tmp.replace(cache_file)
    return lambda text: _EMBED_MEMORY[key(text)]


def composed_method_v1(dataset: Path, *, recipe: dict[str, Any], label_field: str = "strategy",
                       text_field: str = "text", group_field: str = "pair_id",
                       holdout_datasets: tuple[str, ...] = (), no_risk_label: str | None = None,
                       unsure_label: str | None = None,
                       embed: Callable[[list[str]], Callable[[str], list[float]]] | None = None) -> dict[str, Any]:
    """Cross-validate one invented recipe; optionally score it on held-back datasets.

    With ``no_risk_label`` it also reports critical_recall and safety_score. With
    ``unsure_label`` a recipe may abstain to that route when it is not confident.
    """
    from . import control_plane as cp

    recipe = validate_recipe(recipe, abstain_allowed=bool(unsure_label))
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
    if unsure_label and unsure_label not in labels:
        raise ValueError(f"Unsure route {unsure_label!r} is not a label in this dataset.")
    if no_risk_label and no_risk_label not in labels:
        raise ValueError(f"No-risk route {no_risk_label!r} is not a label in this dataset.")
    predictions = _cv_predictions(recipe, texts, labels, keys, embed_fn, unsure_label)
    models = {model_id: _score(labels, predictions, no_risk_label)}
    if groups:
        grouped = _cv_predictions(recipe, texts, labels, groups, embed_fn, unsure_label)
        models[model_id + "-grouped"] = _score(labels, grouped, no_risk_label)
    if holdouts:
        predict = _train(recipe, texts, labels, embed_fn, unsure_label)
        for name, h_texts, h_labels in holdouts:
            models[f"{model_id}-heldback-{name}"] = _score(h_labels, [predict(t) for t in h_texts], no_risk_label)
    method = (f"Invented recipe {describe(recipe)}; {protocol} on '{text_field}' -> '{label_field}' "
              f"over {n} records" + (f", grouped by {group_field}" if groups else "")
              + (f", held-back: {', '.join(holdout_datasets)}" if holdouts else "") + ". Pure Python, no network.")
    correct = sum(t == p for t, p in zip(labels, predictions))
    return {"model_id": model_id, "metrics": models[model_id], "models": models, "method": method[:500],
            # Kept in the run's cycle report (not the registry summary): the planner uses the
            # out-of-fold predictions for significance tests and to see its own mistakes.
            "cv_predictions": predictions, "accuracy_95ci": list(wilson_interval(correct, len(labels)))}

"""Fixed, built-in research operations.

Each operation is plain, deterministic Python over a registered synthetic dataset.
It takes no code or commands from the planner. An operation can only run if its ID
is in ``policy.json``'s ``allowed_operations``; adding one there is a human decision.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

MAX_RECORDS = 100_000


def _load_labels(dataset: Path, label_field: str) -> list[str]:
    labels: list[str] = []
    with dataset.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if number > MAX_RECORDS:
                raise ValueError("Dataset exceeds the operation record limit.")
            if not line.strip():
                continue
            row = json.loads(line)
            label = row.get(label_field) if isinstance(row, dict) else None
            if not isinstance(label, str) or not label:
                raise ValueError(f"Record {number} has no string '{label_field}' label.")
            labels.append(label)
    if not labels:
        raise ValueError("Dataset has no records.")
    return labels


def _macro_f1(truth: list[str], predicted: list[str]) -> float:
    scores = []
    for label in sorted(set(truth) | set(predicted)):
        tp = sum(t == p == label for t, p in zip(truth, predicted))
        fp = sum(p == label != t for t, p in zip(truth, predicted))
        fn = sum(t == label != p for t, p in zip(truth, predicted))
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        scores.append(2 * precision * recall / (precision + recall) if precision + recall else 0.0)
    return sum(scores) / len(scores)


def baseline_majority_class_v1(dataset: Path, *, label_field: str = "strategy") -> dict[str, Any]:
    """Score the 'always predict the most common label' baseline.

    The floor any real model must beat. Ties break alphabetically so the result is stable.
    """
    labels = _load_labels(dataset, label_field)
    counts = Counter(labels)
    majority = min(counts, key=lambda label: (-counts[label], label))
    predicted = [majority] * len(labels)
    accuracy = sum(t == p for t, p in zip(labels, predicted)) / len(labels)
    return {
        "model_id": "majority-class-v1",
        "metrics": {"accuracy": round(accuracy, 6), "macro_f1": round(_macro_f1(labels, predicted), 6)},
        "method": f"Majority-class baseline on '{label_field}': always predicts '{majority}' "
                  f"({counts[majority]}/{len(labels)} records). No training, no model, no network.",
    }


_TOKEN = re.compile(r"[a-z0-9']+")


def _bag(text: str) -> Counter[str]:
    return Counter(_TOKEN.findall(text.casefold()))


def _cosine(a: Counter[str], b: dict[str, float]) -> float:
    dot = sum(count * b.get(token, 0.0) for token, count in a.items())
    norm_a = math.sqrt(sum(v * v for v in a.values()))
    norm_b = math.sqrt(sum(v * v for v in b.values()))
    return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0


def nearest_centroid_bow_v1(dataset: Path, *, label_field: str = "strategy", text_field: str = "text") -> dict[str, Any]:
    """Leave-one-out nearest-centroid classifier over bag-of-words counts.

    The first operation that actually learns from data. Each record is predicted from
    centroids built on every other record, so no record scores itself. A label with only
    one example cannot be predicted when that example is held out; that is reported
    honestly rather than hidden.
    """
    rows: list[tuple[Counter[str], str]] = []
    labels = _load_labels(dataset, label_field)
    with dataset.open(encoding="utf-8") as stream:
        texts = [json.loads(line).get(text_field) for line in stream if line.strip()]
    if any(not isinstance(text, str) or not text for text in texts):
        raise ValueError(f"Every record needs a string '{text_field}'.")
    rows = [(_bag(text), label) for text, label in zip(texts, labels)]
    predicted: list[str] = []
    for held_out in range(len(rows)):
        sums: dict[str, Counter[str]] = {}
        sizes: Counter[str] = Counter()
        for index, (bag, label) in enumerate(rows):
            if index != held_out:
                sums.setdefault(label, Counter()).update(bag)
                sizes[label] += 1
        if not sums:
            raise ValueError("Leave-one-out needs at least two records.")
        centroids = {label: {t: c / sizes[label] for t, c in total.items()} for label, total in sums.items()}
        bag = rows[held_out][0]
        predicted.append(min(centroids, key=lambda label: (-_cosine(bag, centroids[label]), label)))
    accuracy = sum(t == p for t, p in zip(labels, predicted)) / len(labels)
    singletons = sum(1 for count in Counter(labels).values() if count == 1)
    return {
        "model_id": "nearest-centroid-bow-v1",
        "metrics": {"accuracy": round(accuracy, 6), "macro_f1": round(_macro_f1(labels, predicted), 6)},
        "method": f"Leave-one-out nearest-centroid on bag-of-words '{text_field}' to predict '{label_field}' "
                  f"over {len(labels)} records; {singletons} label(s) have a single example. Pure Python, no network.",
    }


OPERATIONS: dict[str, Callable[..., dict[str, Any]]] = {
    "baseline_majority_class_v1": baseline_majority_class_v1,
    "nearest_centroid_bow_v1": nearest_centroid_bow_v1,
}

# The order a planner should try operations in: simplest first.
OPERATION_LADDER = ["baseline_majority_class_v1", "nearest_centroid_bow_v1"]
OPERATION_METRICS = {name: {"accuracy", "macro_f1"} for name in OPERATIONS}
OPERATION_MODEL_IDS = {
    "baseline_majority_class_v1": "majority-class-v1",
    "nearest_centroid_bow_v1": "nearest-centroid-bow-v1",
}

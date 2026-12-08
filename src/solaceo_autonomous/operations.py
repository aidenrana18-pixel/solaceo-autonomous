"""Fixed, built-in research operations.

Each operation is plain, deterministic Python over a registered synthetic dataset.
It takes no code or commands from the planner. An operation can only run if its ID
is in ``policy.json``'s ``allowed_operations``; adding one there is a human decision.
"""
from __future__ import annotations

import json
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


OPERATIONS: dict[str, Callable[..., dict[str, Any]]] = {
    "baseline_majority_class_v1": baseline_majority_class_v1,
}

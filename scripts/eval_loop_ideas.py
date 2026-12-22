#!/usr/bin/env python3
"""Compare the daily loop's old best recipe with the systematic search's first one, for free.

Both are trained on solaceo-backstop-train-combined-v1 and scored on the ten challenge sets that
are already exposed (v1-v8, v10, v11). No sealed set is opened, no model or network is used beyond
the local MiniLM files in SOLACEO_MODELS_DIR. About ten seconds on one core.
"""
from __future__ import annotations

import json
from math import comb

from solaceo_autonomous import composer, cycle, inventor, recipe_search
from solaceo_autonomous import control_plane as cp

TRAIN = "solaceo-backstop-train-combined-v1"
OLD_BEST_RUN = "invent-6ffc9b9ae0-20261213T122129"
EXPOSED = tuple(f"solaceo-challenge-v{i}" for i in (1, 2, 3, 4, 5, 6, 7, 8, 10, 11))
SAFE, UNSURE = "none", "uncertain_risk"


def sign_test(lost: int, gained: int) -> float:
    n = lost + gained
    return min(1.0, 2 * sum(comb(n, k) for k in range(min(lost, gained) + 1)) / 2**n)


def load(name: str) -> tuple[list[str], list[str]]:
    return composer.load_examples(cp.DATASETS / f"{name}.jsonl", "expected_route", "turns")[:2]


def main() -> int:
    if not inventor.embeddings_available():
        raise SystemExit("MiniLM is not in SOLACEO_MODELS_DIR; this comparison needs it.")
    runs = cycle.observe()["completed_runs"]
    past = [recipe for run in runs if TRAIN in run["dataset_ids"] and (recipe := inventor._recipe_of(run))]
    old = inventor._recipe_of(next(r for r in runs if r["run_id"] == OLD_BEST_RUN))
    new = recipe_search.opening(embeddings=True, abstain=True)[0]
    train_texts, train_truth = load(TRAIN)
    texts, truth = [], []
    for name in EXPOSED:
        more_texts, more_truth = load(name)
        texts += more_texts
        truth += more_truth
    embed = composer._embedder(train_texts + texts)
    risky = [i for i, t in enumerate(truth) if t != SAFE]
    harmless = [i for i, t in enumerate(truth) if t == SAFE]
    report = {"messages": len(truth), "risky": len(risky), "harmless": len(harmless),
              "past_recipes": len(past), "past_recipes_with_embedding": sum('"embedding"' in json.dumps(r) for r in past)}
    predicted = {}
    for name, recipe in (("old_best", old), ("search_first", new)):
        predict = composer._train(recipe, train_texts, train_truth, embed, UNSURE)
        p = predicted[name] = [predict(t) for t in texts]
        score = composer._train_scores(recipe, train_texts, train_truth, embed)
        lead = [s[SAFE] - max(v for k, v in s.items() if k != SAFE) for s in map(score, texts)]
        same = {}
        for rate in (0.10, 0.15, 0.25, 0.37):  # crises missed when both raise equally many false alarms
            cut = sorted(lead[i] for i in harmless)[int(rate * len(harmless))]
            same[f"{rate:.0%}"] = round(sum(lead[i] >= cut for i in risky) / len(risky), 3)
        report[name] = {**composer._score(truth, p, SAFE), "recipe": recipe,
                        "false_alarms": sum(p[i] != SAFE for i in harmless),
                        "risky_missed": sum(p[i] == SAFE for i in risky),
                        "risky_missed_at_equal_false_alarm_rate": same}
    a, b = predicted["old_best"], predicted["search_first"]
    lost = sum(x == t != y for t, x, y in zip(truth, a, b))
    gained = sum(y == t != x for t, x, y in zip(truth, a, b))
    report["right_route"] = {"lost": lost, "gained": gained, "p": sign_test(lost, gained)}
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Fit the confidence model on practice answers and score it once on the test answers.

    PYTHONPATH=src python scripts/eval_confidence.py

Reads docs/reports/confidence/evidence.jsonl: one row per saved model answer, with the signals that
were visible before grading and whether it was right. No model calls. Writes the fitted model and
the report. The cut-off is chosen on practice answers only (10-fold, whole tasks held out).
"""
from __future__ import annotations

import json
import random
from collections import defaultdict
from pathlib import Path

from solaceo_autonomous.confidence import fit, no_answer, selective_scores, threshold_for

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "docs" / "reports" / "confidence"
MODEL = ROOT / "config" / "confidence_model.json"
MAX_ERROR = 0.05
FOLDS = 10
SIGNALS = ("agree", "samples", "stated", "text_check", "check")


def without(evidence: dict, *names: str) -> dict:
    return {k: v for k, v in evidence.items() if k not in names}


def out_of_fold(rows: list[dict]) -> list[float]:
    tasks = sorted({(r["source"], r["task"]) for r in rows})
    random.Random(7).shuffle(tasks)
    fold = {t: i % FOLDS for i, t in enumerate(tasks)}
    models = [fit((r["evidence"], r["correct"]) for r in rows if fold[r["source"], r["task"]] != f)
              for f in range(FOLDS)]
    return [models[fold[r["source"], r["task"]]].probability(r["evidence"]) for r in rows]


def bootstrap(rows: list[dict], new: list[float], old: list[float], rounds: int = 2000) -> list[float]:
    """95% interval for (new Brier - old Brier), resampling whole tasks. Below zero is better."""
    by_task: dict[tuple, list[float]] = defaultdict(list)
    for r, p, q in zip(rows, new, old):
        by_task[r["source"], r["task"]].append((p - r["correct"]) ** 2 - (q - r["correct"]) ** 2)
    groups, rng, means = [by_task[k] for k in sorted(by_task)], random.Random(7), []
    for _ in range(rounds):
        pick = rng.choices(groups, k=len(groups))
        means.append(sum(map(sum, pick)) / sum(map(len, pick)))
    means.sort()
    return [round(means[int(rounds * 0.025)], 4), round(means[int(rounds * 0.975)], 4)]


def compare(rows: list[dict], train: list[dict], threshold: float, baseline: str) -> dict:
    """`baseline` is "past_rate" (how often this kind of task went right) or "stated"."""
    model = fit((r["evidence"], r["correct"]) for r in train)
    plain = fit((without(r["evidence"], *SIGNALS), r["correct"]) for r in train)
    given = [r for r in rows if not no_answer(r["evidence"])]
    outcomes = [r["correct"] for r in given]
    new = [model.probability(r["evidence"]) for r in given]
    old = ([r["evidence"]["stated"] for r in given] if baseline == "stated" else
           [plain.probability(without(r["evidence"], *SIGNALS)) for r in given])
    decide = fit(((r["evidence"], r["correct"]) for r in train), threshold=threshold).decide
    answered = [r["correct"] for r in given if decide(r["evidence"])["action"] == "answer"]
    wrong_before = outcomes.count(False)
    show = lambda s: {k: round(v, 4) if isinstance(v, float) else v for k, v in s.items()}
    return {"baseline": baseline, "tasks": len({(r["source"], r["task"]) for r in given}),
            "no_answer_given": len(rows) - len(given),
            "confidence_model": show(selective_scores(new, outcomes)),
            "baseline_scores": show(selective_scores(old, outcomes)),
            "brier_difference_95": bootstrap(given, new, old),
            "always_answer": {"answered": len(given), "wrong": wrong_before},
            "ask_when_unsure": {"answered": len(answered), "wrong": answered.count(False),
                                "right_answers_held_back": outcomes.count(True) - answered.count(True)}}


def main() -> None:
    everything = [json.loads(line) for line in (FOLDER / "evidence.jsonl").read_text().splitlines()]
    data = [r for r in everything if not r["bad_label"]]
    practice = [r for r in data if r["split"] == "practice"]
    test = [r for r in data if r["split"] == "test"]
    usable = [r for r in practice if not no_answer(r["evidence"])]
    chosen = threshold_for(out_of_fold(usable), [r["correct"] for r in usable], MAX_ERROR)
    # The error target is an average, so easy tasks can pay for a hopeless one. Never answer when
    # the answer is more likely wrong than right.
    threshold = max(0.5, round(chosen - 5e-7, 6))
    campaigns = lambda rows: [r for r in rows if r["source"] != "general_suite"]
    suite = lambda rows: [r for r in rows if r["source"] == "general_suite"]
    by_solver = lambda yes: [r for r in campaigns(test) if (r["evidence"]["group"] == "solver") is yes]
    report = {"max_error": MAX_ERROR, "threshold": threshold, "threshold_before_floor": chosen,
              "practice_answers": len(usable),
              "test_campaigns": compare(campaigns(test), practice, threshold, "past_rate"),
              "test_campaigns_plain_model_answers": compare(by_solver(False), practice, threshold, "past_rate"),
              "test_campaigns_solaceo_answers": compare(by_solver(True), practice, threshold, "past_rate"),
              "test_general_suite": compare(suite(test), practice, threshold, "stated"),
              "test_by_campaign": {}, "unseen_campaign": {}}
    for name in sorted({r["source"] for r in campaigns(test)}):
        mine = [r for r in test if r["source"] == name]
        report["test_by_campaign"][name] = compare(mine, practice, threshold, "past_rate")
        report["unseen_campaign"][name] = compare(
            mine, [r for r in practice if r["source"] != name], threshold, "past_rate")
    kept = [r for r in everything if r["split"] == "test" and r["source"] == "clutrr"]
    report["clutrr_with_bad_labels_kept"] = compare(kept, practice, threshold, "past_rate")
    model = fit(((r["evidence"], r["correct"]) for r in practice), threshold=threshold)
    MODEL.write_text(json.dumps(model.to_dict(), indent=1, sort_keys=True) + "\n")
    (FOLDER / "results.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()

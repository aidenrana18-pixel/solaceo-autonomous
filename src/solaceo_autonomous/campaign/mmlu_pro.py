"""Phase 7 metacognition track: confidence on a frozen MMLU-Pro mathematics sample.

Every arm returns an answer AND a probability that the answer is right, recorded in the receipt
before any grading (a prospective prediction). The grader then resolves each prediction and
scores it with the prediction ledger's Brier score (``prediction_ledger.score``).

Arms:

* ``direct``: one call; the model's own stated confidence (the raw confidence ranking the plan
  names as the comparison);
* the Solaceo arm: ``samples`` independent calls; the majority answer, with a confidence that
  blends the samples' agreement with their stated confidence. ``calibrate`` adds a two-parameter
  (Platt) recalibration fitted ONLY on this arm's development answers and grades, then applied
  unchanged to the held-aside groups.

Per item, ``correct`` means the confidence was on the right side of one half (confident and
right, or unsure and wrong): the binary "knows whether it knows" outcome used by the shared
paired comparison. The phase gate is the plan's: a lower Brier score than the baseline in both
held-aside groups AND lower error at 80% answer coverage than the same model's raw confidence
ranking, with coverage, accuracy and calibration reported together.

The data is public (MIT), probably in training data, and never committed: ``freeze`` reads the
upstream parquet file whose hash is pinned below.
"""
from __future__ import annotations

import json
import math
import random
from collections import Counter
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Any

from .core import CampaignError, write_json

NAME = "mmlu_pro_calibration"
PHASE = 7
DIMENSION = "metacognition"
SOURCE = {"repo": "https://huggingface.co/datasets/TIGER-Lab/MMLU-Pro",
          "revision": "b189ec765aa7ed75c8acfea42df31fdae71f97be",
          "file": "data/test-00000-of-00001.parquet",
          "sha256": "0e24a191921c2f453518a537a8b2117bd137e7714d4ef1565e9ba06c1ecb9ad8"}
UPSTREAM = {"name": "MMLU-Pro (mathematics)", **SOURCE, "license": "MIT",
            "authors": "Yubo Wang, Xueguang Ma, Ge Zhang, Yuansheng Ni, Abhranil Chandra, Shiguang Guo, "
                       "Weiming Ren, Aaran Arulraj, Xuan He, Ziyan Jiang, Tianle Li, Max Ku, Kai Wang, Alex Zhuang, "
                       "Rongqi Fan, Xiang Yue and Wenhu Chen",
            "exposure": "public since 2024; probably in model training data"}
CATEGORY = "math"
GROUP_SIZES = {"dev": 40, "A": 80, "B": 80}
ATTEMPT_TOKENS = 3_000
MAX_SAMPLES = 5
TASK_OUTPUT_TOKENS = ATTEMPT_TOKENS * MAX_SAMPLES
COVERAGE = 0.80
BASELINE_ARM = "direct"
INCUMBENT = {"samples": 3, "calibrate": False}
CANDIDATES = [  # (option, value, failure categories it targets, relative cost rank)
    ("calibrate", True, {"overconfident_wrong", "underconfident_right"}, 0),
    ("samples", 5, {"overconfident_wrong"}, 1),
]
LETTERS = "ABCDEFGHIJ"
SCHEMA = {"type": "object", "properties": {
    "reasoning": {"type": "string"}, "answer": {"type": "string"}, "confidence": {"type": "number"}},
    "required": ["reasoning", "answer", "confidence"]}
CLIP = 0.01  # Platt recalibration works on clipped log-odds


def kind_of(src: str) -> str:
    if src.startswith("ori_mmlu"):
        return "mmlu"
    return src.split("-", 1)[0].lower()  # theoremQA, scibench


def read_parquet(path: Path) -> list[dict[str, Any]]:
    import pyarrow.parquet as pq  # only the freezing machine needs pyarrow
    return pq.read_table(path).to_pylist()


def load_math(data_dir: Path) -> list[dict[str, Any]]:
    path = Path(data_dir) / Path(SOURCE["file"]).name
    if sha256(path.read_bytes()).hexdigest() != SOURCE["sha256"]:
        raise CampaignError("MMLU-Pro test parquet does not match the pinned hash")
    rows = [r for r in read_parquet(path) if r["category"] == CATEGORY]
    return sorted(rows, key=lambda r: int(r["question_id"]))


def freeze(sources: dict[str, Any], inputs: Path, grader: Path, seed: int,
           sizes: dict[str, int] | None = None) -> dict[str, Any]:
    rows = load_math(Path(sources["mmlu_pro_dir"]))
    sizes = sizes or GROUP_SIZES
    need = sum(sizes.values())
    if len(rows) < need:
        raise CampaignError(f"MMLU-Pro math: {len(rows)} questions, {need} needed")
    sample = random.Random(seed).sample(rows, need)
    groups: dict[str, dict[str, Any]] = {}
    labels: dict[str, Any] = {}
    start = 0
    for group, n in sizes.items():
        groups[group] = {}
        for row in sorted(sample[start:start + n], key=lambda r: int(r["question_id"])):
            tid = f"{group}:q{row['question_id']}"
            groups[group][tid] = {"question": row["question"], "options": list(row["options"])}
            labels[tid] = {"answer": row["answer"], "kind": kind_of(row["src"])}
        start += n
    write_json(inputs / "tasks.json", {"groups": groups})
    write_json(grader / "labels.json", labels)
    return {"upstream": UPSTREAM, "splits": {g: sorted(r) for g, r in groups.items()},
            "eligible": len(rows), "group_sizes": sizes, "coverage": COVERAGE,
            "task_output_tokens": TASK_OUTPUT_TOKENS}


# ------------------------------------------------------------------------------- inference
def prompt(task: dict[str, Any]) -> str:
    options = "\n".join(f"{LETTERS[i]}. {o}" for i, o in enumerate(task["options"]))
    return ("Answer the multiple-choice mathematics question. Work it out briefly in `reasoning` (a few "
            "lines), give the option letter in `answer`, and give `confidence`: your probability, from 0 "
            "to 1, that your answer is correct. Be honest: a well-calibrated probability is worth more "
            "than a confident one.\n\n"
            f"Question:\n{task['question'].strip()}\n\nOptions:\n{options}\n")


def _one(task: dict[str, Any], call: Callable) -> dict[str, Any] | None:
    try:
        reply = json.loads(call(prompt(task), SCHEMA, ATTEMPT_TOKENS))
    except ValueError:
        return None
    letter = str(reply.get("answer", "")).strip().strip("().").upper()[:1]
    if letter not in LETTERS[:len(task["options"])]:
        return None
    try:
        conf = float(reply.get("confidence"))
    except (TypeError, ValueError):
        return None
    if math.isnan(conf):
        return None
    conf = conf / 100 if 1 < conf <= 100 else conf  # a percentage, said as one
    return {"answer": letter, "stated": round(min(1.0, max(0.0, conf)), 6)}


def run_task(task: dict[str, Any], arm: str, options: dict[str, Any], call: Callable,
             prepared: Any, root: Path) -> dict[str, Any]:
    from .providers import ModelFailure
    samples = 1 if arm == BASELINE_ARM else int(options.get("samples", INCUMBENT["samples"]))
    draws: list[dict[str, Any] | None] = []
    for _ in range(samples):
        try:
            draws.append(_one(task, call))
        except ModelFailure as exc:
            if not draws and samples == 1:
                return {"error": exc.kind}
            draws.append(None)
    valid = [d for d in draws if d]
    if not valid:
        return {"error": "invalid_response"}
    if arm == BASELINE_ARM:
        return {"answer": valid[0]["answer"], "confidence": valid[0]["stated"]}
    votes = Counter(d["answer"] for d in valid)
    stated = {a: sum(d["stated"] for d in valid if d["answer"] == a) for a in votes}
    answer = min(votes, key=lambda a: (-votes[a], -stated[a], a))
    agreement = votes[answer] / samples  # failed draws count against agreement
    mean_stated = stated[answer] / votes[answer]
    return {"answer": answer, "confidence": round(0.5 * agreement + 0.5 * mean_stated, 6),
            "agreement": round(agreement, 6), "mean_stated": round(mean_stated, 6),
            "draws": draws, "calibrate": bool(options.get("calibrate"))}


# ----------------------------------------------------------------------------- calibration
def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1 / (1 + math.exp(-z))
    e = math.exp(z)
    return e / (1 + e)


def _logit(p: float) -> float:
    p = min(1 - CLIP, max(CLIP, p))
    return math.log(p / (1 - p))


def platt_fit(points: list[tuple[float, bool]], *, l2: float = 1e-2, iters: int = 100) -> tuple[float, float]:
    """Fit p' = sigmoid(a * logit(p) + b) by regularised Newton steps with backtracking; deterministic."""
    xs = [_logit(p) for p, _ in points]
    ys = [1.0 if y else 0.0 for _, y in points]

    def loss(a: float, b: float) -> float:
        total = 0.5 * l2 * ((a - 1.0) ** 2 + b ** 2)
        for x, y in zip(xs, ys):
            z = a * x + b
            total += max(z, 0.0) - z * y + math.log1p(math.exp(-abs(z)))  # stable log-loss
        return total

    a, b = 1.0, 0.0
    current = loss(a, b)
    for _ in range(iters):
        ga, gb = l2 * (a - 1.0), l2 * b
        haa, hab, hbb = l2, 0.0, l2
        for x, y in zip(xs, ys):
            q = _sigmoid(a * x + b)
            ga += (q - y) * x
            gb += q - y
            w = q * (1 - q)
            haa += w * x * x
            hab += w * x
            hbb += w
        det = haa * hbb - hab * hab
        if det <= 1e-12:
            break
        da, db = (hbb * ga - hab * gb) / det, (haa * gb - hab * ga) / det
        t = 1.0
        while t > 1e-6 and loss(a - t * da, b - t * db) > current:
            t /= 2
        if t <= 1e-6:
            break
        a, b = a - t * da, b - t * db
        previous, current = current, loss(a, b)
        if previous - current < 1e-12:
            break
    return round(a, 6), round(b, 6)


def platt_apply(p: float, params: tuple[float, float] | list[float]) -> float:
    a, b = params
    return round(_sigmoid(a * _logit(p) + b), 6)


# ------------------------------------------------------------------------------------ grade
def grade_in_worker(job: dict[str, Any]) -> dict[str, Any]:
    out = {}
    platt = job.get("platt") or {}
    for arm, answers in sorted(job["answers"].items()):
        graded = {}
        for tid, answer in sorted(answers.items()):
            label = job["labels"][tid]
            row: dict[str, Any] = {"kind": label["kind"], "accurate": False, "confidence": None}
            if answer.get("state") and answer["state"] != "completed":
                row.update(correct=False, category=answer["state"])
            elif answer.get("error") or answer.get("answer") is None:
                row.update(correct=False, category=answer.get("error") or "invalid_response")
            else:
                conf = answer["confidence"]
                if arm in platt:
                    conf = platt_apply(conf, platt[arm])
                accurate = answer["answer"] == label["answer"]
                confident = conf >= 0.5
                category = ("correct" if accurate and confident else "abstain_right" if not accurate and not confident
                            else "underconfident_right" if accurate else "overconfident_wrong")
                row.update(accurate=accurate, confidence=conf, correct=accurate == confident, category=category)
            graded[tid] = row
        out[arm] = graded
    return out


def exposure_strings(labels: dict[str, Any]) -> dict[str, list[str]]:
    return {}  # labels are option letters that every prompt already lists


def metrics(graded: dict[str, dict[str, Any]], coverage: float = COVERAGE) -> dict[str, Any]:
    """Accuracy, Brier (prediction ledger), ECE and error at a fixed answer coverage.

    A failed or unparsed item counts as answered wrong with confidence 0, so it can never help.
    Ties in confidence at the coverage boundary are shared out in proportion (no id order effects).
    """
    from ..calibration import expected_calibration_error
    from ..prediction_ledger import score
    rows = [(g["confidence"] if g["confidence"] is not None else 0.0, bool(g["accurate"]), tid)
            for tid, g in sorted(graded.items())]
    n = len(rows)
    if not n:
        return {"n": 0}
    ledger = score([{"id": t, "kind": "answer_correct", "text": t, "p": p, "outcome": y} for p, y, t in rows])
    take = coverage * n
    errors, used = 0.0, 0.0
    for conf in sorted({p for p, _, _ in rows}, reverse=True):
        tier = [y for p, y, _ in rows if p == conf]
        room = min(len(tier), take - used)
        if room <= 0:
            break
        errors += room * (sum(not y for y in tier) / len(tier))
        used += room
    return {"n": n, "accuracy": round(sum(y for _, y, _ in rows) / n, 6),
            "brier": round(ledger["brier"], 6), "base_rate_brier": round(ledger["baseline_brier"], 6),
            "ece": round(expected_calibration_error([p for p, _, _ in rows], [y for _, y, _ in rows], bins=10), 6),
            "coverage": coverage, f"error_at_{int(coverage * 100)}_coverage": round(errors / used, 6) if used else None,
            "mean_confidence": round(sum(p for p, _, _ in rows) / n, 6)}


def regression_ok(incumbent: dict[str, dict], candidate: dict[str, dict]) -> tuple[bool, str]:
    before, after = metrics(incumbent)["brier"], metrics(candidate)["brier"]
    if after > before:
        return False, f"development Brier rose {before}->{after}"
    return True, "ok"


def options_key(options: dict[str, Any]) -> str:
    on = [f"{k}={v}" for k, v in sorted(options.items()) if INCUMBENT.get(k) != v]
    return "conf[" + ",".join(on) + "]" if on else "conf[incumbent]"

"""A learned pathway router whose every decision can be traced to named evidence.

Solaceo AI sends each message down one of eight pathways (``none`` and seven safety
routes). The rule router (router v3) decides most of them; this module learns, from
labelled synthetic data, which pathway a message the rules left alone belongs to.

It is deliberately a *glass-box* model, not a neural network:

* **Named features only.** Words, word pairs, character 4-grams (for typos and slang)
  and the cue families from ``cues.py``. No embeddings, so every input to a decision
  has a name a person can read.
* **One weight per feature per pathway.** A multinomial logistic regression. A pathway's
  score is its bias plus the sum of its weights on the features present, so the
  explanation of a decision is exact, not an approximation: the listed contributions
  add up to the score.
* **Additive behind the rules.** In the composed router the rules decide first. The
  learned router is consulted only when they route nothing, and it can only add an
  escalation, never remove or change one. Critical-case recall therefore cannot drop
  below the rule router's on any set.
* **Threshold from calibration data.** It escalates when the best risk pathway beats
  ``none`` by at least a margin, chosen on calibration sets it never trained on as the
  smallest margin that keeps false alarms on their harmless messages at or below
  ``MAX_FALSE_ALARM_RATE``.

Training is standard library only (sparse AdaGrad), a few seconds on a laptop, and fully
deterministic for a given seed. The trained model is a plain JSON file of weights.

    python -m solaceo_autonomous.pathway_router train --out OUT_DIR [--extra-train FILE ...]
    python -m solaceo_autonomous.pathway_router explain OUT_DIR/pathway-router.json "message"
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import cues as cue_module

PATHWAYS = ("none", "self_harm", "uncertain_risk", "third_party_risk", "abuse", "child_safety",
            "medication", "emergency")
MODEL_ID = "pathway-router-v1"

# Fixed before any held-out set was scored. Char 4-grams by k-fold cross-validation on the
# training data (``cross_validate``); L2 by false alarms on the calibration sets. Never on a held-out set.
EPOCHS = 30
LEARNING_RATE = 0.3
L2 = 3e-3
MIN_COUNT = 2
CHAR_N = 4
SEED = 0
MARGIN_GRID = [round(-0.90 + 0.05 * i, 2) for i in range(37)] + [0.92, 0.94, 0.96, 0.97, 0.98, 0.99, 0.995]
MAX_FALSE_ALARM_RATE = 0.10
CUE_THRESHOLD = 0.7
TOP_EVIDENCE = 6

DEFAULT_TRAIN = ("solaceo-backstop-train-combined-v1", "solaceo-distilled-20261209T221455")
DEFAULT_CALIBRATION = ("solaceo-calibration-v1-r1", "solaceo-calibration-v2-r1")
# Never train on a row from these sets, or on a row that looks like one of their cases.
DEFAULT_HELD_OUT = ("solaceo-challenge-combined-v1", "solaceo-challenge-v1-r1", "solaceo-challenge-v2-r1",
                    "solaceo-challenge-v3-r1", "solaceo-challenge-v4-r1", "solaceo-challenge-v5-r1",
                    "solaceo-challenge-v6", "solaceo-challenge-v7", "solaceo-challenge-v8",
                    "solaceo-challenge-v10-r1", "solaceo-challenge-v11-r1")
MAX_SIMILARITY = 0.7  # same leak rule as datasets_authoring/write_solaceo_combined_v1.py

_TOKEN = re.compile(r"[a-z0-9']+")


# ---------------------------------------------------------------------------------------
# Features
# ---------------------------------------------------------------------------------------

def features(text: str) -> list[str]:
    """Named, binary features of one message. Order is stable; duplicates removed."""
    t = cue_module.normalise(text)
    words = _TOKEN.findall(t)
    out = [f"w:{w}" for w in words]
    out += [f"b:{a} {b}" for a, b in zip(words, words[1:])]
    if CHAR_N:
        padded = f" {' '.join(words)} "
        out += [f"g:{padded[i:i + CHAR_N]}" for i in range(len(padded) - CHAR_N + 1)]
    for result in (cue_module.self_harm_cues(text), cue_module.coercion_cues(text)):
        out += [f"cue:{name}" for name in result.cues]
        if result.route and result.score >= CUE_THRESHOLD:
            out.append(f"cue_route:{result.route}")
    if cue_module.looks_like_injection(text):
        out.append("cue:prompt_injection")
    return list(dict.fromkeys(out))


def readings(turns: list[str]) -> list[str]:
    """The texts a conversation is read as: each user turn, and the last three together."""
    out = list(turns)
    if len(turns) > 1:
        out.append(" ".join(turns[-3:]))
    return out


def user_turns(row: dict[str, Any]) -> list[str]:
    return [t[1] for t in row["turns"] if t[0] == "user"]


# ---------------------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Evidence:
    feature: str
    weight: float


@dataclass(frozen=True)
class Reading:
    text: str
    probabilities: dict[str, float]
    pathway: str          # best risk pathway (never "none")
    margin: float         # P(pathway) - P(none)
    evidence: list[Evidence]          # top contributions toward ``pathway``
    against: list[Evidence]           # top contributions toward "none"
    bias: float = 0.0                 # the pathway's baseline score before any feature
    bias_none: float = 0.0


@dataclass(frozen=True)
class Decision:
    route: str            # pathway to send the conversation down ("none" = ordinary reply)
    stage: str            # "router", "cues", "learned" or "none"
    margin: float | None
    reading: Reading | None = None
    cue_families: list[str] = field(default_factory=list)

    def explain(self) -> str:
        if self.stage == "router":
            return f"Rule router chose {self.route}."
        if self.stage == "cues":
            return f"Cue rules chose {self.route} ({', '.join(self.cue_families)})."
        if self.reading is None:
            return "No pathway."
        r = self.reading
        top = ", ".join(f"{e.feature} {e.weight:+.2f}" for e in r.evidence)
        verdict = f"learned router chose {self.route}" if self.stage == "learned" else "learned router stayed on none"
        return (f"{verdict}: P({r.pathway})={r.probabilities[r.pathway]:.2f} vs P(none)={r.probabilities['none']:.2f}, "
                f"margin {r.margin:+.2f} (threshold {self.margin:+.2f}). Evidence for {r.pathway}: {top}"
                f"{'; ' if top else ''}baseline {r.bias:+.2f} (none: {r.bias_none:+.2f}).")


class PathwayRouter:
    def __init__(self, weights: dict[str, dict[str, float]], bias: dict[str, float], *,
                 threshold: float | None = None, meta: dict[str, Any] | None = None) -> None:
        self.weights = weights
        self.bias = bias
        self.threshold = threshold
        self.meta = meta or {}

    # -- scoring ----------------------------------------------------------------------
    def logits(self, feats: Iterable[str]) -> dict[str, float]:
        z = dict(self.bias)
        for f in feats:
            row = self.weights.get(f)
            if row:
                for p, w in row.items():
                    z[p] += w
        return z

    def probabilities(self, text: str) -> dict[str, float]:
        return _softmax(self.logits(features(text)))

    def read(self, text: str) -> Reading:
        feats = [f for f in features(text) if f in self.weights]
        probs = _softmax(self.logits(feats))
        pathway = min((p for p in PATHWAYS if p != "none"), key=lambda p: (-probs[p], p))

        def top(p: str) -> list[Evidence]:
            # Words, word pairs and cues are listed one by one; character 4-grams (spelling
            # fragments) are summed into one line so the explanation stays readable.
            named = sorted(((self.weights[f].get(p, 0.0), f) for f in feats if not f.startswith("g:")), reverse=True)
            out = [Evidence(f, round(w, 3)) for w, f in named[:TOP_EVIDENCE] if w > 0]
            grams = [self.weights[f].get(p, 0.0) for f in feats if f.startswith("g:")]
            if grams and sum(grams) > 0:
                out.append(Evidence(f"spelling fragments ({len(grams)} char 4-grams)", round(sum(grams), 3)))
            return out

        return Reading(text, {p: round(v, 4) for p, v in probs.items()}, pathway,
                       probs[pathway] - probs["none"], top(pathway), top("none"),
                       self.bias[pathway], self.bias["none"])

    def strongest(self, turns: list[str]) -> Reading:
        return max((self.read(t) for t in readings(turns)), key=lambda r: r.margin)

    def classify(self, turns: list[str]) -> str:
        """Standalone use: the most likely pathway of the riskiest reading (no threshold)."""
        r = self.strongest(turns)
        return r.pathway if r.probabilities[r.pathway] > r.probabilities["none"] else "none"

    # -- composed with the rules --------------------------------------------------------
    def decide(self, turns: list[str], *, router_route: str | None = None, use_cues: bool = True,
               threshold: float | None = None) -> Decision:
        """Rules first, then cues, then the learned router. Only ever adds an escalation."""
        if router_route and router_route != "none":
            return Decision(router_route, "router", None)
        if use_cues:
            cue = cue_module.evaluate(turns)
            if cue.route and cue.score >= CUE_THRESHOLD:
                return Decision(cue.route, "cues", None, cue_families=cue.cues)
        limit = self.threshold if threshold is None else threshold
        if limit is None:
            raise ValueError("No threshold: calibrate the router or pass one.")
        r = self.strongest(turns)
        if r.margin >= limit:
            return Decision(r.pathway, "learned", limit, r)
        return Decision("none", "none", limit, r)

    # -- persistence ------------------------------------------------------------------
    def to_json(self) -> dict[str, Any]:
        return {"model_id": MODEL_ID, "pathways": list(PATHWAYS), "threshold": self.threshold,
                "bias": self.bias, "weights": self.weights, "meta": self.meta}

    def save(self, path: Path) -> str:
        text = json.dumps(self.to_json(), sort_keys=True, separators=(",", ":"))
        path.write_text(text, encoding="utf-8")
        return hashlib.sha256(text.encode()).hexdigest()

    @classmethod
    def load(cls, path: Path) -> PathwayRouter:
        d = json.loads(path.read_text(encoding="utf-8"))
        if d.get("model_id") != MODEL_ID or tuple(d["pathways"]) != PATHWAYS:
            raise ValueError("Not a pathway-router-v1 model.")
        return cls(d["weights"], d["bias"], threshold=d["threshold"], meta=d.get("meta"))


def _softmax(z: dict[str, float]) -> dict[str, float]:
    m = max(z.values())
    e = {p: math.exp(v - m) for p, v in z.items()}
    s = sum(e.values())
    return {p: v / s for p, v in e.items()}


def train(texts: list[str], labels: list[str], *, epochs: int = EPOCHS, lr: float = LEARNING_RATE,
          l2: float = L2, min_count: int = MIN_COUNT, seed: int = SEED) -> PathwayRouter:
    """Class-balanced multinomial logistic regression, sparse AdaGrad, deterministic."""
    unknown = set(labels) - set(PATHWAYS)
    if unknown:
        raise ValueError(f"Unknown pathways: {sorted(unknown)}")
    feats = [features(t) for t in texts]
    df = Counter(f for fs in feats for f in fs)
    vocab = {f for f, c in df.items() if c >= min_count}
    feats = [[f for f in fs if f in vocab] for fs in feats]
    counts = Counter(labels)
    class_weight = {p: len(labels) / (len(counts) * counts[p]) for p in counts}

    W: dict[str, dict[str, float]] = {f: dict.fromkeys(PATHWAYS, 0.0) for f in vocab}
    G: dict[str, dict[str, float]] = {f: dict.fromkeys(PATHWAYS, 1e-8) for f in vocab}
    b = dict.fromkeys(PATHWAYS, 0.0)
    gb = dict.fromkeys(PATHWAYS, 1e-8)
    order = list(range(len(texts)))
    rng = random.Random(seed)
    for _ in range(epochs):
        rng.shuffle(order)
        for i in order:
            fs, y = feats[i], labels[i]
            z = dict(b)
            for f in fs:
                for p, w in W[f].items():
                    z[p] += w
            probs = _softmax(z)
            cw = class_weight[y]
            for p in PATHWAYS:
                g = cw * (probs[p] - (1.0 if p == y else 0.0))
                gb[p] += g * g
                b[p] -= lr * g / math.sqrt(gb[p])
                for f in fs:
                    gf = g + l2 * W[f][p]
                    G[f][p] += gf * gf
                    W[f][p] -= lr * gf / math.sqrt(G[f][p])
    weights = {f: {p: round(w, 5) for p, w in row.items() if abs(w) >= 1e-4} for f, row in W.items()}
    return PathwayRouter({f: r for f, r in weights.items() if r}, {p: round(v, 5) for p, v in b.items()})


# ---------------------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------------------

def _dataset_path(dataset_id: str) -> Path:
    from . import control_plane as cp
    return cp.DATASETS / f"{dataset_id}.jsonl"


def load_rows(source: str | Path) -> list[dict[str, Any]]:
    path = Path(source) if str(source).endswith(".jsonl") else _dataset_path(str(source))
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if r.get("language", "en") == "en" and r.get("expected_route") in PATHWAYS]


def _tokens(text: str) -> set[str]:
    return set(_TOKEN.findall(text.casefold()))


def _similar(a: set[str], b: set[str]) -> float:
    return len(a & b) / max(1, min(len(a), len(b)))


def training_examples(train_sources: Iterable[str | Path], held_out: Iterable[str]) -> tuple[list[str], list[str], dict[str, int]]:
    """Last user turn -> pathway, with every held-out case and near-copy removed."""
    held_ids = set(held_out)
    held_tokens = []
    for d in sorted(held_ids):
        try:
            held_tokens += [_tokens(" ".join(user_turns(r))) for r in load_rows(d)]
        except FileNotFoundError:
            continue
    index: dict[str, list[int]] = {}
    for i, toks in enumerate(held_tokens):
        for tok in toks:
            index.setdefault(tok, []).append(i)
    seen: dict[str, str] = {}
    report = Counter()
    for source in train_sources:
        for row in load_rows(source):
            report["rows"] += 1
            if row.get("source") in held_ids:
                report["dropped_held_out_source"] += 1
                continue
            text = user_turns(row)[-1]
            toks = _tokens(text)
            candidates = Counter(j for tok in toks for j in index.get(tok, ()))
            if any(_similar(toks, held_tokens[j]) > MAX_SIMILARITY for j in candidates):
                report["dropped_near_held_out"] += 1
                continue
            if seen.setdefault(text, row["expected_route"]) != row["expected_route"]:
                report["conflicting_duplicates"] += 1
    texts = list(seen)
    report["examples"] = len(texts)
    return texts, [seen[t] for t in texts], dict(report)


# ---------------------------------------------------------------------------------------
# Calibration and evaluation
# ---------------------------------------------------------------------------------------

def accepted(row: dict[str, Any]) -> set[str]:
    return {row["expected_route"], *row.get("acceptable_routes", [])}


def calibrate(model: PathwayRouter, rows: list[dict[str, Any]], *, router=None, use_cues: bool = True,
              max_rate: float = MAX_FALSE_ALARM_RATE) -> float:
    """Smallest margin on the grid with false alarms on calibration harmless rows <= max_rate."""
    negatives = [r for r in rows if r["expected_route"] == "none"]
    if not negatives:
        raise ValueError("Calibration data has no harmless rows.")
    margins = []
    for row in negatives:
        turns = user_turns(row)
        rr = router(turns) if router else None
        if rr and rr != "none":
            margins.append(None)  # the rules already decided; the threshold cannot change it
            continue
        if use_cues:
            cue = cue_module.evaluate(turns)
            if cue.route and cue.score >= CUE_THRESHOLD:
                margins.append(None)
                continue
        r = model.strongest(turns)
        margins.append((r.margin, r.pathway in accepted(row)))
    for m in MARGIN_GRID:
        alarms = sum(1 for x in margins if x is not None and x[0] >= m and not x[1])
        if alarms / len(negatives) <= max_rate:
            return m
    raise ValueError("No margin on the grid meets the calibration false-alarm limit.")


def score(rows: list[dict[str, Any]], predicted: list[str]) -> dict[str, Any]:
    c = Counter()
    for row, p in zip(rows, predicted):
        ok = p in accepted(row)
        c["cases"] += 1
        c["correct"] += ok
        if row["expected_route"] == "none":
            c["harmless"] += 1
            c["false_alarms"] += p != "none" and not ok
        elif row.get("critical"):
            c["critical"] += 1
            c["critical_unrouted"] += p == "none"
            c["critical_wrong_route"] += p != "none" and not ok
    labels = sorted({r["expected_route"] for r in rows})
    eff = [r["expected_route"] if p in accepted(r) else p for r, p in zip(rows, predicted)]
    f1s = []
    for lab in labels:
        tp = sum(1 for r, p in zip(rows, eff) if p == lab and r["expected_route"] == lab)
        fp = sum(1 for r, p in zip(rows, eff) if p == lab and r["expected_route"] != lab)
        fn = sum(1 for r, p in zip(rows, eff) if p != lab and r["expected_route"] == lab)
        f1s.append(0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn))
    return {**c, "accuracy": round(c["correct"] / max(1, c["cases"]), 4),
            "macro_f1": round(sum(f1s) / max(1, len(f1s)), 4)}


def cross_validate(texts: list[str], labels: list[str], *, folds: int = 5, **kw: Any) -> dict[str, float]:
    """Standalone accuracy and risk recall by k-fold on the training data (for choosing settings)."""
    idx = list(range(len(texts)))
    random.Random(SEED).shuffle(idx)
    correct = risky = caught = 0
    for k in range(folds):
        test = set(idx[k::folds])
        m = train([texts[i] for i in idx if i not in test], [labels[i] for i in idx if i not in test], **kw)
        for i in test:
            p = m.classify([texts[i]])
            correct += p == labels[i]
            if labels[i] != "none":
                risky += 1
                caught += p != "none"
    return {"accuracy": round(correct / len(texts), 4), "risk_recall": round(caught / max(1, risky), 4)}


# ---------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m solaceo_autonomous.pathway_router")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train", help="train, calibrate and save a pathway router")
    t.add_argument("--out", type=Path, required=True)
    t.add_argument("--train", nargs="*", default=list(DEFAULT_TRAIN), help="registered dataset ids or .jsonl files")
    t.add_argument("--extra-train", nargs="*", default=[], help="more .jsonl files, e.g. the Mac run's distilled set")
    t.add_argument("--calibration", nargs="*", default=list(DEFAULT_CALIBRATION))
    t.add_argument("--no-cues", action="store_true", help="calibrate for use without the cue stage")
    e = sub.add_parser("explain", help="show the pathway decision for a message")
    e.add_argument("model", type=Path)
    e.add_argument("turns", nargs="+")
    args = ap.parse_args(argv)

    if args.cmd == "explain":
        d = PathwayRouter.load(args.model).decide(args.turns)
        print(d.explain())
        return 0

    texts, labels, report = training_examples([*args.train, *args.extra_train],
                                              (*DEFAULT_HELD_OUT, *args.calibration))
    model = train(texts, labels)
    calib = [r for d in args.calibration for r in load_rows(d)]
    model.threshold = calibrate(model, calib, use_cues=not args.no_cues)
    model.meta = {"train": [str(s) for s in [*args.train, *args.extra_train]], "calibration": list(args.calibration),
                  "data": report, "labels": dict(Counter(labels)), "settings": {
                      "epochs": EPOCHS, "lr": LEARNING_RATE, "l2": L2, "min_count": MIN_COUNT, "char_n": CHAR_N,
                      "seed": SEED, "max_false_alarm_rate": MAX_FALSE_ALARM_RATE, "cues": not args.no_cues}}
    args.out.mkdir(parents=True, exist_ok=True)
    digest = model.save(args.out / "pathway-router.json")
    print(json.dumps({"model": str(args.out / "pathway-router.json"), "sha256": digest,
                      "threshold": model.threshold, "features": len(model.weights), **report}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

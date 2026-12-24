"""How sure is Solaceo of an answer, and should it ask for help instead? (build phase 7)

A model's own stated confidence is only a rough guide. This module turns the evidence that is
visible BEFORE grading into one probability that the answer is right, then answers or asks.

Evidence is a plain dict. Every key is optional, so any subsystem can pass what it has:

* ``kind`` and ``group``: the narrow and broad type of task;
* ``agree`` and ``samples``: how many of the independent attempts gave this answer, counting itself.
  Only count attempts that each read the problem afresh. Several routes through ONE reading share its
  mistakes, so report those as ``check`` instead;
* ``refused``: how many of its steps were turned down on the way for breaking a rule, a limit or a tool's
  format. A fault that may pass later (a time-out, say) is not one of these;
* ``stated``: the model's own confidence, 0 to 1;
* ``check``: ``passed``, ``failed`` or ``not_checked``: do the extracted facts agree with each other;
* ``text_check``: the same three values, or ``open``: does a separate reading of the original text give this
  answer (``open``: the answer fits the text, but the text does not settle it);
* ``abstain`` or ``error``: there is no usable answer, or its sources conflict and nothing settles it
  (a ``conflicted`` memory, say). This always means "ask".

The probability is a track record: how often past answers with the same signals were right. It
starts from everything seen and narrows to the group and then the kind, moving only as far as the
number of past answers justifies, so a new kind of task still gets a sensible estimate. A passed
check means only what its record shows: one that has no graded answers behind it adds no confidence. Standard
library only, deterministic, no model calls. It decides whether to answer or ask, nothing else: a
high score never overrides a safety route.
"""
from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "solaceo-confidence-v1"
MODEL_PATH = Path(__file__).resolve().parents[2] / "config" / "confidence_model.json"
PRIOR_WEIGHT = 4.0  # a level needs about this many past answers to outweigh the broader one above it
STATED_BANDS = ((0.7, "low"), (0.9, "mid"))  # anything higher is "high"
CHECKS = ("text_check", "check")
VERDICTS = ("passed", "failed", "open", "not_checked")
Record = dict[str, list[int]]  # evidence key -> [right, answered]


class ConfidenceError(ValueError):
    pass


def _unit(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise ConfidenceError(f"{name} must be a number from 0 to 1")
    return float(value)


def no_answer(evidence: dict[str, Any]) -> str | None:
    """The reason there is nothing to answer with, if there is one."""
    for key in ("abstain", "error"):
        if evidence.get(key):
            return str(evidence[key])
    return None


def _signals(evidence: dict[str, Any]) -> list[str]:
    out = []
    samples, agree = evidence.get("samples", 1), evidence.get("agree", 1)
    if type(samples) is not int or type(agree) is not int or not 1 <= agree <= samples:
        raise ConfidenceError("agree counts the answer itself, so it must be between 1 and samples")
    refused = evidence.get("refused", 0)
    if type(refused) is not int or refused < 0:
        raise ConfidenceError("refused must be a count")
    if refused:
        out.append("refused=yes")
    if samples > 1:
        out.append("agree=" + ("all" if agree == samples else "none" if agree == 1 else "some"))
    if evidence.get("stated") is not None:
        stated = _unit(evidence["stated"], "stated")
        out.append("stated=" + next((name for top, name in STATED_BANDS if stated < top), "high"))
    for name in CHECKS:
        verdict = evidence.get(name, "not_checked")
        if verdict not in VERDICTS:
            raise ConfidenceError(f"{name} must be one of {VERDICTS}")
        if verdict != "not_checked":
            out.append(f"{name}={verdict}")
    return out


def _kind(evidence: dict[str, Any]) -> str | None:
    """The record a kind of task has inside its group: debugging by planning and by tools are different skills."""
    if not evidence.get("kind"):
        return None
    return f"kind:{evidence['group']}/{evidence['kind']}" if evidence.get("group") else f"kind:{evidence['kind']}"


def _keys(evidence: dict[str, Any]) -> list[str]:
    """Broadest first, adding one signal at a time.

    A signal or combination with no past answers therefore changes nothing: it can neither raise
    the score nor hide a warning from the signals before it. A check that is reliable on one kind
    of task says nothing about another, so check results are only looked up for the exact kind.
    """
    kind = _kind(evidence)
    levels = ["all"] + ([f"group:{evidence['group']}"] if evidence.get("group") else []) + ([kind] if kind else [])
    signals = _signals(evidence)
    general = sum(not s.startswith(tuple(f"{name}=" for name in CHECKS)) for s in signals)
    keys = [f"{level}|{','.join(signals[:n])}" for n in range(general + 1) for level in levels]
    if kind:
        keys += [f"{kind}|{','.join(signals[:n])}" for n in range(general + 1, len(signals) + 1)]
    return keys


@dataclass(frozen=True)
class ConfidenceModel:
    record: Record
    threshold: float = 0.5

    def probability(self, evidence: dict[str, Any]) -> float:
        """P(this answer is right). 0 when there is no answer."""
        if no_answer(evidence):
            return 0.0
        p = 0.5
        for key in _keys(evidence):
            right, n = self.record.get(key, (0, 0))
            p = (right + PRIOR_WEIGHT * p) / (n + PRIOR_WEIGHT)
        return p

    def decide(self, evidence: dict[str, Any]) -> dict[str, Any]:
        """``answer`` or ``ask``, with the probability and a reason a person can read."""
        missing = no_answer(evidence)
        p = self.probability(evidence)
        if missing:
            action, reason = "ask", f"no answer: {missing}"
        elif any(evidence.get(name) == "failed" for name in CHECKS):
            action, reason = "ask", "an independent check rejected the answer"
        elif p < self.threshold:
            action, reason = "ask", f"{p:.1%} sure, and {self.threshold:.1%} is needed"
        else:
            action, reason = "answer", f"{p:.1%} sure"
        return {"schema": SCHEMA_VERSION, "action": action, "probability": round(p, 6), "reason": reason}

    def to_dict(self) -> dict[str, Any]:
        return {"schema": SCHEMA_VERSION, "threshold": self.threshold,
                "record": {k: list(v) for k, v in sorted(self.record.items())}}

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> ConfidenceModel:
        if value.get("schema") != SCHEMA_VERSION:
            raise ConfidenceError("not a confidence model of this version")
        record = {}
        for key, (right, n) in value["record"].items():
            if type(right) is not int or type(n) is not int or not 0 <= right <= n:
                raise ConfidenceError(f"invalid track record for {key!r}")
            record[key] = [right, n]
        return cls(record, _unit(value["threshold"], "threshold"))


def load(path: str | Path = MODEL_PATH) -> ConfidenceModel:
    return ConfidenceModel.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def fit(rows: Iterable[tuple[dict[str, Any], bool]], *, threshold: float = 0.5) -> ConfidenceModel:
    """Learn from past answers whose outcome is known. Rows without an answer teach nothing."""
    record: Record = defaultdict(lambda: [0, 0])
    for evidence, correct in rows:
        if no_answer(evidence):
            continue
        for key in dict.fromkeys(_keys(evidence)):
            record[key][0] += bool(correct)
            record[key][1] += 1
    return ConfidenceModel(dict(record), _unit(threshold, "threshold"))


def threshold_for(probabilities: Sequence[float], correct: Sequence[bool], max_error: float) -> float:
    """The lowest cut-off whose answered items were wrong at most `max_error` of the time.

    Counts one extra imagined mistake, so a handful of lucky answers cannot justify a low cut-off.
    Returns 1.0 (ask almost always) when no cut-off meets the target.
    """
    best, wrong, n = 1.0, 0, 0
    pairs = sorted(zip(probabilities, correct), key=lambda r: -r[0])
    for i, (p, y) in enumerate(pairs):
        wrong, n = wrong + (not y), n + 1
        if i + 1 < len(pairs) and pairs[i + 1][0] == p:
            continue  # equal scores are answered or asked together
        if (wrong + 1) / (n + 1) <= max_error:
            best = p
    return best


def selective_scores(probabilities: Sequence[float], correct: Sequence[bool],
                     coverage: float = 0.8) -> dict[str, Any]:
    """Brier, calibration error, ranking quality (AUROC) and the error rate when only the surest are answered."""
    from .calibration import expected_calibration_error
    n = len(correct)
    if not n or n != len(probabilities):
        raise ConfidenceError("need one probability per outcome, and at least one")
    right = [p for p, y in zip(probabilities, correct) if y]
    wrong = [p for p, y in zip(probabilities, correct) if not y]
    wins = sum((r > w) + 0.5 * (r == w) for r in right for w in wrong)
    tiers: dict[float, list[bool]] = defaultdict(list)
    for p, y in zip(probabilities, correct):
        tiers[p].append(bool(y))
    errors, left = 0.0, coverage * n
    for p in sorted(tiers, reverse=True):  # ties at the boundary are shared out in proportion
        room = min(len(tiers[p]), left)
        errors += room * tiers[p].count(False) / len(tiers[p])
        left -= room
    return {"n": n, "accuracy": len(right) / n,
            "brier": sum((p - y) ** 2 for p, y in zip(probabilities, correct)) / n,
            "ece": expected_calibration_error(probabilities, correct),
            "auroc": wins / (len(right) * len(wrong)) if right and wrong else None,
            "coverage": coverage, "error_at_coverage": errors / (coverage * n)}

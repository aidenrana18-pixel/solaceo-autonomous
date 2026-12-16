"""Prediction ledger: the first piece of a world model that learns from its own errors (Phase 3).

A world model earns trust only by predicting something checkable before the outcome is
known, then being scored. This ledger records a probability for a yes/no event, resolves
it later with the real outcome, and reports how good the predictions were: Brier score,
a calibration table, and each prediction's surprise. Append-only JSONL, standard library
only, no model calls. A prediction cannot be edited or re-resolved, so a record cannot be
quietly improved after the fact.

Typical use in this repo: before a Modal run, predict "the full suite passes" or "this
patch applies cleanly"; after the run, resolve each with what happened.
"""

from __future__ import annotations

import json
import math
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

_KIND = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
MAX_TEXT = 500
BINS = 5


class LedgerError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Ledger:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    # ------------------------------------------------------------------ storage
    def _read(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        rows = []
        for number, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                raise LedgerError(f"line {number} of the ledger is not valid JSON") from None
        return rows

    def _append(self, row: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, sort_keys=True) + "\n")

    def _state(self) -> dict[str, dict[str, Any]]:
        state: dict[str, dict[str, Any]] = {}
        for row in self._read():
            if row.get("type") == "prediction":
                state[row["id"]] = {**row, "outcome": None, "resolved_at": None}
            elif row.get("type") == "resolution" and row.get("id") in state:
                state[row["id"]]["outcome"] = row["outcome"]
                state[row["id"]]["resolved_at"] = row["at"]
        return state

    # --------------------------------------------------------------------- API
    def predict(self, kind: str, text: str, probability: float) -> str:
        """Record P(event) before the outcome is known. Returns the prediction id."""
        if not isinstance(kind, str) or not _KIND.match(kind):
            raise LedgerError("kind must be a short lowercase label")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            raise LedgerError(f"text must be 1 to {MAX_TEXT} characters")
        if (isinstance(probability, bool) or not isinstance(probability, (int, float))
                or not math.isfinite(probability) or not 0.0 <= probability <= 1.0):
            raise LedgerError("probability must be a number from 0 to 1")
        prediction_id = "p-" + secrets.token_hex(5)
        self._append({"type": "prediction", "id": prediction_id, "kind": kind, "text": text.strip(),
                      "p": float(probability), "at": _now()})
        return prediction_id

    def resolve(self, prediction_id: str, outcome: bool) -> None:
        """Record what happened. Each prediction can be resolved exactly once."""
        if not isinstance(outcome, bool):
            raise LedgerError("outcome must be True or False")
        state = self._state()
        if prediction_id not in state:
            raise LedgerError(f"unknown prediction {prediction_id!r}")
        if state[prediction_id]["outcome"] is not None:
            raise LedgerError(f"prediction {prediction_id!r} is already resolved")
        self._append({"type": "resolution", "id": prediction_id, "outcome": outcome, "at": _now()})

    def open_predictions(self) -> list[dict[str, Any]]:
        return [r for r in self._state().values() if r["outcome"] is None]

    def prospective_report(self) -> dict[str, Any]:
        """Compare predictions with the rate available when each was recorded."""
        pending: dict[str, tuple[str, float, float]] = {}
        seen: set[str] = set()
        history: dict[str, list[bool]] = {}
        errors: dict[str, list[tuple[float, float]]] = {}
        for row in self._read():
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                raise LedgerError("Malformed prediction ledger row")
            identity = row["id"]
            if row.get("type") == "prediction":
                kind, probability = row.get("kind"), row.get("p")
                if (identity in seen or not isinstance(kind, str) or _KIND.fullmatch(kind) is None
                        or type(probability) not in (int, float) or not 0 <= probability <= 1):
                    raise LedgerError("Invalid or duplicate prediction")
                outcomes = history.setdefault(kind, [])
                rate = (sum(outcomes) + 1) / (len(outcomes) + 2)
                seen.add(identity)
                pending[identity] = kind, probability, rate
            elif row.get("type") == "resolution":
                outcome = row.get("outcome")
                if identity not in pending or type(outcome) is not bool:
                    raise LedgerError("Invalid or duplicate resolution")
                kind, probability, rate = pending.pop(identity)
                history[kind].append(outcome)
                errors.setdefault(kind, []).append(((probability - outcome)**2, (rate - outcome)**2))
            else:
                raise LedgerError("Unknown prediction ledger row type")

        report = {}
        for kind, outcomes in sorted(history.items()):
            resolved = len(outcomes)
            brier, baseline = (None, None)
            if resolved:
                brier = sum(pair[0] for pair in errors[kind]) / resolved
                baseline = sum(pair[1] for pair in errors[kind]) / resolved
            report[kind] = {
                "resolved": resolved, "open": sum(row[0] == kind for row in pending.values()),
                "brier": brier, "prospective_baseline_brier": baseline,
                "status": "ready_to_compare" if resolved >= 30 else "insufficient_observations",
            }
        return report

    def report(self, kind: str | None = None) -> dict[str, Any]:
        """Scores over resolved predictions (optionally one kind). Unresolved ones are listed, not scored."""
        rows = [r for r in self._state().values() if kind is None or r["kind"] == kind]
        resolved = [r for r in rows if r["outcome"] is not None]
        out: dict[str, Any] = {"resolved": len(resolved), "open": len(rows) - len(resolved)}
        if not resolved:
            out.update(brier=None, baseline_brier=None, calibration=[], worst=[])
            return out
        return {**out, **score(resolved)}


def score(resolved: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Brier score against the base-rate baseline, a calibration table, and the biggest misses.

    `baseline_brier` is what always predicting the observed base rate would have scored;
    a model that does not beat it has learned nothing from the evidence it was given.
    """
    n = len(resolved)
    ys = [1.0 if r["outcome"] else 0.0 for r in resolved]
    ps = [r["p"] for r in resolved]
    brier = sum((p - y) ** 2 for p, y in zip(ps, ys)) / n
    base = sum(ys) / n
    baseline = sum((base - y) ** 2 for y in ys) / n
    bins: list[dict[str, Any]] = []
    for b in range(BINS):
        lo, hi = b / BINS, (b + 1) / BINS
        members = [(p, y) for p, y in zip(ps, ys) if lo <= p < hi or (b == BINS - 1 and p == 1.0)]
        if members:
            bins.append({"range": [lo, hi], "n": len(members),
                         "mean_predicted": sum(p for p, _ in members) / len(members),
                         "observed_rate": sum(y for _, y in members) / len(members)})
    worst = sorted(resolved, key=lambda r: abs(r["p"] - (1.0 if r["outcome"] else 0.0)), reverse=True)[:3]
    return {"brier": brier, "baseline_brier": baseline, "base_rate": base, "calibration": bins,
            "worst": [{"id": r["id"], "kind": r["kind"], "text": r["text"], "p": r["p"], "outcome": r["outcome"]}
                      for r in worst]}

"""Predict what changing one parameter of an experiment does, then test the prediction in a controlled comparison.

    pilots (never nearer than halfway to the change) -> prediction, written down -> comparison -> conclusion

The question is always: if this one parameter is multiplied by ``factor``, by what is the measured value multiplied?

* The pilots are carried on to the full change in three ways. How far they disagree, over all starting states, is the
  width of the prediction. If that is too wide to be of use, the study stops and says so.
* The comparison uses starting states that no pilot used. The two arms differ in the parameter alone. Both are repeated
  with half the time step: a difference that depends on the step size is the computer's, not the experiment's.

``run`` gives the work to ``JoinedAgent``: it plans the order, needs an approval for every change, reads the state before
each step, and so picks up an interrupted study where it stopped. No model is called. ``Lab`` says which tools it needs.
Trial and limits: docs/reports/physics-workflow-20261224.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import Any

from .joined_agent import Atom, JoinedAgent, Request, Result, Site
from .tool_reliability import ToolRunner

PILOTS = (0.0, -0.25, 0.25, 0.5)  # powers of the factor. 1 is the change in question
MIN_WIDTH = 0.02  # this and SAME on a log scale, so about 2% and 5%
SAME = 0.05  # a range that stays this close to "no change" counts as saying so
WIDEN = 1.5  # chosen on the practice studies
MAX_RANGE = 2.0  # a prediction whose ends differ by more than this factor is no prediction
STEP_CHECK = 0.02  # how much the time step may matter


@dataclass(frozen=True)
class Study:
    question: str
    parameter: str
    factor: float  # what the parameter is multiplied by
    measure: str


class NoPrediction(Exception):
    """There is no honest prediction to write down."""


class _NotYet(Exception):
    """The runs that this record needs are not there yet."""


# ------------------------------------------------------------------------------------- the prediction
def _carry_on(points: Sequence[tuple[float, float]], to: float = 1.0) -> float:
    """The value at ``to`` of the polynomial through ``points``."""
    return sum(y * math.prod((to - x2) / (x - x2) for x2, _ in points if x2 != x) for x, y in points)


def _positive(values: Sequence[float | None]) -> list[float]:
    """The values, or nothing if any of them cannot be compared as a ratio."""
    good = [v for v in values if v is not None and v > 0]
    return good if len(good) == len(values) else []


def pilot_logs(pilots: Mapping[float, Sequence[float | None]]) -> list[dict[float, float]]:
    """Per starting state: how far each pilot is from the unchanged one, as a logarithm."""
    values = {t: _positive(v) for t, v in pilots.items()}
    if not all(values.values()):
        raise NoPrediction("some pilot runs gave no positive value to compare")
    return [{t: math.log(values[t][i] / values[0.0][i]) for t in values} for i in range(len(values[0.0]))]


def predict(factor: float, pilots: Mapping[float, Sequence[float | None]]) -> dict[str, Any]:
    """``ratio`` with its range ``low`` to ``high``. ``pilots``: power of the factor -> a value per starting state."""
    logs = pilot_logs(pilots)
    ways = [[_carry_on([(t, log[t]) for t in used]) for log in logs] for used in (PILOTS[2:], (0.0, 0.25, 0.5), PILOTS)]
    # The conclusion is about the middle value, but it is taken over other starting states, so these count in full.
    ends = [x for way in ways for x in way]
    at = median(ways[1])
    low, high = at - WIDEN * (at - min(ends)) - MIN_WIDTH, at + WIDEN * (max(ends) - at) + MIN_WIDTH
    if not high - low <= math.log(MAX_RANGE):
        raise NoPrediction(f"the pilots leave the change too open: they disagree by {high - low:.3g} on a log scale, "
                           f"and {math.log(MAX_RANGE):.3g} is the most I accept")
    claim = "up" if low > 0 else "down" if high < 0 else "same" if max(-low, high) <= SAME else "open"
    return {"ratio": round(math.exp(at), 6), "low": round(math.exp(low), 6), "high": round(math.exp(high), 6), "direction": claim,
            "why": f"pilots up to {factor ** max(PILOTS):.3g} times, carried on to {factor:g} times in three ways"}


def judge(prediction: Mapping[str, Any], control: Sequence[float | None], changed: Sequence[float | None],
          control_fine: Sequence[float | None], changed_fine: Sequence[float | None]) -> dict[str, Any]:
    """Did the comparison bear the prediction out? ``supported``, ``rejected`` or ``inconclusive``."""
    a, b, a_fine, b_fine = map(_positive, (control, changed, control_fine, changed_fine))
    if not (a and b and a_fine and b_fine):
        return {"verdict": "inconclusive", "ratio": None, "why": "some runs gave no positive value to compare"}
    ratio = median(y / x for x, y in zip(a, b, strict=True))
    fine = median(y / x for x, y in zip(a_fine, b_fine, strict=True))
    out: dict[str, Any] = {"ratio": round(ratio, 6), "ratio_fine": round(fine, 6)}
    if abs(math.log(fine / ratio)) > STEP_CHECK:
        return {**out, "verdict": "inconclusive", "why": "the result depends on the time step"}
    held = prediction["low"] <= ratio <= prediction["high"]
    return {**out, "verdict": "supported" if held else "rejected",
            "why": f"{ratio:.4g} is {'inside' if held else 'outside'} {prediction['low']:.4g} to {prediction['high']:.4g}"}


# ------------------------------------------------------------------------------------- carrying it out
@dataclass(frozen=True)
class Lab:
    """Names of the tools, besides ``read_state`` and ``read_notes``. A run is named by its starting states, factor and time step."""

    read_results: str = "read_results"  # {"runs": [{"starts", "factor", "fine", "values"}], "records": {kind: content}}
    run: str = "run_simulation"  # takes starts, factor, fine
    record: str = "write_record"  # takes kind, content


LAB = Lab()


def ran(starts: str, factor: float, fine: bool = False) -> Atom:
    """The fact that a run is finished, for the lab's ``read_state``."""
    return ("ran", starts, repr(float(factor)), "fine" if fine else "normal")


def _run_step(starts: str, factor: float, fine: bool = False) -> Atom:
    return ("run", *ran(starts, factor, fine)[1:])


def _done(step: Atom) -> Atom:
    return ("ran", *step[1:])


def steps(study: Study) -> tuple[dict[float, Atom], list[Atom]]:
    """The pilots by power of the factor, and the comparison: control, changed, and both with half the time step."""
    pilots = {t: _run_step("pilot", round(study.factor ** t, 6)) for t in PILOTS}
    return pilots, [_run_step("comparison", f, fine) for fine in (False, True) for f in (1.0, float(study.factor))]


def actions(study: Study) -> list[tuple[Atom, frozenset[Atom], frozenset[Atom], frozenset[Atom]]]:
    """What must come before what: that is all the planner is told."""
    pilots, comparison = steps(study)
    predicted, concluded = ("recorded", "prediction"), ("recorded", "conclusion")
    none: frozenset[Atom] = frozenset()
    return [*((s, none, frozenset({_done(s)}), none) for s in pilots.values()),
            (("record", "prediction"), frozenset(map(_done, pilots.values())), frozenset({predicted}), none),
            *((s, frozenset({predicted, *map(_done, pilots.values())}), frozenset({_done(s)}), none) for s in comparison),
            (("record", "conclusion"), frozenset({predicted, *map(_done, comparison)}), frozenset({concluded}), none)]


def run(study: Study, tools: ToolRunner, memory_path: Path, *, workspace: str, lab: Lab = LAB,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> tuple[Result, dict[str, Any]]:
    """Do whatever is still missing. Returns the agent's result and the records: ``prediction`` and ``conclusion``."""
    pilots, comparison = steps(study)
    results: dict[str, Any] = {}  # as last read

    def look() -> None:
        got = tools.run(lab.read_results, {})
        if got.status != "done":
            raise NoPrediction(f"{lab.read_results} gave no usable answer: {got.reason}")
        results.update(got.value)

    def values(step: Atom) -> list[float | None]:
        same = [r["values"] for r in results["runs"] if ran(r["starts"], r["factor"], r["fine"]) == _done(step)]
        if len(same) > 1:
            raise NoPrediction(f"{' '.join(step)} was done {len(same)} times")
        if not same:
            raise _NotYet
        return same[0]

    def content(kind: str) -> dict[str, Any]:
        look()
        prediction = predict(study.factor, {t: values(s) for t, s in pilots.items()})
        written = results["records"].get("prediction")
        if written not in (None, prediction):
            raise NoPrediction("the prediction on record is not the one that the pilots give")
        if kind == "prediction":
            return prediction
        if written is None:
            raise _NotYet
        return judge(written, *map(values, comparison))

    def call(step: Atom) -> tuple[str, dict[str, Any]]:
        try:
            made = content("prediction" if step[0] == "run" else step[1])  # for a run: is the prediction on record still mine?
        except _NotYet:  # a record is only looked up this early while planning, to see whether it would be approved at all
            made = {}
        if step[0] == "record":
            return lab.record, {"kind": step[1], "content": made}
        return lab.run, {"starts": step[1], "factor": float(step[2]), "fine": step[3] == "fine"}

    agent = JoinedAgent(tools, Site(call), lambda state, wanted: actions(study), memory_path, clock=clock, workspace=workspace)
    try:
        out = agent.run(Request(study.question, frozenset({("recorded", "conclusion")})))
    except NoPrediction as why:
        return Result("ask", str(why)), {}
    if out.status == "done":
        try:
            look()
            if results["records"]["conclusion"] != content("conclusion"):
                raise NoPrediction("the conclusion on record is not the one that the runs give")
        except (NoPrediction, _NotYet) as why:
            out.status, out.reason = "ask", str(why) or "a run or record behind the conclusion is missing"
    return out, results.get("records", {})

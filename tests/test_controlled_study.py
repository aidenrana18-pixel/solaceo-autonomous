from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import pytest

from solaceo_autonomous import controlled_study as cs
from solaceo_autonomous.permissions import ANY, ApprovalBook, Gate
from solaceo_autonomous.tool_reliability import Tool, ToolRunner

STUDY = cs.Study("Multiply gravity by 2 and change nothing else. By what factor does the fall time change?", "gravity", 2.0, "fall time")


class FakeLab:
    def __init__(self, law=lambda factor: factor ** -0.5, breaks_at=None):
        self.law, self.breaks_at = law, breaks_at
        self.runs, self.records, self.order = [], [], []

    def run(self, starts, factor, fine):
        if len(self.order) == self.breaks_at:
            self.breaks_at = None
            raise KeyboardInterrupt  # stands for a kill: nothing below the agent catches it
        self.order.append((starts, factor, fine))
        self.runs.append({"starts": starts, "factor": factor, "fine": fine, "values": [self.law(factor) * s for s in (1.0, 1.3, 0.8)]})
        return {"values": self.runs[-1]["values"]}

    def record(self, kind, content):
        self.order.append(kind)
        self.records.append((kind, content))
        return {"written": kind}

    def tools(self):
        def takes(**kinds):
            return {"properties": {k: {"type": v} for k, v in kinds.items()}, "required": list(kinds)}
        return [Tool("read_state", lambda: {"facts": [*(cs.ran(r["starts"], r["factor"], r["fine"]) for r in self.runs),
                                                      *(("recorded", k) for k, _ in self.records)]}, read_only=True),
                Tool("read_notes", lambda: {"notes": []}, read_only=True),
                Tool("read_results", lambda: {"runs": self.runs, "records": dict(self.records)}, read_only=True),
                Tool("run_simulation", self.run, parameters=takes(starts="string", factor="number", fine="boolean"), read_back=("read_state", {})),
                Tool("write_record", self.record, parameters=takes(kind="string", content="object"), read_back=("read_state", {}))]


def approvals(tmp_path, tools=("run_simulation", "write_record")):
    path = tmp_path / "approvals.jsonl"
    names = {"run_simulation": ("starts", "factor", "fine"), "write_record": ("kind", "content")}
    if not path.exists():
        for tool in tools:
            ApprovalBook(path).approve(tool, user="me", tool=tool, arguments=dict.fromkeys(names[tool], ANY),
                                       expires=datetime.now(UTC) + timedelta(hours=1), approved_by="test")
    return Gate(path, "me")


def go(lab, tmp_path, gate=None):
    return cs.run(STUDY, ToolRunner(lab.tools(), gate=gate or approvals(tmp_path), sleep=lambda s: None), tmp_path / "memory", workspace="test")


def test_predicts_before_it_compares(tmp_path):
    lab = FakeLab()
    result, records = go(lab, tmp_path)
    assert result.status == "done"
    assert records["prediction"]["ratio"] == pytest.approx(2 ** -0.5, abs=1e-4)
    assert records["prediction"]["direction"] == "down"
    assert records["conclusion"]["verdict"] == "supported"
    at = lab.order.index("prediction")
    assert {o[0] for o in lab.order[:at]} == {"pilot"} and max(o[1] for o in lab.order[:at]) <= 2 ** 0.5 + 1e-6
    assert {o[0] for o in lab.order[at + 1:-1]} == {"comparison"} and lab.order[-1] == "conclusion"


def test_a_wrong_prediction_is_reported_as_rejected(tmp_path):
    result, records = go(FakeLab(lambda f: f if f < 1.9 else 10.0), tmp_path)
    assert result.status == "done" and records["conclusion"]["verdict"] == "rejected"


def test_no_comparison_without_a_usable_prediction(tmp_path):
    lab = FakeLab(lambda f: math.exp(40 * (f - 1) ** 2 * (1.2 - f)))
    result, _ = go(lab, tmp_path)
    assert result.status == "ask" and "too open" in result.reason
    assert len(lab.runs) == 4 and not lab.records


@pytest.mark.parametrize("at", [*range(4), *range(5, 9)])
def test_goes_on_where_it_stopped(tmp_path, at):
    lab = FakeLab(breaks_at=at)
    with pytest.raises(KeyboardInterrupt):
        go(lab, tmp_path)
    result, _ = go(lab, tmp_path)
    assert result.status == "done" and len(lab.order) == len(set(lab.order)) == 10


def test_nothing_is_begun_without_every_approval(tmp_path):
    lab = FakeLab()
    result, _ = go(lab, tmp_path, approvals(tmp_path, ("run_simulation",)))
    assert result.status == "ask" and not lab.order


def test_asks_if_the_record_does_not_fit_the_runs(tmp_path):
    lab = FakeLab()
    lab.records.append(("prediction", {"ratio": 1, "low": 0.1, "high": 9}))
    result, _ = go(lab, tmp_path)
    assert result.status == "ask" and "not the one that the pilots give" in result.reason
    lab = FakeLab()
    go(lab, tmp_path)
    lab.runs.append(lab.runs[0])
    assert go(lab, tmp_path)[0].status == "ask"


def test_judge_needs_values_and_a_result_that_does_not_hang_on_the_time_step():
    said = {"low": 1.9, "high": 2.1}
    assert cs.judge(said, [1, 1], [2, 2], [1, 1], [2, 2])["verdict"] == "supported"
    assert cs.judge(said, [1, 1], [2, 2], [1, 1], [2.2, 2.2])["verdict"] == "inconclusive"
    assert cs.judge(said, [1, None], [2, 2], [1, 1], [2, 2])["verdict"] == "inconclusive"
    assert cs.judge(said, [1, 1], [3, 3], [1, 1], [3, 3])["verdict"] == "rejected"


def test_pilots_without_a_value_give_no_prediction():
    with pytest.raises(cs.NoPrediction):
        cs.predict(2.0, {0.0: [1.0], -0.25: [None], 0.25: [1.0], 0.5: [1.0]})

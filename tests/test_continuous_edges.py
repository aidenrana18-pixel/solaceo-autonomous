"""Continuous loop stop conditions and CLI argument checks, with cycles stubbed."""
from __future__ import annotations

import io
import json

import pytest

from solaceo_autonomous import continuous as ct
from solaceo_autonomous import cycle


@pytest.fixture(autouse=True)
def no_kill_switch(monkeypatch):
    monkeypatch.setattr(ct, "kill_switch_engaged", lambda: False)


def _run(monkeypatch, outcomes, **kw):
    seq = iter(outcomes)

    def fake_cycle(planner, operator_attests_development_only):
        item = next(seq)
        if isinstance(item, BaseException):
            raise item
        return item
    monkeypatch.setattr(cycle, "run_cycle", fake_cycle)
    out = io.StringIO()
    summary = ct.run_continuously(lambda: None, operator_attests_development_only=True, out=out,
                                  sleep=lambda s: None, interval_seconds=12, **kw)
    return summary, [json.loads(line) for line in out.getvalue().splitlines()]


COMPLETED = {"status": "completed", "run_id": "r", "stages": {"execute": {"operation": "op"},
                                                              "evaluate": {"hypothesis_supported": True}}}


def test_needs_human_stops_the_loop(monkeypatch) -> None:
    summary, log = _run(monkeypatch, [cycle.CycleBlocked("Invention plateau: nothing left")])
    assert summary["reason"] == "needs_human_approved_operation"
    assert log[0]["status"] == "needs_human"


def test_errors_count_toward_consecutive_failures(monkeypatch) -> None:
    summary, log = _run(monkeypatch, [ValueError("bad"), cycle.CycleBlocked("other"), COMPLETED, ValueError("x"),
                                      ValueError("y"), ValueError("z")], max_consecutive_failures=3)
    assert summary == {"event": "stopped", "reason": "too_many_consecutive_failures",
                       "cycles_attempted": 6, "cycles_completed": 1}
    assert [e.get("status") for e in log[:6]] == ["error", "blocked", "completed", "error", "error", "error"]


def test_kill_switch_in_preflight_and_between_waits(monkeypatch) -> None:
    blocked = {"status": "blocked", "stages": {"preflight": {"blockers": ["kill_switch_engaged"]}}}
    summary, _ = _run(monkeypatch, [blocked])
    assert summary["reason"] == "kill_switch_engaged"
    flips = iter([False, False, True, True])
    monkeypatch.setattr(ct, "kill_switch_engaged", lambda: next(flips))
    summary, _ = _run(monkeypatch, [COMPLETED])
    assert summary["reason"] == "kill_switch_engaged"


def test_stop_flag(monkeypatch) -> None:
    stop = ct._StopFlag()
    stop(2, None)
    summary, _ = _run(monkeypatch, [], stop=stop)
    assert summary["reason"] == "stop_requested"


@pytest.mark.parametrize("argv", [
    ["--pending"], ["--interval-minutes", "0.5"], ["--max-cycles", "-1"],
    ["--planner", "ladder"], ["--planner", "gemini"], ["--planner", "invent", "--goal", "g"],
])
def test_cli_argument_errors(argv) -> None:
    with pytest.raises(SystemExit):
        ct.main(argv)


def test_cli_pending(monkeypatch, capsys) -> None:
    monkeypatch.setattr(ct, "untried_operations", lambda dataset: [])
    assert ct.main(["--pending", "--dataset", "d"]) == 4
    monkeypatch.setattr(cycle, "_load_policy", lambda: {"allowed_operations": ["composed_method_v1"]})
    assert ct.main(["--pending", "--dataset", "d", "--planner", "invent"]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[0])["untried_operations"] == []


def test_cli_runs_the_ladder_until_max_cycles(monkeypatch) -> None:
    monkeypatch.setattr(ct, "run_continuously", lambda factory, **kw: {"reason": "max_cycles_reached"})
    monkeypatch.setattr(ct.signal, "signal", lambda *a: None)
    assert ct.main(["--planner", "ladder", "--dataset", "d", "--max-cycles", "1"]) == 0
    monkeypatch.setattr(ct, "run_continuously", lambda factory, **kw: {"reason": "too_many_consecutive_failures"})
    assert ct.main(["--planner", "ladder", "--dataset", "d"]) == 3

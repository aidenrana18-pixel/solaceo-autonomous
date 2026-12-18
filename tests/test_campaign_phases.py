"""The ten-phase report is rebuilt deterministically from saved campaign reports."""
from __future__ import annotations

import json
from pathlib import Path

from solaceo_autonomous.campaign import phases

ROOT = Path(__file__).resolve().parents[1]


def _ev(phase, rating, *, paid=True, state="completed", **extra):
    group = {"candidate": {"k": 9, "n": 10}, "baseline": {"k": 7, "n": 10}, "candidate_only": 2,
             "baseline_only": 0, "exact_mcnemar_p": 0.5}
    return {"phase": phase, "state": state, "paid_evidence": paid, "roadmap_rating": rating, "rating_notes": ["n"],
            "gate_passed": rating >= 9, "baseline_arm": "direct", "frozen_arm": "x", "groups": {"A": group, "B": group},
            **extra}


def _report(name, tracks, reproducible=True):
    return {"campaign": name, "model": "m", "manifest_sha256": name, "reproducible": reproducible, "tracks": tracks}


def test_campaign_1_rebuilds_the_published_ratings(tmp_path):
    doc = phases.write([ROOT / "docs/reports/campaign-1/campaign_report.json"], tmp_path)
    assert {n: p["rating"] for n, p in doc["phases"].items() if p["rating"]} == {"1": 8, "2": 7}
    assert doc["phases_measured"] == 2 and doc["coverage_percent"] == 20
    assert doc["phases"]["2"]["missing_benchmarks"] == ["minif2f"]
    again = tmp_path / "again"
    phases.write([ROOT / "docs/reports/campaign-1/campaign_report.json"], again)
    assert (tmp_path / "phases.json").read_bytes() == (again / "phases.json").read_bytes()
    assert "| 2. Reasoning | 7/10 | proofwriter | minif2f |" in (tmp_path / "PHASES.md").read_text()


def test_latest_paid_result_wins_and_phase_takes_its_weakest_track():
    old = _report("c1", {"planbench_world": _ev(3, 6), "planbench_long": _ev(6, 9)})
    new = _report("c2", {"planbench_world": _ev(3, 9), "planbench_long": _ev(6, 3, paid=False),
                         "planbench_research": _ev(5, 4, state="blocked")})
    doc = phases.build([("a", old), ("b", new)])
    assert doc["phases"]["3"]["rating"] == 9 and doc["phases"]["3"]["tracks"]["planbench_world"]["campaign"] == "c2"
    assert doc["phases"]["6"]["rating"] == 9  # the integration-only rerun does not replace paid evidence
    assert doc["phases"]["5"]["rating"] == 0 and doc["phases"]["5"]["integration_only_tracks"] == ["planbench_research"]
    two = phases.build([("x", _report("c", {"proofwriter": _ev(2, 9), "bbh_logic": _ev(2, 6)}))])
    assert two["phases"]["2"]["rating"] == 6


def test_sub_track_cap_lifts_only_when_every_required_benchmark_is_measured():
    capped = _ev(2, 7, deduction_subtrack_rating=10)
    only_pw = phases.build([("x", _report("c", {"proofwriter": capped}))])
    assert only_pw["phases"]["2"]["rating"] == 7
    both = phases.build([("x", _report("c", {"proofwriter": capped, "minif2f": _ev(2, 9)}))])
    assert both["phases"]["2"]["rating"] == 9 and "no longer apply" in both["phases"]["2"]["notes"][0]
    clutrr = phases.build([("x", _report("c", {"clutrr": _ev(4, 7, learning_subtrack_rating=9)}))])
    assert clutrr["phases"]["4"]["rating"] == 7 and clutrr["phases"]["4"]["missing_benchmarks"] == ["longmemeval"]
    loose = phases.build([("x", _report("c", {"quixbugs": _ev(1, 9), "chartqa": _ev(9, 10)}))])
    assert loose["phases"]["9"]["rating"] == 10 and loose["phases"]["1"]["rating"] == 9
    md = phases.markdown(phases.build([("x", _report("c", {"minif2f": _ev(2, 9)}, reproducible=False))]))
    assert "capped at 7" in md and "NOT reproducible" in md and json.dumps(md)

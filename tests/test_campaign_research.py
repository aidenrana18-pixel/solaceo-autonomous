"""Stage C research registry and evidence-ranked candidate order."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from solaceo_autonomous.campaign import research, runner

REPORTS = sorted(Path(__file__).resolve().parents[1].glob("docs/reports/campaign-*/campaign_report.json"))


def _registry():
    return research.build_registry(json.loads(p.read_text()) for p in REPORTS)


def test_registry_from_saved_campaigns():
    reg = _registry()
    assert {c["campaign"] for c in reg["campaigns"]} >= {"campaign-1", "campaign-2", "campaign-3-minif2f"}
    clutrr = [e for e in reg["experiments"] if e["track"] == "clutrr"]
    fallback = next(e for e in clutrr if e["option"] == "fallback")
    # kept on dev, but the frozen arm lost to the incumbent on a held-aside group: contradicted, not kept
    assert fallback["promoted"] and fallback["contradicted"] and not fallback["kept"]
    assert any(q["kind"] == "contradiction" and q["track"] == "clutrr" for q in reg["open_questions"])
    assert reg["priors"]["by_option"]["heuristic"] == {"kept": 2, "tried": 2}
    assert "| clutrr |" in research.markdown(reg)


def test_scripted_tracks_are_not_evidence():
    report = {"campaign": "x", "tracks": {"t": {"paid_evidence": False, "rounds": [
        {"round": 1, "accepted": "k", "candidates": [{"option": "o", "key": "k", "promote": True}]}]}}}
    assert research.build_registry([report])["experiments"] == []


def test_keep_probability_falls_back_from_track_to_option_to_flat():
    priors = {"by_track": {"t": {"a": {"kept": 3, "tried": 3}}}, "by_option": {"b": {"kept": 0, "tried": 2}}}
    assert research.keep_probability(priors, "t", "a") == (0.8, "track")
    assert research.keep_probability(priors, "u", "b") == (0.25, "option")
    assert research.keep_probability(priors, "t", "c") == (0.5, "none")


def test_prediction_score():
    exps = [{"predicted_keep_probability": 0.8, "kept": True}, {"predicted_keep_probability": 0.4, "kept": False},
            {"predicted_keep_probability": None, "kept": True}]
    assert research.prediction_score(exps) == {"n": 2, "brier": 0.1, "base_rate_brier": 0.25}


def test_choose_candidates_legacy_order_unchanged_and_evidence_order():
    failures = Counter({"wrong_extraction": 16, "unknown_rule": 2, "wrong_composition": 1})
    incumbent = {"validate_extraction": False, "min_support": 1, "fallback": False}
    legacy = runner.choose_candidates("clutrr", failures, incumbent, {"named_links"})
    assert [p["option"] for p in legacy] == ["validate_extraction", "fallback"]
    assert set(legacy[0]) == {"option", "options", "key", "targeted_failures"}
    priors = {"by_track": {"clutrr": {"validate_extraction": {"kept": 0, "tried": 8},
                                      "fallback": {"kept": 4, "tried": 4}}}, "by_option": {}}
    ranked = runner.choose_candidates("clutrr", failures, incumbent, {"named_links"}, priors)
    # fallback 2 x 0.83 / 2 = 0.83 > validate 16 x 0.1 / 3 = 0.53 > min_support 1 x 0.5 / 1 = 0.5
    assert [p["option"] for p in ranked] == ["fallback", "validate_extraction"]
    assert ranked[0]["predicted_keep_probability"] == 0.833333 and ranked[0]["prior_source"] == "track"


def test_improve_writes_predictions_before_each_experiment(monkeypatch, tmp_path):
    from decimal import Decimal
    from types import SimpleNamespace
    kinds = runner.TRACKS["clutrr"].KINDS
    tasks = [f"t{i}" for i in range(20)]

    def grades(options):  # incumbent fails 10 tasks; the fallback option fixes them all
        fixed = options.get("fallback")
        return {t: {"correct": fixed or i >= 10, "kind": kinds[0], "category": "ok" if i >= 10 else "unknown_rule"}
                for i, t in enumerate(tasks)}

    arms = {}
    monkeypatch.setattr(runner, "run_arm", lambda ctx, track, group, arm, options: arms.__setitem__(arm, options))
    monkeypatch.setattr(runner, "grade_arms", lambda ctx, track, group, keys: {k: grades(arms[k]) for k in keys})
    monkeypatch.setattr(runner, "cost_of", lambda *a: Decimal(0))
    priors = {"by_track": {}, "by_option": {"fallback": {"kept": 2, "tried": 2}}}
    ctx = SimpleNamespace(root=tmp_path, manifest={"research_priors": priors})
    frozen, history = runner.improve(ctx, "clutrr")
    assert frozen["fallback"] is True
    cand = history[0]["candidates"][0]
    assert cand["option"] == "fallback" and cand["promote"]
    assert cand["predicted_keep_probability"] == 0.75 and cand["prior_source"] == "option"
    assert cand["expected_gain"] == 7.5 and cand["priority"] == 3.75  # 10 failures x 0.75, cost rank 1

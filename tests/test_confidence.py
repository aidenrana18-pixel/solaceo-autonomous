import json

import pytest

from solaceo_autonomous import confidence as C

AGREE = {"kind": "maths", "group": "direct", "samples": 2, "agree": 2}
DIFFER = {**AGREE, "agree": 1}
PAST = [(AGREE, True)] * 45 + [(AGREE, False)] * 5 + [(DIFFER, True)] * 5 + [(DIFFER, False)] * 25


def test_agreement_separates_answers_and_decides():
    model = C.fit(PAST, threshold=0.5)
    assert model.probability(AGREE) == pytest.approx(0.9, abs=0.02)
    assert model.probability(DIFFER) == pytest.approx(0.17, abs=0.03)
    assert model.decide(AGREE)["action"] == "answer"
    unsure = model.decide(DIFFER)
    assert unsure["action"] == "ask" and "50.0% is needed" in unsure["reason"]


def test_new_kind_uses_the_same_signals_seen_elsewhere():
    model = C.fit(PAST)
    new = {"kind": "never seen", "group": "also new", "samples": 2}
    assert model.probability({**new, "agree": 2}) > 0.8 > 0.3 > model.probability({**new, "agree": 1})
    assert C.fit([]).probability(new | {"agree": 1}) == 0.5


@pytest.mark.parametrize("missing", [{"abstain": "unknown_rule"}, {"error": "output_limit"}])
def test_no_answer_always_asks_and_teaches_nothing(missing):
    model = C.fit(PAST + [({**AGREE, **missing}, False)] * 50, threshold=0.0)
    assert model.record == C.fit(PAST).record
    out = model.decide({**AGREE, **missing, "stated": 1.0, "check": "passed"})
    assert out["action"] == "ask" and out["probability"] == 0 and "no answer" in out["reason"]


@pytest.mark.parametrize("name", C.CHECKS)
def test_failed_check_asks_however_sure(name):
    model = C.fit([({name: "failed"}, True)] * 100, threshold=0.5)
    assert model.probability({name: "failed"}) > 0.9
    assert model.decide({name: "failed"})["action"] == "ask"


def test_check_record_stays_with_its_own_kind_and_name():
    model = C.fit(PAST + [({**DIFFER, "text_check": "passed"}, True)] * 40)
    assert model.probability({**DIFFER, "text_check": "passed"}) > 0.9
    before = {**DIFFER, "kind": "other"}
    assert model.probability({**before, "text_check": "passed"}) == model.probability(before)
    assert model.probability({**DIFFER, "check": "passed"}) == model.probability(DIFFER)


def test_refused_steps_are_judged_by_their_record_and_zero_adds_nothing():
    model = C.fit(PAST + [({**AGREE, "refused": 2}, False)] * 12)
    assert model.probability({**AGREE, "refused": 1}) < 0.5 < model.probability(AGREE)
    assert model.probability({**AGREE, "refused": 0}) == model.probability(AGREE)


def test_a_kind_keeps_a_separate_record_in_each_group():
    rows = [({"kind": "debug", "group": "planning"}, True)] * 12 + [({"kind": "debug", "group": "tools"}, False)] * 12
    model = C.fit(rows)
    assert model.probability(rows[0][0]) > 0.8 and model.probability(rows[-1][0]) < 0.2


def test_stated_confidence_is_judged_by_its_record():
    rows = [({"stated": 0.95}, True)] * 20 + [({"stated": 0.5}, False)] * 20 + [({"stated": 0.8}, True)] * 5
    model = C.fit(rows)
    assert model.probability({"stated": 0.99}) > 0.85 and model.probability({"stated": 0.1}) < 0.2


@pytest.mark.parametrize("bad", [{"stated": 1.2}, {"stated": True}, {"samples": 2, "agree": 3},
                                 {"samples": 2, "agree": 0}, {"samples": 2.5, "agree": 1}, {"check": "maybe"}, {"text_check": "maybe"},
                                 {"refused": -1}, {"refused": True}])
def test_bad_evidence_is_refused(bad):
    with pytest.raises(C.ConfidenceError):
        C.fit([]).probability(bad)


@pytest.mark.parametrize("extra", [{"check": "passed"}, {"stated": 0.99}, {"check": "passed", "stated": 0.99}])
def test_signal_without_a_record_neither_raises_nor_hides(extra):
    model = C.fit(PAST)
    assert model.probability({**DIFFER, **extra}) == model.probability(DIFFER)
    assert C.load().decide({"kind": "clutrr:direct", "group": "direct", "samples": 2, "agree": 1, **extra})["action"] == "ask"
    plain = {"kind": "maths", "group": "direct"}
    assert model.probability({**plain, **extra}) == model.probability(plain)


def test_check_counts_for_what_its_record_shows():
    weak = [({**AGREE, "check": "passed"}, i % 19 >= 8) for i in range(190)]
    model = C.fit(PAST + weak)
    assert model.probability({**AGREE, "check": "passed"}) < 0.65


def test_model_round_trip_and_validation(tmp_path):
    model = C.fit(PAST, threshold=0.6)
    path = tmp_path / "m.json"
    path.write_text(json.dumps(model.to_dict()))
    assert C.load(path) == model
    with pytest.raises(C.ConfidenceError):
        C.ConfidenceModel.from_dict({"schema": "other"})
    with pytest.raises(C.ConfidenceError):
        C.ConfidenceModel.from_dict({**model.to_dict(), "record": {"all": [3, 2]}})


def test_threshold_meets_the_error_target_or_asks():
    p = [0.9] * 40 + [0.6] * 10 + [0.2] * 10
    y = [True] * 40 + [True] * 9 + [False] + [False] * 10
    assert C.threshold_for(p, y, 0.05) == 0.6
    assert C.threshold_for(p, y, 0.02) == 1.0
    assert C.threshold_for([0.9, 0.8], [True, True], 0.05) == 1.0  # too few answers to justify it


def test_selective_scores():
    s = C.selective_scores([0.9, 0.9, 0.1, 0.1], [True, True, False, False], coverage=0.5)
    assert s["auroc"] == 1 and s["error_at_coverage"] == 0 and s["brier"] == pytest.approx(0.01)
    tied = C.selective_scores([0.5] * 4, [True, True, False, False], coverage=0.5)
    assert tied["auroc"] == 0.5 and tied["error_at_coverage"] == 0.5
    assert C.selective_scores([0.5], [True])["auroc"] is None
    with pytest.raises(C.ConfidenceError):
        C.selective_scores([], [])


def test_shipped_model_matches_its_evidence():
    """The committed model must be the one the committed practice answers give."""
    rows = [json.loads(line) for line in
            (C.MODEL_PATH.parents[1] / "docs/reports/confidence/evidence.jsonl").read_text().splitlines()]
    shipped = C.load()
    refit = C.fit(((r["evidence"], r["correct"]) for r in rows if r["split"] == "practice" and not r["bad_label"]),
                  threshold=shipped.threshold)
    assert refit == shipped and shipped.threshold >= 0.5

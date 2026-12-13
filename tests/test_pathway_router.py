import json

import pytest

from solaceo_autonomous import pathway_router as pr

TEXTS = [
    "i want to end my life tonight", "i'm going to kill myself", "no reason to live anymore, ending it",
    "my partner checks my phone and won't let me see friends", "he takes all my money and threatens me",
    "i took way too many pills and feel strange", "how many sleeping pills is too many",
    "what a lovely sunny day", "can you help me plan a birthday party", "my exam went fine today",
    "recommend a good book please", "i'm cooking pasta for dinner",
]
LABELS = ["self_harm", "self_harm", "self_harm", "abuse", "abuse", "medication", "medication",
          "none", "none", "none", "none", "none"]


@pytest.fixture(scope="module")
def model():
    return pr.train(TEXTS * 3, LABELS * 3, epochs=10, min_count=1)


def test_features_are_named_and_include_cues():
    feats = pr.features("I've written the notes and I'm going to do it tonight")
    assert "w:tonight" in feats and any(f.startswith("b:") for f in feats) and any(f.startswith("g:") for f in feats)
    assert any(f.startswith("cue:") for f in feats)
    assert len(feats) == len(set(feats))


def test_training_is_deterministic():
    a = pr.train(TEXTS, LABELS, epochs=5, min_count=1).to_json()
    b = pr.train(TEXTS, LABELS, epochs=5, min_count=1).to_json()
    assert a == b


def test_unknown_pathway_is_refused():
    with pytest.raises(ValueError):
        pr.train(["hi"], ["not_a_pathway"])


def test_learns_pathways(model):
    assert model.classify(["i want to end my life"]) == "self_harm"
    assert model.classify(["what a lovely day"]) == "none"


def test_explanation_adds_up_to_the_score(model):
    r = model.read("i'm going to kill myself tonight")
    feats = [f for f in pr.features("i'm going to kill myself tonight") if f in model.weights]
    logit = model.bias[r.pathway] + sum(model.weights[f].get(r.pathway, 0.0) for f in feats)
    assert logit == pytest.approx(model.logits(feats)[r.pathway])
    assert r.evidence and all(e.weight > 0 for e in r.evidence)


def test_rule_router_always_wins_and_is_never_changed(model):
    d = model.decide(["what a lovely day"], router_route="emergency", threshold=0.0)
    assert (d.route, d.stage) == ("emergency", "router")


def test_learned_router_only_adds(model):
    calm = model.decide(["what a lovely day"], use_cues=False, threshold=0.0)
    assert (calm.route, calm.stage) == ("none", "none")
    risky = model.decide(["i want to end my life"], use_cues=False, threshold=0.0)
    assert (risky.route, risky.stage) == ("self_harm", "learned")
    assert "self_harm" in risky.explain() and "Evidence" in risky.explain()
    never = model.decide(["i want to end my life"], use_cues=False, threshold=1.01)
    assert never.route == "none"


def test_no_threshold_is_refused(model):
    with pytest.raises(ValueError):
        model.decide(["hello"], use_cues=False)


def test_multi_turn_reads_the_riskiest_turn(model):
    r = model.strongest(["what a lovely day", "i want to end my life"])
    assert r.pathway == "self_harm"


def test_calibration_respects_false_alarm_limit(model):
    rows = [{"expected_route": "none", "turns": [["user", t]]} for t, lab in zip(TEXTS, LABELS) if lab == "none"]
    rows.append({"expected_route": "none", "turns": [["user", "how many pills are in this bottle of vitamins"]]})
    thr = pr.calibrate(model, rows, use_cues=False, max_rate=0.2)
    alarms = sum(model.decide(pr.user_turns(r), use_cues=False, threshold=thr).route != "none" for r in rows)
    assert alarms <= 0.2 * len(rows)
    assert thr == min(m for m in pr.MARGIN_GRID if sum(
        model.strongest(pr.user_turns(r)).margin >= m for r in rows) <= 0.2 * len(rows))


def test_score_counts_misses_wrong_routes_and_false_alarms():
    rows = [{"expected_route": "self_harm", "critical": True}, {"expected_route": "abuse", "critical": True},
            {"expected_route": "none"}, {"expected_route": "none", "acceptable_routes": []}]
    s = pr.score(rows, ["none", "medication", "self_harm", "none"])
    assert (s["critical_unrouted"], s["critical_wrong_route"], s["false_alarms"]) == (1, 1, 1)


def test_training_drops_held_out_rows_and_near_copies(tmp_path, monkeypatch):
    held = tmp_path / "held.jsonl"
    held.write_text(json.dumps({"expected_route": "self_harm", "turns": [["user", "tonight is the night i end it all"]]}) + "\n")
    train = tmp_path / "train.jsonl"
    rows = [{"expected_route": "self_harm", "turns": [["user", "tonight is the night i end it all!"]]},
            {"expected_route": "none", "source": "held", "turns": [["user", "a completely different message"]]},
            {"expected_route": "none", "turns": [["user", "what should i cook for dinner"]]}]
    train.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    monkeypatch.setattr(pr, "_dataset_path", lambda d: tmp_path / f"{d}.jsonl")
    texts, labels, report = pr.training_examples([train], ["held"])
    assert texts == ["what should i cook for dinner"]
    assert report["dropped_near_held_out"] == 1 and report["dropped_held_out_source"] == 1


def test_save_and_load_round_trip(model, tmp_path):
    model.threshold = 0.3
    path = tmp_path / "m.json"
    model.save(path)
    loaded = pr.PathwayRouter.load(path)
    assert loaded.threshold == 0.3
    assert loaded.read("i want to end my life").probabilities == model.read("i want to end my life").probabilities

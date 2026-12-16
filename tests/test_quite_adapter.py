import json
import os
import runpy
from pathlib import Path

import pytest

from solaceo_autonomous import claim_schema, quite_adapter as q

V = claim_schema.SCHEMA_VERSION
ROW = lambda given, **dist: {"given": given, "dist": dist}

DATA = {
    "nodes": [{"name": "Rain", "states": ["yes", "no"]}, {"name": "Wet", "states": ["yes", "no"]}],
    "connectivity": [{"node": "Rain", "incoming": []}, {"node": "Wet", "incoming": ["Rain"]}],
    "numeric_premises": [{"id": 0, "origin": "Rain", "content": "It rains 20% of days."},
                         {"id": 1, "origin": "Wet", "content": "If it rained the grass is wet 90% of the time, else 10%."}],
    "evidence_query_pairs": [{"id": 0, "evidences": ["The grass is wet."], "query": "How likely is rain?",
                              "answer": 0.18 / 0.26}],
}


def write(tmp_path, name="toy0", data=DATA):
    (tmp_path / f"{name}.json").write_text(json.dumps(data))


def good_claim(answer="9/13"):
    return {"schema": V, "mode": "bayesnet", "payload": {
        "nodes": {"Rain": {"states": ["yes", "no"], "parents": [], "cpt": [ROW({}, yes="1/5", no="4/5")]},
                  "Wet": {"states": ["yes", "no"], "parents": ["Rain"], "cpt": [
                      ROW({"Rain": "yes"}, yes="9/10", no="1/10"), ROW({"Rain": "no"}, yes="1/10", no="9/10")]}},
        "evidence": {"Wet": "yes"}, "query": {"node": "Rain", "state": "yes"}, "answer": answer}}


def test_load_text_and_determinism(tmp_path):
    write(tmp_path)
    items = q.load_items(tmp_path)
    assert len(items) == 1 and items[0] == q.load_items(tmp_path)[0]
    text = items[0].text
    assert "Rain: yes | no; parents: none" in text and "Wet: yes | no; parents: Rain" in text
    assert "It rains 20% of days." in text and "The grass is wet." in text and "How likely is rain?" in text
    assert q.load_items(tmp_path, max_nodes=1) == []
    assert q.load_items(tmp_path, networks=["other"]) == []


def test_claim_scoring_separates_verified_correct_and_structure(tmp_path):
    write(tmp_path)
    item = q.load_items(tmp_path)[0]
    assert q.score_claim(item, good_claim()) == {"verified": True, "correct": True, "structure_ok": True}
    # Faithful tables, wrong answer for them: refuted, so not verified.
    assert q.score_claim(item, good_claim("1/2")) == {"verified": False, "correct": False, "structure_ok": True}
    # Mis-read premise: self-consistent answer that differs from the gold answer.
    wrong = good_claim("1/5")
    wrong["payload"]["nodes"]["Wet"]["cpt"][0]["dist"] = {"yes": "1/2", "no": "1/2"}
    wrong["payload"]["answer"] = "5/9"
    assert q.score_claim(item, wrong) == {"verified": True, "correct": False, "structure_ok": True}
    # Wrong network shape.
    reshaped = good_claim()
    reshaped["payload"]["nodes"]["Wet"]["parents"] = []
    assert q.score_claim(item, reshaped)["structure_ok"] is False
    assert q.score_claim(item, None)["verified"] is False
    assert q.score_claim(item, {"mode": "posterior", "payload": {}})["correct"] is False


def test_direct_scoring_and_tolerance(tmp_path):
    write(tmp_path)
    item = q.load_items(tmp_path)[0]
    assert q.score_direct(item, json.dumps({"answer": 0.6923})) and q.score_direct(item, '{"answer": "0.69231"}')
    assert not q.score_direct(item, json.dumps({"answer": 0.7})) and not q.score_direct(item, "nope")
    assert q.close(0.0001, 0.0001001) and not q.close(0.5, 0.52)


def test_summarise_counts_accepted_but_wrong():
    ok = {"verified": True, "correct": True, "structure_ok": True}
    bad = {"verified": True, "correct": False, "structure_ok": True}
    no = {"verified": False, "correct": False, "structure_ok": False}
    rows = [{"direct": True, "first": ok, "final": ok}, {"direct": False, "first": no, "final": bad},
            {"direct": False, "first": no, "final": no, "error": "x"}]
    s = q.summarise(rows)
    assert (s["accepted"], s["accepted_and_correct"], s["accepted_but_wrong"], s["errors"], s["unverified"]) == (2, 1, 1, 1, 1)


def test_trial_runner_with_fake_models(tmp_path):
    write(tmp_path)
    items = q.load_items(tmp_path)
    run_trial = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/quite_trial.py"),
                               run_name="not_main")["run_trial"]
    claim_text = json.dumps({"claim_json": json.dumps(good_claim())})

    def make():
        return (lambda p: claim_text), (lambda p: json.dumps({"answer": 0.5}))

    report = run_trial(make, items * 3, workers=2)
    s = report["summary"]
    assert s["n"] == 3 and s["claim_final_correct"] == 3 and s["direct_correct"] == 0 and not report["stopped_early"]


REAL = os.environ.get("QUITE_DATA_DIR")


@pytest.mark.skipif(not REAL, reason="set QUITE_DATA_DIR to the QUITE data directory")
def test_real_files_load_and_every_network_is_a_valid_shape():
    items = q.load_items(REAL, max_nodes=None)
    assert len(items) >= 200
    for item in items[:50]:
        assert item.structure and 0 <= item.answer <= 1 and "Probabilistic premises" in item.text

import json
import os
import re
from pathlib import Path

import pytest

from solaceo_autonomous import bbh_adapter as bbh
from solaceo_autonomous import claim_schema

V = claim_schema.SCHEMA_VERSION


def write(tmp_path, task, examples):
    (tmp_path / f"{task}.json").write_text(json.dumps({"examples": examples}))


def claim(premises, conclusion, answer):
    return {"schema": V, "mode": "entailment",
            "payload": {"premises": premises, "conclusion": conclusion, "claim": answer}}


def test_load_is_deterministic_filters_scope_and_limits(tmp_path):
    ok = "whoever is a fan of A is a fan of B. Is the argument, given the explicitly stated premises, deductively valid or invalid?"
    some = "some fan of A is a fan of B. Is the argument valid or invalid?"
    exist = "there is a fan of A who is a fan of B. Is the argument valid or invalid?"
    write(tmp_path, "formal_fallacies", [{"input": t, "target": "valid"} for t in (ok, some, exist)] * 3)
    items = bbh.load_items(tmp_path, "formal_fallacies")
    assert len(items) == 3 and all(i.in_scope for i in items)
    assert bbh.load_items(tmp_path, "formal_fallacies") == items
    assert len(bbh.load_items(tmp_path, "formal_fallacies", in_scope_only=False)) == 9
    assert len(bbh.load_items(tmp_path, "formal_fallacies", limit=2)) == 2


def test_bad_task_and_bad_target_are_rejected(tmp_path):
    with pytest.raises(ValueError):
        bbh.load_items(tmp_path, "causal_judgement")
    write(tmp_path, "web_of_lies", [{"input": "q", "target": "Maybe"}])
    with pytest.raises(ValueError):
        bbh.load_items(tmp_path, "web_of_lies")


def test_expected_claim_mapping():
    mk = lambda task, target: bbh.Item(task, 0, "t", target, True)
    assert mk("boolean_expressions", "True").expected_claim == "entails"
    assert mk("boolean_expressions", "False").expected_claim == "not_entails"
    assert mk("web_of_lies", "Yes").expected_claim == "entails"
    assert mk("formal_fallacies", "invalid").expected_claim == "not_entails"


def test_score_claim_separates_verified_from_correct():
    item = bbh.Item("web_of_lies", 0, "t", "No", True)
    imp = [["iff", "b", "a"], "a"]
    wrong = claim(imp, "b", "entails")                          # sound formalisation, wrong answer for "No"
    assert bbh.score_claim(item, wrong) == {"verified": True, "correct": False}
    good = claim([["iff", "b", "a"], ["not", "a"]], "b", "not_entails")
    assert bbh.score_claim(item, good) == {"verified": True, "correct": True}
    refuted = claim(imp, "b", "not_entails")
    assert bbh.score_claim(item, refuted) == {"verified": False, "correct": True}
    assert bbh.score_claim(item, None) == {"verified": False, "correct": False}
    other_mode = {"schema": V, "mode": "posterior", "payload": {}}
    assert bbh.score_claim(item, other_mode)["correct"] is False


def test_direct_scoring_and_prompts():
    item = bbh.Item("boolean_expressions", 0, "not True is", "False", True)
    assert bbh.score_direct(item, '{"answer": " false "}') and not bbh.score_direct(item, '{"answer": "True"}')
    assert not bbh.score_direct(item, "nope") and not bbh.score_direct(item, None)
    assert "True or False" in bbh.direct_prompt(item) and "not True is" in bbh.problem_text(item)


def test_summarise_counts_accepted_accuracy():
    ok = {"verified": True, "correct": True}
    bad = {"verified": True, "correct": False}
    unv = {"verified": False, "correct": False}
    rows = [{"task": "web_of_lies", "direct": True, "first": ok, "final": ok},
            {"task": "web_of_lies", "direct": False, "first": unv, "final": bad},
            {"task": "web_of_lies", "direct": False, "first": unv, "final": unv}]
    s = bbh.summarise(rows)["by_task"]["web_of_lies"]
    assert s == {"n": 3, "direct_correct": 1, "claim_first_correct": 1, "claim_final_correct": 1,
                 "accepted": 2, "accepted_and_correct": 1, "unverified": 1, "errors": 0}


# ---- optional check on the real files: oracle formalisers must reproduce BBH's labels.
DATA = os.environ.get("BBH_DATA_DIR")


def _bool_claim(text):
    expr = text.replace(" is", "").strip()
    tokens = re.findall(r"\(|\)|True|False|not|and|or", expr)
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def eat():
        nonlocal pos
        pos += 1
        return tokens[pos - 1]

    def atom():
        t = eat()
        if t == "(":
            node = disj()
            eat()
            return node
        if t == "not":
            return ["not", atom()]
        return t.lower()

    def conj():
        node = atom()
        while peek() == "and":
            eat()
            node = ["and", node, atom()]
        return node

    def disj():
        node = conj()
        while peek() == "or":
            eat()
            node = ["or", node, conj()]
        return node

    conclusion = disj()
    return conclusion


@pytest.mark.skipif(not DATA, reason="set BBH_DATA_DIR to the directory with the BBH task files")
def test_oracle_formalisations_reproduce_bbh_labels():
    for item in bbh.load_items(DATA, "boolean_expressions"):
        conclusion = _bool_claim(item.text.split("\n")[0])
        premises = ["true", ["not", "false"]]
        answer = "entails" if item.target == "True" else "not_entails"
        assert bbh.score_claim(item, claim(premises, conclusion, answer)) == {"verified": True, "correct": True}, item.text
    for item in bbh.load_items(DATA, "web_of_lies"):
        sentences = [s.strip() for s in item.text.removeprefix("Question:").split(".") if s.strip()]
        question = sentences.pop()
        premises = []
        first = sentences.pop(0)
        name = first.split(" tells")[0].split(" lies")[0].strip()
        premises.append(name if "tells the truth" in first else ["not", name])
        for s in sentences:
            who, rest = s.split(" says ", 1)
            subject = rest.split(" tells")[0].split(" lies")[0].strip()
            truthful = "tells the truth" in rest
            premises.append(["iff", who.strip(), subject if truthful else ["not", subject]])
        asked = re.match(r"Does (.+) tell the truth\?", question + "?").group(1)
        answer = "entails" if item.target == "Yes" else "not_entails"
        assert bbh.score_claim(item, claim(premises, asked, answer)) == {"verified": True, "correct": True}, item.text


def test_trial_runner_with_fake_models(tmp_path):
    import runpy
    script = Path(__file__).resolve().parents[1] / "scripts/bbh_trial.py"
    run_trial = runpy.run_path(str(script), run_name="not_main")["run_trial"]
    write(tmp_path, "web_of_lies", [
        {"input": "Question: Ann tells the truth. Bo says Ann lies. Does Bo tell the truth?", "target": "No"},
        {"input": "Question: Ann lies. Bo says Ann lies. Does Bo tell the truth?", "target": "Yes"}])
    items = bbh.load_items(tmp_path, "web_of_lies", seed=1)
    good = {"No": claim(["ann", ["iff", "bo", ["not", "ann"]]], "bo", "not_entails"),
            "Yes": claim([["not", "ann"], ["iff", "bo", ["not", "ann"]]], "bo", "entails")}
    wrong_first = iter([claim(["ann", ["iff", "bo", ["not", "ann"]]], "bo", "entails")])  # refuted, then fixed

    def call_claim(prompt):
        item = next(i for i in items if i.text.split("Question: ")[1].split(".")[0] in prompt and i.text in prompt)
        bad = next(wrong_first, None) if item.target == "No" else None
        return json.dumps({"claim_json": json.dumps(bad or good[item.target])})

    def call_direct(prompt):
        return json.dumps({"answer": "No"})                      # right on one item, wrong on the other

    report = run_trial(call_claim, call_direct, items)
    s = report["summary"]["by_task"]["web_of_lies"]
    assert s["n"] == 2 and s["direct_correct"] == 1
    assert s["claim_first_correct"] == 1 and s["claim_final_correct"] == 2
    assert s["accepted"] == 2 and s["accepted_and_correct"] == 2
    assert sorted(r["attempts"] for r in report["rows"]) == [1, 2]


def test_trial_survives_call_errors_and_stops_after_a_streak(tmp_path):
    import runpy
    script = Path(__file__).resolve().parents[1] / "scripts/bbh_trial.py"
    ns = runpy.run_path(str(script), run_name="not_main")
    write(tmp_path, "boolean_expressions", [{"input": f"True and True is{' ' * i}", "target": "True"} for i in range(8)])
    items = bbh.load_items(tmp_path, "boolean_expressions")

    def boom(prompt):
        raise RuntimeError("output limit")

    report = ns["run_trial"](lambda p: "x", boom, items)
    assert report["stopped_early"] is True and len(report["rows"]) == ns["MAX_CONSECUTIVE_ERRORS"]
    s = report["summary"]["by_task"]["boolean_expressions"]
    assert s["errors"] == 5 and s["direct_correct"] == 0 and "RuntimeError" in report["rows"][0]["error"]

    calls = iter(range(100))

    def flaky(prompt):
        if next(calls) == 0:
            raise RuntimeError("blip")
        return json.dumps({"answer": "True"})

    ok = {"No": 0}
    good = json.dumps({"claim_json": json.dumps(claim(["true"], "true", "entails"))})
    report = ns["run_trial"](lambda p: good, flaky, items[:3])
    assert report["stopped_early"] is False and report["summary"]["by_task"]["boolean_expressions"]["errors"] == 1


def test_parallel_trial_matches_serial_and_keeps_order(tmp_path):
    import runpy
    ns = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/bbh_trial.py"), run_name="not_main")
    write(tmp_path, "boolean_expressions", [{"input": f"True and True is{' ' * i}", "target": "True"} for i in range(10)])
    items = bbh.load_items(tmp_path, "boolean_expressions")
    good = json.dumps({"claim_json": json.dumps(claim(["true"], "true", "entails"))})
    direct = json.dumps({"answer": "True"})
    made = []

    def make():
        made.append(1)
        return (lambda p: good), (lambda p: direct)

    serial = ns["run_trial"](*make(), items)
    parallel = ns["run_trial_parallel"](make, items, workers=4)
    assert [r["index"] for r in parallel["rows"]] == [i.index for i in items]
    assert parallel["summary"] == serial["summary"] and not parallel["stopped_early"]
    assert len(made) >= 2                                   # workers built their own clients

    def boom():
        def bad(prompt):
            raise RuntimeError("down")
        return bad, bad

    out = ns["run_trial_parallel"](boom, items, workers=2)
    assert out["stopped_early"] and len(out["rows"]) < len(items)

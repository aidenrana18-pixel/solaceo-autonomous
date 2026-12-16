import json
import runpy
from pathlib import Path

from solaceo_autonomous import claim_prompt as cp
from solaceo_autonomous import claim_schema
from solaceo_autonomous import reasoning_verifiers as rv

V = claim_schema.SCHEMA_VERSION
IMP = ["implies", "p", "q"]
GOOD = {"schema": V, "mode": "entailment", "payload": {"premises": [IMP, "p"], "conclusion": "q", "claim": "entails"}}
REF = {"schema": V, "mode": "entailment", "payload": {"premises": [IMP, "p"], "conclusion": "q", "claim": "entails"}}


def wrap(claim):
    return json.dumps({"claim_json": json.dumps(claim)})


def test_parse_accepts_wrapper_bare_and_fences():
    assert cp.parse_claim_text(wrap(GOOD))[0] == GOOD
    assert cp.parse_claim_text(json.dumps(GOOD))[0] == GOOD
    assert cp.parse_claim_text("```json\n" + json.dumps(GOOD) + "\n```")[0] == GOOD
    for bad in ("not json", "[1]", None, json.dumps({"claim_json": "oops"}), json.dumps({"claim_json": "[1]"})):
        assert cp.parse_claim_text(bad)[0] is None


def test_prompt_contains_schema_problem_and_feedback():
    text = cp.build_prompt("Is it so?", "status=refuted")
    assert V in text and "Is it so?" in text and "status=refuted" in text
    assert "previous claim" not in cp.build_prompt("x")


def test_answer_correct_uses_reference_formalisation_not_the_models():
    wrong_form = {**GOOD, "payload": {"premises": ["p"], "conclusion": "p", "claim": "entails"}}
    assert claim_schema.verify_claim(wrong_form).ok          # self-consistent on its own formalisation
    assert cp.answer_correct(wrong_form, REF)                # and its answer matches the reference here
    flipped = {**GOOD, "payload": {**GOOD["payload"], "claim": "not_entails"}}
    assert claim_schema.verify_claim(flipped).status == rv.REFUTED
    assert not cp.answer_correct(flipped, REF)
    assert not cp.answer_correct({**GOOD, "mode": "posterior"}, REF)
    assert not cp.answer_correct({"mode": "entailment", "payload": {}}, REF)


def test_self_consistent_but_wrong_answer_is_detected():
    # Model formalised the problem wrongly; the verifier passes it, the reference does not.
    unfaithful = {**GOOD, "payload": {"premises": [IMP, "q"], "conclusion": "p", "claim": "not_entails"}}
    assert claim_schema.verify_claim(unfaithful).ok
    assert not cp.answer_correct(unfaithful, REF)


def test_solve_retries_once_with_witness_then_stops():
    flipped = {**GOOD, "payload": {**GOOD["payload"], "claim": "not_entails"}}
    prompts = []
    replies = iter([wrap(flipped), wrap(GOOD)])

    def call(prompt):
        prompts.append(prompt)
        return next(replies)

    result = cp.solve(call, "problem", REF)
    assert [a["status"] for a in result["attempts"]] == [rv.REFUTED, rv.VERIFIED]
    assert "status=refuted" in prompts[1] and "status=refuted" not in prompts[0]
    assert result["final"]["answer_correct"] is True
    assert len(prompts) == 2


def test_solve_does_not_retry_after_success_and_caps_retries():
    calls = []
    cp.solve(lambda p: calls.append(p) or wrap(GOOD), "x", REF)
    assert len(calls) == 1
    calls.clear()
    out = cp.solve(lambda p: calls.append(p) or "garbage", "x", REF, retries=2)
    assert len(calls) == 3 and out["final"]["status"] == rv.UNVERIFIABLE and not out["final"]["answer_correct"]


def test_summarise_counts_first_attempt_and_retry_separately():
    flipped = {**GOOD, "payload": {**GOOD["payload"], "claim": "not_entails"}}
    seq = iter([wrap(flipped), wrap(GOOD), wrap(GOOD)])
    results = [cp.solve(lambda p: next(seq), "x", REF) for _ in range(2)]
    s = cp.summarise(results)
    assert s["problems"] == 2 and s["retries_used"] == 1
    assert s["first_attempt"]["verified"] == 1 and s["after_retry"]["verified"] == 2
    assert s["first_attempt"]["answer_correct"] == 1 and s["after_retry"]["answer_correct"] == 2


def test_trial_references_are_all_valid_and_pass_themselves():
    script = Path(__file__).resolve().parents[1] / "scripts/claim_trial.py"
    problems = runpy.run_path(str(script), run_name="not_main")["PROBLEMS"]
    assert len(problems) == 8
    for text, reference in problems:
        assert text and claim_schema.verify_claim(reference).ok, text
        assert cp.answer_correct(reference, reference)

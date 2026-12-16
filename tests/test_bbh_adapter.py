import json

from solaceo_autonomous import bbh_adapter as ba
from solaceo_autonomous.claim_schema import SCHEMA_VERSION as V


def reply(answer, mode, payload):
    return json.dumps({"answer": answer, "claim_json": json.dumps({"schema": V, "mode": mode, "payload": payload})})


def fixed(*outputs):
    it = iter(outputs)
    seen = []

    def call(prompt):
        seen.append(prompt)
        return next(it)
    call.seen = seen
    return call


WEB = {"task": "web_of_lies", "index": 0, "target": "No",
       "input": "Question: Sherrie tells the truth. Vernell says Sherrie lies. Does Vernell tell the truth?"}
WEB_PREMISES = ["sherrie", ["iff", "vernell", ["not", "sherrie"]]]


def test_correct_verified_web_of_lies():
    r = ba.solve_item(fixed(reply("No", "entailment",
                                  {"premises": WEB_PREMISES, "conclusion": "vernell", "claim": "not_entails"})), WEB)
    a = r["final"]
    assert a["status"] == "verified" and a["answer_correct"] and a["claim_matches"] is True
    assert len(r["attempts"]) == 1


def test_refuted_claim_retries_with_witness_once():
    call = fixed(reply("Yes", "entailment", {"premises": WEB_PREMISES, "conclusion": "vernell", "claim": "entails"}),
                 reply("No", "entailment", {"premises": WEB_PREMISES, "conclusion": "vernell", "claim": "not_entails"}))
    r = ba.solve_item(call, WEB)
    assert [a["status"] for a in r["attempts"]] == ["refuted", "verified"]
    assert "found wrong" in call.seen[1]
    assert r["final"]["answer_correct"]


def test_verified_but_wrong_is_counted_not_hidden():
    # A wrong formalisation ("says Sherrie tells the truth") verifies but gives the wrong answer.
    bad = ["sherrie", ["iff", "vernell", "sherrie"]]
    r = ba.solve_item(fixed(reply("Yes", "entailment", {"premises": bad, "conclusion": "vernell", "claim": "entails"})), WEB)
    s = ba.summarise([r])["overall"]
    assert s["verified_but_wrong"] == 1 and s["verified_and_correct"] == 0


def test_answer_claim_mismatch_and_garbage():
    r = ba.solve_item(fixed(reply("Yes", "entailment",
                                  {"premises": WEB_PREMISES, "conclusion": "vernell", "claim": "not_entails"})), WEB)
    assert r["final"]["claim_matches"] is False
    r = ba.solve_item(fixed("not json", "{}"), WEB)
    assert [a["status"] for a in r["attempts"]] == ["unverifiable", "unverifiable"]
    assert not r["final"]["answer_correct"]


def test_option_task_normalises_letters():
    assert ba.normalise_answer("logical_deduction_three_objects", "(B) The quail") == "(B)"
    assert ba.normalise_answer("logical_deduction_three_objects", "C") == "(C)"
    assert ba.normalise_answer("logical_deduction_three_objects", "the second") is None
    assert ba.normalise_answer("formal_fallacies", "Invalid.") == "invalid"
    assert ba.claim_answer("logical_deduction_three_objects", {"mode": "entailment", "payload": {}}) is None


def test_boolean_expression_encoding_verifies():
    item = {"task": "boolean_expressions", "index": 1, "target": "False", "input": "not ( True ) and ( True ) is"}
    payload = {"premises": ["t", ["not", "f"]], "conclusion": ["and", ["not", "t"], "t"], "claim": "not_entails"}
    r = ba.solve_item(fixed(reply("False", "entailment", payload)), item)
    assert r["final"]["status"] == "verified" and r["final"]["answer_correct"]


def test_load_items_is_seeded_and_bounded(tmp_path):
    rows = [{"input": f"q{i}", "target": "Yes"} for i in range(30)]
    (tmp_path / "web_of_lies.json").write_text(json.dumps({"canary": "x", "examples": rows}))
    a = ba.load_items(tmp_path, "web_of_lies", 5, seed=1)
    assert a == ba.load_items(tmp_path, "web_of_lies", 5, seed=1)
    assert len(a) == 5 and a != ba.load_items(tmp_path, "web_of_lies", 5, seed=2)
    assert "q" in ba.build_prompt(a[0]) and "iff" in ba.build_prompt(a[0])

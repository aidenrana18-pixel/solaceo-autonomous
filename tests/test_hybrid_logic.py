import json

from solaceo_autonomous.claim_schema import SCHEMA_VERSION
from solaceo_autonomous.hybrid_logic import answer


def model_claim(claim):
    return json.dumps({"schema": SCHEMA_VERSION, "mode": "entailment",
                       "payload": {"premises": ["p"], "conclusion": "p", "claim": claim}})


def test_formal_input_and_malformed_formula_do_not_call_providers():
    def forbidden(_):
        raise AssertionError("deterministic routing used a model")

    result = answer({"premises": [["implies", "p", "q"], "p"], "conclusion": "q"}, local=forbidden)
    assert result["status"] == "verified"
    assert result["calls"] == []
    assert answer({"premises": "invalid", "conclusion": "q"}, fallback=forbidden)["status"] == "unverifiable"


def test_retry_uses_fallback_only_after_local_refutation():
    result = answer({"problem": "Given p, infer whether p follows."},
                    local=lambda _: model_claim("not_entails"),
                    fallback=lambda _: model_claim("entails"))
    assert result["route"] == "fallback"
    assert result["status"] == "formalization_verified"
    assert result["source_alignment"] == "unverified"
    assert result["calls"] == ["local", "fallback"]


def test_local_success_avoids_fallback_and_refusal_abstains():
    def forbidden(_):
        raise AssertionError("fallback invoked after success")

    result = answer({"problem": "p implies p."}, local=lambda _: model_claim("entails"), fallback=forbidden)
    assert result["calls"] == ["local"]
    assert answer({"problem": "p implies p."}, local=lambda _: "{}")["status"] == "abstained"


def test_theory_requests_use_the_horn_solver_with_one_repair():
    import json
    from solaceo_autonomous.hybrid_logic import answer as route

    good = {"facts": ["big(bob)"], "rules": [{"if": ["big(?)"], "then": "-small(?)"}], "query": "small(bob)"}
    replies = iter(["{\"facts\": [\"Big Bob\"], \"rules\": [], \"query\": \"small(bob)\"}", json.dumps(good)])
    prompts = []

    def formalize(prompt, schema):
        prompts.append(prompt)
        assert "facts" in schema["properties"]
        return next(replies)

    out = route({"theory": "Bob is big. Big things are not small.", "statement": "Bob is small."},
                formalize=formalize)
    assert out["route"] == "horn" and out["label"] == "false" and out["repaired"] is True
    assert out["calls"] == ["horn", "horn"] and "rejected by the solver" in prompts[1]
    assert route({"theory": "x", "statement": "y"})["status"] == "abstained"
    broken = route({"theory": "x", "statement": "y"}, formalize=lambda p, s: "not json")
    assert broken["status"] == "abstained" and broken["route"] == "horn"

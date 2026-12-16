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

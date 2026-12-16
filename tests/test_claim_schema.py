import pytest

from solaceo_autonomous import agent_brain, claim_schema
from solaceo_autonomous import reasoning_verifiers as rv

V = claim_schema.SCHEMA_VERSION


def claim(mode, payload):
    return {"schema": V, "mode": mode, "payload": payload}


def test_each_mode_verifies_and_refutes():
    imp = ["implies", "p", "q"]
    assert claim_schema.verify_claim(claim("entailment", {"premises": [imp, "p"], "conclusion": "q"})).ok
    bad = claim_schema.verify_claim(claim("entailment", {"premises": [imp, "q"], "conclusion": "p"}))
    assert bad.status == rv.REFUTED
    assert claim_schema.verify_claim(claim("contradiction", {"premises": ["p", ["not", "p"]], "claim": "contradictory"})).ok
    wrong = claim_schema.verify_claim(claim("contradiction", {"premises": [imp, "p"], "claim": "contradictory"}))
    assert wrong.status == rv.REFUTED
    hyps = {"a": {"x": 1}, "b": {"x": 2}}
    assert claim_schema.verify_claim(claim("elimination", {"hypotheses": hyps, "observations": {"x": 1}, "survivors": ["a"]})).ok
    post = {"prior": {"d": "1/100", "h": "99/100"}, "likelihood": {"d": "9/10", "h": "1/20"},
            "posterior": {"d": "2/13", "h": "11/13"}}
    assert claim_schema.verify_claim(claim("posterior", post)).ok


@pytest.mark.parametrize("bad", [
    None, [], {}, {"schema": V, "mode": "entailment"},
    {"schema": "v0", "mode": "entailment", "payload": {}},
    claim("telepathy", {}), claim(["entailment"], {}), claim("entailment", "text"),
    claim("entailment", {"premises": ["p"]}),
    claim("entailment", {"premises": ["p"], "conclusion": "p", "extra": 1}),
    claim("entailment", {"premises": 5, "conclusion": "p"}),
    claim("contradiction", {"premises": ["p"], "claim": "maybe"}),
    claim("contradiction", {"premises": [("nand", "p")], "claim": "consistent"}),
    claim("elimination", {"hypotheses": {"a": 3}, "observations": {}, "survivors": []}),
    claim("posterior", {"prior": {"a": 1}, "likelihood": {"a": 1}, "posterior": {"a": 1}, "tolerance": "x"}),
])
def test_malformed_claims_are_unverifiable_and_never_raise(bad):
    assert claim_schema.verify_claim(bad).status == rv.UNVERIFIABLE


def test_hook_is_off_by_default_and_returns_none(monkeypatch):
    monkeypatch.delenv("SOLACEO_VERIFY_CLAIMS", raising=False)
    monkeypatch.setattr(agent_brain, "_setting", lambda name, default="": default)
    assert agent_brain.claim_verification_enabled() is False
    assert agent_brain.verify_claim(claim("entailment", {"premises": ["p"], "conclusion": "p"})) is None


def test_hook_reports_when_enabled(monkeypatch):
    monkeypatch.setattr(agent_brain, "_setting", lambda name, default="": "on")
    assert agent_brain.claim_verification_enabled() is True
    out = agent_brain.verify_claim(claim("entailment", {"premises": ["p"], "conclusion": "p"}))
    assert out["status"] == rv.VERIFIED and out["schema"] == V
    assert agent_brain.verify_claim({"mode": "entailment"}, enabled=True)["status"] == rv.UNVERIFIABLE
    assert agent_brain.verify_claim({}, enabled=False) is None


def test_hook_only_passes_measured_logic_modes(monkeypatch):
    monkeypatch.setattr(agent_brain, "_setting", lambda name, default="": "on")
    post = {"prior": {"a": "1/2", "b": "1/2"}, "likelihood": {"a": 1, "b": 1}, "posterior": {"a": "1/2", "b": "1/2"}}
    out = agent_brain.verify_claim(claim("posterior", post))
    assert out["status"] == "not_checked" and "outside" in out["reason"]
    assert agent_brain.verify_claim({"mode": "network"})["status"] == "not_checked"
    elim = claim("elimination", {"hypotheses": {"a": {"x": 1}}, "observations": {"x": 1}, "survivors": ["a"]})
    assert agent_brain.verify_claim(elim)["status"] == "not_checked"       # not externally measured
    assert agent_brain.verify_claim(None)["status"] == "not_checked"
    assert agent_brain.verify_claim(claim("entailment", {"premises": ["p"], "conclusion": "p"}))["status"] == "verified"


def test_checked_logic_answer_accepts_retries_and_refuses(monkeypatch):
    import json
    good = claim("entailment", {"premises": [["implies", "p", "q"], "p"], "conclusion": "q"})
    bad = claim("entailment", {"premises": [["implies", "p", "q"], "q"], "conclusion": "p"})
    wrap = lambda c: json.dumps({"claim_json": json.dumps(c)})
    monkeypatch.setattr(agent_brain, "_setting", lambda name, default="": default)
    assert agent_brain.checked_logic_answer(lambda p: wrap(good), "x") is None          # off by default
    replies = iter([wrap(bad), wrap(good)])
    out = agent_brain.checked_logic_answer(lambda p: next(replies), "x", enabled=True)
    assert out["accepted"] and out["attempts"] == 2 and out["status"] == "verified"
    out = agent_brain.checked_logic_answer(lambda p: wrap(bad), "x", enabled=True)
    assert not out["accepted"] and out["status"] == "refuted" and out["attempts"] == 2
    post = claim("posterior", {"prior": {"a": 1}, "likelihood": {"a": 1}, "posterior": {"a": 1}})
    out = agent_brain.checked_logic_answer(lambda p: wrap(post), "x", enabled=True)
    assert not out["accepted"] and out["status"] == "not_checked"
    assert not agent_brain.checked_logic_answer(lambda p: "garbage", "x", enabled=True)["accepted"]

from fractions import Fraction

import pytest

from solaceo_autonomous import reasoning_verifiers as rv

P_IMP_Q = ("implies", "p", "q")


def test_modus_ponens_is_verified_and_affirming_the_consequent_is_refuted():
    assert rv.verify_entailment([P_IMP_Q, "p"], "q").ok
    bad = rv.verify_entailment([P_IMP_Q, "q"], "p")
    assert bad.status == rv.REFUTED and bad.witness == {"p": False, "q": True}


def test_not_entails_needs_a_real_countermodel():
    assert rv.verify_entailment([P_IMP_Q, "q"], "p", "not_entails").ok
    assert rv.verify_entailment([P_IMP_Q, "p"], "q", "not_entails").status == rv.REFUTED


def test_contradictory_premises_are_flagged_as_vacuous():
    verdict = rv.verify_entailment(["p", ("not", "p")], "anything")
    assert verdict.ok and "vacuous" in verdict.reason


@pytest.mark.parametrize("bad", [(), ("nand", "p", "q"), ("not", "p", "q"), "", 3])
def test_malformed_formulas_are_unverifiable_not_passed(bad):
    assert rv.verify_entailment([bad], "p").status == rv.UNVERIFIABLE


def test_bounds_make_large_problems_unverifiable():
    atoms = [f"a{i}" for i in range(rv.MAX_ATOMS + 1)]
    assert rv.verify_entailment([("and", *atoms)], "a0").status == rv.UNVERIFIABLE
    assert rv.verify_entailment(["p"] * (rv.MAX_PREMISES + 1), "p").status == rv.UNVERIFIABLE
    assert rv.verify_entailment(["p"], "p", "maybe").status == rv.UNVERIFIABLE


def test_minimal_contradiction_returns_smallest_subset():
    premises = ["r", P_IMP_Q, "p", ("not", "q")]
    verdict = rv.minimal_contradiction(premises)
    assert verdict.status == rv.REFUTED and verdict.witness == [1, 2, 3]
    assert rv.minimal_contradiction([P_IMP_Q, "p"]).ok
    assert rv.minimal_contradiction(["p", ("not", "p")]).witness == [0, 1]


HYPS = {
    "flu": {"fever": True, "rash": False},
    "measles": {"fever": True, "rash": True},
    "allergy": {"fever": False},
}


def test_elimination_exact_set_verified():
    assert rv.verify_elimination(HYPS, {"fever": True, "rash": False}, ["flu"]).ok


def test_silent_hypothesis_is_not_eliminated():
    verdict = rv.verify_elimination(HYPS, {"rash": True}, ["measles", "allergy"])
    assert verdict.ok


def test_elimination_reports_wrongly_kept_and_eliminated():
    verdict = rv.verify_elimination(HYPS, {"fever": True}, ["flu", "allergy"])
    assert verdict.status == rv.REFUTED
    assert verdict.witness["wrongly_kept"] == ["allergy"]
    assert verdict.witness["wrongly_eliminated"] == ["measles"]
    assert verdict.witness["eliminated_by"] == {"allergy": ["fever"]}


def test_elimination_bad_inputs_are_unverifiable():
    assert rv.verify_elimination({}, {}, []).status == rv.UNVERIFIABLE
    assert rv.verify_elimination(HYPS, {}, ["ghost"]).status == rv.UNVERIFIABLE


PRIOR = {"disease": "1/100", "healthy": "99/100"}
LIKE = {"disease": "9/10", "healthy": "1/20"}  # test: 90% sensitivity, 5% false positive


def test_posterior_is_exact_and_base_rate_error_is_refuted():
    exact = rv.posterior(PRIOR, LIKE)
    assert str(exact["disease"]) == "2/13"
    assert rv.verify_posterior(PRIOR, LIKE, {"disease": "2/13", "healthy": "11/13"}).ok
    naive = rv.verify_posterior(PRIOR, LIKE, {"disease": "0.9", "healthy": "0.1"})
    assert naive.status == rv.REFUTED and naive.witness["exact"]["disease"] == "2/13"


def test_posterior_partial_claim_and_tolerance():
    assert rv.verify_posterior(PRIOR, LIKE, {"disease": "2/13"}).status == rv.REFUTED
    near = {"disease": "0.154", "healthy": "0.846"}
    assert rv.verify_posterior(PRIOR, LIKE, near).ok
    assert rv.verify_posterior(PRIOR, LIKE, near, tolerance="1/100000").status == rv.REFUTED


@pytest.mark.parametrize("prior,like", [
    ({"a": "1/2", "b": "1/3"}, {"a": 1, "b": 1}),   # prior does not sum to 1
    ({"a": 1, "b": 0}, {"a": 0, "b": 1}),           # evidence impossible
    ({"a": "1/2", "b": "1/2"}, {"a": 2, "b": 1}),   # probability above 1
    ({"a": "1/2", "b": "1/2"}, {"a": True, "b": 1}),  # bool is not a probability
    ({"a": "1/2", "b": "1/2"}, {"a": 1}),           # mismatched hypotheses
])
def test_ill_posed_models_are_unverifiable(prior, like):
    claim = {h: "1/2" for h in prior}
    assert rv.verify_posterior(prior, like, claim).status == rv.UNVERIFIABLE


def _asia_like():
    row = lambda given, **dist: {"given": given, "dist": dist}
    return {
        "rain": {"states": ["yes", "no"], "parents": [], "cpt": [row({}, yes="1/5", no="4/5")]},
        "sprinkler": {"states": ["on", "off"], "parents": ["rain"], "cpt": [
            row({"rain": "yes"}, on="1/100", off="99/100"), row({"rain": "no"}, on="2/5", off="3/5")]},
        "wet": {"states": ["yes", "no"], "parents": ["rain", "sprinkler"], "cpt": [
            row({"rain": "yes", "sprinkler": "on"}, yes="99/100", no="1/100"),
            row({"rain": "yes", "sprinkler": "off"}, yes="4/5", no="1/5"),
            row({"rain": "no", "sprinkler": "on"}, yes="9/10", no="1/10"),
            row({"rain": "no", "sprinkler": "off"}, yes="0", no="1")]},
        "unrelated": {"states": ["a", "b"], "parents": [], "cpt": [row({}, a="1/2", b="1/2")]},
    }


def test_bayesnet_exact_inference_matches_a_hand_calculation():
    nodes = _asia_like()
    # Classic: P(rain | wet). Hand-computed with the tables above.
    p_wet_rain = Fraction(1, 100) * Fraction(99, 100) + Fraction(99, 100) * Fraction(4, 5)
    p_wet_dry = Fraction(2, 5) * Fraction(9, 10)
    p_wet = Fraction(1, 5) * p_wet_rain + Fraction(4, 5) * p_wet_dry
    expected = Fraction(1, 5) * p_wet_rain / p_wet
    assert rv.bayesnet_probability(nodes, {"wet": "yes"}, "rain", "yes") == expected
    # Explaining away: seeing the sprinkler on lowers the probability of rain.
    assert rv.bayesnet_probability(nodes, {"wet": "yes", "sprinkler": "on"}, "rain", "yes") < expected
    # Nodes outside the query's ancestry change nothing.
    assert rv.bayesnet_probability(nodes, {"unrelated": "a"}, "rain", "yes") == Fraction(1, 5)


def test_bayesnet_verify_accepts_refutes_and_reports_exact_value():
    nodes = _asia_like()
    exact = rv.bayesnet_probability(nodes, {"wet": "yes"}, "rain", "yes")
    ok = rv.verify_bayesnet(nodes, {"wet": "yes"}, {"node": "rain", "state": "yes"}, str(float(exact)))
    assert ok.ok
    bad = rv.verify_bayesnet(nodes, {"wet": "yes"}, {"node": "rain", "state": "yes"}, "1/5")
    assert bad.status == rv.REFUTED and bad.witness["exact"] == str(exact)


@pytest.mark.parametrize("mutate", [
    lambda n: n["rain"]["cpt"][0]["dist"].update(yes="1/2"),             # row does not sum to 1
    lambda n: n["wet"]["cpt"].pop(),                                      # missing parent combination
    lambda n: n["rain"].update(parents=["wet"]),                          # cycle
    lambda n: n["sprinkler"]["cpt"][0]["dist"].pop("on"),                 # wrong states in dist
    lambda n: n["sprinkler"]["cpt"][0]["given"].update(rain="maybe"),     # unknown parent state
    lambda n: n["rain"].update(states=["yes"]),                           # one state
    lambda n: n["rain"]["cpt"][0]["dist"].update(yes="2", no="-1"),       # probability outside [0, 1]
])
def test_bayesnet_malformed_networks_are_unverifiable(mutate):
    nodes = _asia_like()
    mutate(nodes)
    out = rv.verify_bayesnet(nodes, {}, {"node": "rain", "state": "yes"}, "1/5")
    assert out.status == rv.UNVERIFIABLE


def test_bayesnet_bad_queries_evidence_and_bounds():
    nodes = _asia_like()
    q = {"node": "rain", "state": "yes"}
    assert rv.verify_bayesnet(nodes, {"ghost": "x"}, q, "1/5").status == rv.UNVERIFIABLE
    assert rv.verify_bayesnet(nodes, {}, {"node": "rain"}, "1/5").status == rv.UNVERIFIABLE
    assert rv.verify_bayesnet(nodes, {"wet": "yes", "rain": "no", "sprinkler": "off"}, q, "0").status == rv.UNVERIFIABLE
    assert rv.verify_bayesnet(nodes, {}, q, "7/5").status == rv.UNVERIFIABLE
    assert rv.verify_bayesnet({}, {}, q, "1/5").status == rv.UNVERIFIABLE

from fractions import Fraction

from solaceo_autonomous import reasoning_verifiers as rv
from solaceo_autonomous.claim_schema import SCHEMA_VERSION, verify_claim

YN = ["yes", "no"]


def d(p_yes):
    return {"yes": p_yes, "no": str(1 - Fraction(p_yes))}


# The ASIA network (QUITE asia0 premises), written by hand.
NODES = {n: YN for n in ("asia", "smoke", "tub", "lung", "either", "bronc", "xray", "dysp")}
PARENTS = {"asia": [], "smoke": [], "tub": ["asia"], "lung": ["smoke"], "either": ["tub", "lung"],
           "bronc": ["smoke"], "xray": ["either"], "dysp": ["either", "bronc"]}
CPT = {
    "asia": [{"dist": d("1/100")}],
    "smoke": [{"dist": d("1/2")}],
    "tub": [{"given": {"asia": "yes"}, "dist": d("5/100")}, {"given": {"asia": "no"}, "dist": d("1/100")}],
    "lung": [{"given": {"smoke": "yes"}, "dist": d("1/10")}, {"given": {"smoke": "no"}, "dist": d("1/100")}],
    "either": [{"given": {"tub": t, "lung": l}, "dist": d("0" if t == l == "no" else "1")} for t in YN for l in YN],
    "bronc": [{"given": {"smoke": "yes"}, "dist": d("6/10")}, {"given": {"smoke": "no"}, "dist": d("3/10")}],
    "xray": [{"given": {"either": "yes"}, "dist": d("98/100")}, {"given": {"either": "no"}, "dist": d("5/100")}],
    "dysp": [{"given": {"either": e, "bronc": b}, "dist": d({("yes", "yes"): "9/10", ("no", "yes"): "8/10",
                                                             ("yes", "no"): "7/10", ("no", "no"): "1/10"}[(e, b)])}
             for e in YN for b in YN],
}


def test_asia_matches_quite_answers():
    # QUITE asia0 pairs 0-2: 0.9, 0.95238095, 0.05
    ev = {"lung": "yes", "bronc": "yes"}
    assert rv.network_probability(NODES, PARENTS, CPT, ev, {"dysp": "yes"}) == Fraction(9, 10)
    assert abs(rv.network_probability(NODES, PARENTS, CPT, ev, {"smoke": "yes"}) - Fraction("0.95238095")) < 1e-7
    assert rv.network_probability(NODES, PARENTS, CPT, {"asia": "yes"}, {"tub": "yes"}) == Fraction(1, 20)


def test_verify_network_verdicts_and_floats():
    ok = rv.verify_network(NODES, PARENTS, CPT, {"asia": "yes"}, {"tub": "yes"}, 0.05)
    assert ok.status == rv.VERIFIED
    bad = rv.verify_network(NODES, PARENTS, CPT, {"asia": "yes"}, {"tub": "yes"}, "0.5")
    assert bad.status == rv.REFUTED and bad.witness["exact"] == "1/20"


def test_malformed_networks_are_unverifiable():
    gap = {**CPT, "tub": CPT["tub"][:1]}
    assert rv.verify_network(NODES, PARENTS, gap, {}, {"tub": "yes"}, "0.1").status == rv.UNVERIFIABLE
    cycle = {**PARENTS, "asia": ["tub"]}
    cyc_cpt = {**CPT, "asia": [{"given": {"tub": t}, "dist": d("1/100")} for t in YN]}
    assert rv.verify_network(NODES, cycle, cyc_cpt, {}, {"tub": "yes"}, "0.1").status == rv.UNVERIFIABLE
    off = {**CPT, "smoke": [{"dist": {"yes": "1/2", "no": "1/3"}}]}
    assert rv.verify_network(NODES, PARENTS, off, {}, {"smoke": "yes"}, "0.5").status == rv.UNVERIFIABLE
    assert rv.verify_network(NODES, PARENTS, CPT, {"asia": "maybe"}, {"tub": "yes"}, "0.1").status == rv.UNVERIFIABLE
    zero = {**CPT, "asia": [{"dist": d("0")}]}
    assert rv.verify_network(NODES, PARENTS, zero, {"asia": "yes"}, {"tub": "yes"}, "0.1").status == rv.UNVERIFIABLE


def test_multistate_and_claim_schema_dispatch():
    nodes = {"disease": ["a", "b", "c"], "report": YN}
    parents = {"disease": [], "report": ["disease"]}
    cpt = {"disease": [{"dist": {"a": "0.5", "b": "0.3", "c": "0.2"}}],
           "report": [{"given": {"disease": x}, "dist": d(p)} for x, p in (("a", "0.9"), ("b", "0.1"), ("c", "0.5"))]}
    truth = rv.network_probability(nodes, parents, cpt, {"report": "yes"}, {"disease": "a"})
    assert truth == Fraction(45, 58)
    claim = {"schema": SCHEMA_VERSION, "mode": "network",
             "payload": {"nodes": nodes, "parents": parents, "cpt": cpt, "evidence": {"report": "yes"},
                         "query": {"disease": "a"}, "answer": "45/58"}}
    assert verify_claim(claim).ok
    claim["payload"]["answer"] = "0.5"
    assert verify_claim(claim).status == rv.REFUTED
    del claim["payload"]["cpt"]
    assert verify_claim(claim).status == rv.UNVERIFIABLE

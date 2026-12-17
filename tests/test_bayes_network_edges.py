"""Every malformed-network rule of reasoning_verifiers._network, and query edge cases."""
from __future__ import annotations

import copy
from fractions import Fraction

import pytest

from solaceo_autonomous import reasoning_verifiers as rv

NODES = {"rain": ["yes", "no"], "wet": ["yes", "no"]}
PARENTS = {"rain": [], "wet": ["rain"]}
CPT = {"rain": [{"dist": {"yes": "1/4", "no": "3/4"}}],
       "wet": [{"given": {"rain": "yes"}, "dist": {"yes": "9/10", "no": "1/10"}},
               {"given": {"rain": "no"}, "dist": {"yes": "1/5", "no": "4/5"}}]}


def test_valid_network_query() -> None:
    assert rv.network_probability(NODES, PARENTS, CPT, {"wet": "yes"}, {"rain": "yes"}) == Fraction(3, 5)  # 0.25*0.9 / (0.225 + 0.75*0.2)
    assert rv.network_probability(NODES, PARENTS, CPT, {"rain": "yes"}, {"rain": "no"}) == 0


def _mutated(fn):
    nodes, parents, cpt = copy.deepcopy(NODES), copy.deepcopy(PARENTS), copy.deepcopy(CPT)
    fn(nodes, parents, cpt)
    return nodes, parents, cpt


MUTATIONS = {
    "no_nodes": lambda n, p, c: n.clear(),
    "states_text": lambda n, p, c: n.__setitem__("rain", "yes"),
    "one_state": lambda n, p, c: n.__setitem__("rain", ["yes"]),
    "names": lambda n, p, c: p.pop("wet"),
    "self_parent": lambda n, p, c: p.__setitem__("wet", ["wet"]),
    "cycle": lambda n, p, c: p.__setitem__("rain", ["wet"]),
    "rows_text": lambda n, p, c: c.__setitem__("rain", "rows"),
    "row_keys": lambda n, p, c: c["rain"][0].__setitem__("extra", 1),
    "given": lambda n, p, c: c["wet"][0].__setitem__("given", {}),
    "parent_state": lambda n, p, c: c["wet"][0].__setitem__("given", {"rain": "maybe"}),
    "dist_cover": lambda n, p, c: c["rain"][0].__setitem__("dist", {"yes": 1}),
    "dist_sum": lambda n, p, c: c["rain"][0].__setitem__("dist", {"yes": "1/2", "no": "1/4"}),
    "duplicate": lambda n, p, c: c["wet"].__setitem__(1, copy.deepcopy(c["wet"][0])),
    "gap": lambda n, p, c: c["wet"].pop(),
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_malformed_networks(name: str) -> None:
    with pytest.raises(rv._Malformed):
        rv.network_probability(*_mutated(MUTATIONS[name]), {}, {"rain": "yes"})


@pytest.mark.parametrize("evidence, query", [({"snow": "yes"}, {"rain": "yes"}), ({}, {"rain": "maybe"}), ({}, {})])
def test_bad_queries(evidence, query) -> None:
    with pytest.raises(rv._Malformed):
        rv.network_probability(NODES, PARENTS, CPT, evidence, query)


def test_too_many_premises_is_unverifiable() -> None:
    verdict = rv.minimal_contradiction(["p"] * (rv.MAX_PREMISES + 1))
    assert verdict.status == rv.UNVERIFIABLE

"""Versioned claim schema for the reasoning verifiers, and one dispatch entry point.

A claim is plain JSON a model can emit:

    {"schema": "solaceo-reasoning-claim-v1", "mode": "<mode>", "payload": {...}}

Modes and payloads (formulas are a string atom or ["not"|"and"|"or"|"implies"|"iff", ...]):

    entailment    {"premises": [formula...], "conclusion": formula, "claim": "entails"|"not_entails"}
    contradiction {"premises": [formula...], "claim": "consistent"|"contradictory"}
    elimination   {"hypotheses": {name: {observable: value}}, "observations": {observable: value},
                   "survivors": [name...]}
    posterior     {"prior": {h: p}, "likelihood": {h: p}, "posterior": {h: p}, "tolerance": "1/1000"}
    network       {"nodes": {n: [state...]}, "parents": {n: [n...]},
                   "cpt": {n: [{"given": {parent: state}, "dist": {state: p}}...]},
                   "evidence": {n: state}, "query": {n: state}, "answer": p, "tolerance": "1/1000"}

`verify_claim` never raises on bad input: an unknown schema, mode, extra key or wrong
type gives an `unverifiable` verdict. It runs no model and no network call.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from . import reasoning_verifiers as rv

SCHEMA_VERSION = "solaceo-reasoning-claim-v1"


def _entailment(p: Mapping[str, Any]) -> rv.Verdict:
    return rv.verify_entailment(p["premises"], p["conclusion"], p.get("claim", "entails"))


def _contradiction(p: Mapping[str, Any]) -> rv.Verdict:
    claim = p.get("claim")
    if claim not in ("consistent", "contradictory"):
        return rv.Verdict(rv.UNVERIFIABLE, "claim must be 'consistent' or 'contradictory'")
    found = rv.minimal_contradiction(p["premises"])
    if found.status == rv.UNVERIFIABLE:
        return found
    consistent = found.status == rv.VERIFIED
    if consistent == (claim == "consistent"):
        return rv.Verdict(rv.VERIFIED, f"premises are {claim}", found.witness)
    return rv.Verdict(rv.REFUTED, f"premises are not {claim}", found.witness)


def _elimination(p: Mapping[str, Any]) -> rv.Verdict:
    return rv.verify_elimination(p["hypotheses"], p["observations"], p["survivors"])


def _network(p: Mapping[str, Any]) -> rv.Verdict:
    return rv.verify_network(p["nodes"], p["parents"], p["cpt"], p["evidence"], p["query"], p["answer"],
                             p.get("tolerance", "1/1000"))


def _posterior(p: Mapping[str, Any]) -> rv.Verdict:
    return rv.verify_posterior(p["prior"], p["likelihood"], p["posterior"], p.get("tolerance", "1/1000"))


# mode -> (required payload keys, optional keys, checker)
_MODES: dict[str, tuple[frozenset[str], frozenset[str], Callable[[Mapping[str, Any]], rv.Verdict]]] = {
    "entailment": (frozenset({"premises", "conclusion"}), frozenset({"claim"}), _entailment),
    "contradiction": (frozenset({"premises", "claim"}), frozenset(), _contradiction),
    "elimination": (frozenset({"hypotheses", "observations", "survivors"}), frozenset(), _elimination),
    "posterior": (frozenset({"prior", "likelihood", "posterior"}), frozenset({"tolerance"}), _posterior),
    "network": (frozenset({"nodes", "parents", "cpt", "evidence", "query", "answer"}), frozenset({"tolerance"}),
                _network),
}


def verify_claim(claim: Any) -> rv.Verdict:
    """Check one claim object. Anything malformed is `unverifiable`, never a pass."""
    if not isinstance(claim, Mapping) or set(claim) != {"schema", "mode", "payload"}:
        return rv.Verdict(rv.UNVERIFIABLE, "claim must have exactly: schema, mode, payload")
    if claim["schema"] != SCHEMA_VERSION:
        return rv.Verdict(rv.UNVERIFIABLE, f"unsupported schema {claim['schema']!r}")
    spec = _MODES.get(claim["mode"]) if isinstance(claim["mode"], str) else None
    if spec is None:
        return rv.Verdict(rv.UNVERIFIABLE, f"unknown mode {claim['mode']!r}")
    required, optional, check = spec
    payload = claim["payload"]
    if not isinstance(payload, Mapping):
        return rv.Verdict(rv.UNVERIFIABLE, "payload must be an object")
    keys = set(payload)
    if keys - required - optional or required - keys:
        return rv.Verdict(rv.UNVERIFIABLE, f"payload keys must be {sorted(required)} (+ optional {sorted(optional)})")
    try:
        return check(payload)
    except (TypeError, ValueError, KeyError, AttributeError) as error:
        return rv.Verdict(rv.UNVERIFIABLE, f"malformed payload: {type(error).__name__}")

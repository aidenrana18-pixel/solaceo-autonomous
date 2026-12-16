"""Deterministic verifiers for three reasoning modes (Phase 2, draft).

A verifier never solves a problem for the model. It takes a structured claim the model
made and checks it with exact arithmetic or exhaustive search, so a wrong claim is
refuted with a witness and an unverifiable one is reported as such instead of being
accepted. No model calls, no network, standard library only.

Modes:
  deductive      - does a conclusion follow from premises; are premises contradictory
  elimination    - which hypotheses survive a set of observations (abductive)
  probabilistic  - is a stated posterior correct, in exact rational arithmetic

Every verifier returns a `Verdict`. Status is one of:
  verified     the claim is correct
  refuted      the claim is wrong; `witness` shows why
  unverifiable the claim is malformed or beyond the checker's bounds (never a pass)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from itertools import combinations, product
from typing import Any, Mapping, Sequence

MAX_ATOMS = 16
MAX_PREMISES = 24
VERIFIED, REFUTED, UNVERIFIABLE = "verified", "refuted", "unverifiable"


@dataclass(frozen=True)
class Verdict:
    status: str
    reason: str
    witness: Any = field(default=None)

    @property
    def ok(self) -> bool:
        return self.status == VERIFIED


def _unverifiable(reason: str) -> Verdict:
    return Verdict(UNVERIFIABLE, reason)


# ---------------------------------------------------------------- deductive

_OPS = {"not": 1, "and": None, "or": None, "implies": 2, "iff": 2}


class _Malformed(ValueError):
    pass


def _atoms(formula: Any, found: set[str]) -> None:
    """Collect atoms. A formula is a string atom or a tuple/list (op, *args)."""
    if isinstance(formula, str):
        if not formula or formula in _OPS:
            raise _Malformed(f"bad atom {formula!r}")
        found.add(formula)
        return
    if not isinstance(formula, (tuple, list)) or not formula or formula[0] not in _OPS:
        raise _Malformed(f"bad formula {formula!r}")
    arity = _OPS[formula[0]]
    args = formula[1:]
    if (arity is None and not args) or (arity is not None and len(args) != arity):
        raise _Malformed(f"wrong arity for {formula[0]}")
    for arg in args:
        _atoms(arg, found)


def _eval(formula: Any, world: Mapping[str, bool]) -> bool:
    if isinstance(formula, str):
        return world[formula]
    op, *args = formula
    if op == "not":
        return not _eval(args[0], world)
    if op == "and":
        return all(_eval(a, world) for a in args)
    if op == "or":
        return any(_eval(a, world) for a in args)
    if op == "implies":
        return (not _eval(args[0], world)) or _eval(args[1], world)
    return _eval(args[0], world) == _eval(args[1], world)  # iff


def _worlds(formulas: Sequence[Any]) -> tuple[list[str], Any]:
    atoms: set[str] = set()
    for formula in formulas:
        _atoms(formula, atoms)
    if len(atoms) > MAX_ATOMS:
        raise _Malformed(f"{len(atoms)} atoms exceeds the bound of {MAX_ATOMS}")
    names = sorted(atoms)
    return names, (dict(zip(names, bits)) for bits in product((False, True), repeat=len(names)))


def verify_entailment(premises: Sequence[Any], conclusion: Any, claim: str = "entails") -> Verdict:
    """Check `claim` about premises and conclusion by exhaustive truth table.

    claim "entails":     every world satisfying all premises satisfies the conclusion.
    claim "not_entails": some world satisfies the premises and falsifies the conclusion.
    Premises that are contradictory entail everything; the verdict says so in its reason
    so a caller can treat that as a warning rather than a success.
    """
    if claim not in ("entails", "not_entails"):
        return _unverifiable(f"unknown claim {claim!r}")
    if len(premises) > MAX_PREMISES:
        return _unverifiable("too many premises")
    try:
        _, worlds = _worlds([*premises, conclusion])
        counter = None
        satisfiable = False
        for world in worlds:
            if all(_eval(p, world) for p in premises):
                satisfiable = True
                if not _eval(conclusion, world):
                    counter = world
                    break
    except _Malformed as error:
        return _unverifiable(str(error))
    if claim == "entails":
        if counter is None:
            reason = "holds in every model of the premises"
            if not satisfiable:
                reason = "vacuous: the premises are contradictory"
            return Verdict(VERIFIED, reason)
        return Verdict(REFUTED, "a model of the premises falsifies the conclusion", counter)
    if counter is not None:
        return Verdict(VERIFIED, "countermodel found", counter)
    return Verdict(REFUTED, "the conclusion follows, so it is not independent", None)


def minimal_contradiction(premises: Sequence[Any]) -> Verdict:
    """Return a minimal contradictory subset of premises (as indices) if one exists.

    verified   = the premises are consistent (nothing to report)
    refuted    = contradictory; witness is a minimal set of premise indices
    Minimal means removing any one member makes the rest satisfiable. Search is by
    increasing subset size, so the first hit is also a smallest one.
    """
    if len(premises) > MAX_PREMISES:
        return _unverifiable("too many premises")

    def satisfiable(subset: Sequence[Any]) -> bool:
        _, worlds = _worlds(subset) if subset else ([], iter([{}]))
        return any(all(_eval(p, w) for p in subset) for w in worlds)

    try:
        if satisfiable(list(premises)):
            return Verdict(VERIFIED, "premises are consistent")
        for size in range(1, len(premises) + 1):
            for idx in combinations(range(len(premises)), size):
                if not satisfiable([premises[i] for i in idx]):
                    return Verdict(REFUTED, "contradictory subset", list(idx))
    except _Malformed as error:
        return _unverifiable(str(error))
    return _unverifiable("unreachable")  # pragma: no cover


# --------------------------------------------------------------- elimination


def verify_elimination(
    hypotheses: Mapping[str, Mapping[str, Any]],
    observations: Mapping[str, Any],
    claimed_survivors: Sequence[str],
) -> Verdict:
    """Check which hypotheses survive observations.

    Each hypothesis maps observable -> predicted value. An observation eliminates a
    hypothesis only if the hypothesis makes a prediction for it and the prediction
    differs. A hypothesis silent on an observable is not eliminated by it. The claim is
    the exact set of survivors; extra and missing names are both errors.
    """
    if not hypotheses or not all(isinstance(v, Mapping) for v in hypotheses.values()):
        return _unverifiable("hypotheses must be a non-empty mapping of mappings")
    unknown = set(claimed_survivors) - set(hypotheses)
    if unknown:
        return _unverifiable(f"claimed survivors not in hypotheses: {sorted(unknown)}")
    killed: dict[str, list[str]] = {}
    for name, predictions in hypotheses.items():
        misses = [o for o, value in observations.items() if o in predictions and predictions[o] != value]
        if misses:
            killed[name] = sorted(misses)
    survivors = sorted(set(hypotheses) - set(killed))
    claimed = sorted(set(claimed_survivors))
    if survivors == claimed:
        return Verdict(VERIFIED, "survivor set is exact", survivors)
    witness = {
        "true_survivors": survivors,
        "wrongly_kept": sorted(set(claimed) - set(survivors)),
        "wrongly_eliminated": sorted(set(survivors) - set(claimed)),
        "eliminated_by": killed,
    }
    return Verdict(REFUTED, "survivor set is wrong", witness)


# ------------------------------------------------------------- probabilistic


def _fraction(value: Any) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, str, Fraction)):
        raise _Malformed(f"use int, Fraction or a string like '1/3', not {value!r}")
    result = Fraction(value)
    if not 0 <= result <= 1:
        raise _Malformed(f"probability {value!r} outside [0, 1]")
    return result


def posterior(
    prior: Mapping[str, Any], likelihood: Mapping[str, Any]
) -> dict[str, Fraction]:
    """Exact Bayes: posterior(h) is proportional to prior(h) * likelihood(h)."""
    if set(prior) != set(likelihood):
        raise _Malformed("prior and likelihood must name the same hypotheses")
    priors = {h: _fraction(p) for h, p in prior.items()}
    if sum(priors.values()) != 1:
        raise _Malformed("prior must sum to 1")
    weights = {h: priors[h] * _fraction(likelihood[h]) for h in priors}
    total = sum(weights.values())
    if total == 0:
        raise _Malformed("evidence has probability 0 under the model")
    return {h: w / total for h, w in weights.items()}


def verify_posterior(
    prior: Mapping[str, Any],
    likelihood: Mapping[str, Any],
    claimed: Mapping[str, Any],
    tolerance: Any = "1/1000",
) -> Verdict:
    """Check a claimed posterior for every hypothesis against exact Bayes.

    `tolerance` is an absolute bound; a claim must also name every hypothesis, so a
    partial answer is refuted rather than passed.
    """
    try:
        truth = posterior(prior, likelihood)
        tol = Fraction(tolerance)
        if set(claimed) != set(truth):
            return Verdict(REFUTED, "claim must name every hypothesis", sorted(truth))
        errors = {h: abs(_fraction(claimed[h]) - truth[h]) for h in truth}
    except (_Malformed, ValueError, ZeroDivisionError) as error:
        return _unverifiable(str(error))
    bad = {h: str(e) for h, e in errors.items() if e > tol}
    if bad:
        return Verdict(REFUTED, "posterior outside tolerance", {
            "exact": {h: str(v) for h, v in truth.items()}, "off_by": bad})
    return Verdict(VERIFIED, "posterior within tolerance", {h: str(v) for h, v in truth.items()})


# ------------------------------------------------------------- Bayesian network

MAX_NETWORK_NODES = 16
MAX_JOINT_STATES = 200_000


def _prob(value: Any) -> Fraction:
    """Like `_fraction`, but a JSON float such as 0.295 is read as its decimal text (exactly 59/200)."""
    if isinstance(value, float):
        value = repr(value)
    return _fraction(value)


def _network(nodes: Mapping[str, Any], parents: Mapping[str, Any], cpt: Mapping[str, Any]):
    """Validate a discrete Bayesian network; return (states, parents, tables, topo order).

    Every node lists its states; every row of a node's table gives one assignment of all its
    parents and a full distribution over its states that sums to exactly 1. Every parent
    assignment must appear exactly once. Cycles, unknown names and gaps are malformed.
    """
    if not isinstance(nodes, Mapping) or not 1 <= len(nodes) <= MAX_NETWORK_NODES:
        raise _Malformed(f"need 1 to {MAX_NETWORK_NODES} nodes")
    states: dict[str, tuple[str, ...]] = {}
    for name, values in nodes.items():
        if not isinstance(name, str) or not isinstance(values, Sequence) or isinstance(values, str):
            raise _Malformed("nodes must map a name to a list of states")
        vals = tuple(str(v) for v in values)
        if len(vals) < 2 or len(set(vals)) != len(vals):
            raise _Malformed(f"node {name!r} needs at least two distinct states")
        states[name] = vals
    if set(parents) != set(states) or set(cpt) != set(states):
        raise _Malformed("parents and cpt must name exactly the nodes")
    pars = {}
    for n, ps in parents.items():
        if not isinstance(ps, Sequence) or isinstance(ps, str) or any(p not in states or p == n for p in ps):
            raise _Malformed(f"bad parents for {n!r}")
        pars[n] = tuple(ps)
    order: list[str] = []
    placed: set[str] = set()
    while len(order) < len(states):
        ready = [n for n in states if n not in placed and all(p in placed for p in pars[n])]
        if not ready:
            raise _Malformed("network has a cycle")
        for n in sorted(ready):
            order.append(n)
            placed.add(n)
    tables: dict[str, dict[tuple[str, ...], dict[str, Fraction]]] = {}
    for n in states:
        rows = cpt[n]
        if not isinstance(rows, Sequence) or isinstance(rows, str):
            raise _Malformed(f"cpt for {n!r} must be a list of rows")
        table: dict[tuple[str, ...], dict[str, Fraction]] = {}
        for row in rows:
            if not isinstance(row, Mapping) or set(row) - {"given", "dist"} or "dist" not in row:
                raise _Malformed(f"cpt rows for {n!r} need 'dist' (and 'given' when it has parents)")
            given = row.get("given", {})
            if not isinstance(given, Mapping) or set(given) != set(pars[n]):
                raise _Malformed(f"cpt row for {n!r} must give exactly its parents {list(pars[n])}")
            key = tuple(str(given[p]) for p in pars[n])
            if any(k not in states[p] for k, p in zip(key, pars[n])):
                raise _Malformed(f"unknown parent state in cpt for {n!r}")
            dist = row["dist"]
            if not isinstance(dist, Mapping) or set(map(str, dist)) != set(states[n]):
                raise _Malformed(f"each dist for {n!r} must cover exactly its states")
            probs = {str(s): _prob(p) for s, p in dist.items()}
            if sum(probs.values()) != 1:
                raise _Malformed(f"a dist for {n!r} does not sum to 1")
            if key in table:
                raise _Malformed(f"duplicate parent assignment for {n!r}")
            table[key] = probs
        expected = 1
        for p in pars[n]:
            expected *= len(states[p])
        if len(table) != expected:
            raise _Malformed(f"cpt for {n!r} covers {len(table)} of {expected} parent assignments")
        tables[n] = table
    return states, pars, tables, order


def network_probability(nodes: Mapping[str, Any], parents: Mapping[str, Any], cpt: Mapping[str, Any],
                        evidence: Mapping[str, Any], query: Mapping[str, Any]) -> Fraction:
    """Exact P(query | evidence) by enumeration over the query's and evidence's ancestors."""
    states, pars, tables, order = _network(nodes, parents, cpt)
    for part in (evidence, query):
        if not isinstance(part, Mapping) or any(k not in states or str(v) not in states[k] for k, v in part.items()):
            raise _Malformed("evidence and query must map known nodes to known states")
    if not query:
        raise _Malformed("query must name at least one node")
    for k in set(evidence) & set(query):
        if str(evidence[k]) != str(query[k]):
            return Fraction(0)
    relevant: set[str] = set()
    stack = [*evidence, *query]
    while stack:
        n = stack.pop()
        if n not in relevant:
            relevant.add(n)
            stack.extend(pars[n])
    names = [n for n in order if n in relevant]
    size = 1
    for n in names:
        size *= len(states[n])
    if size > MAX_JOINT_STATES:
        raise _Malformed("network too large to enumerate")
    fixed = {k: str(v) for k, v in evidence.items()}
    want = {k: str(v) for k, v in query.items()}
    num = den = Fraction(0)
    free = [n for n in names if n not in fixed]
    for combo in product(*(states[n] for n in free)):
        world = {**fixed, **dict(zip(free, combo))}
        p = Fraction(1)
        for n in names:
            p *= tables[n][tuple(world[q] for q in pars[n])][world[n]]
            if not p:
                break
        den += p
        if all(world[k] == v for k, v in want.items()):
            num += p
    if den == 0:
        raise _Malformed("evidence has probability 0 under the network")
    return num / den


def verify_network(nodes: Mapping[str, Any], parents: Mapping[str, Any], cpt: Mapping[str, Any],
                   evidence: Mapping[str, Any], query: Mapping[str, Any], answer: Any,
                   tolerance: Any = "1/1000") -> Verdict:
    """Check a claimed P(query | evidence) against exact inference in the stated network."""
    try:
        truth = network_probability(nodes, parents, cpt, evidence, query)
        error = abs(_prob(answer) - truth)
        tol = Fraction(tolerance)
    except (_Malformed, ValueError, ZeroDivisionError, TypeError, KeyError) as err:
        return _unverifiable(str(err))
    if error > tol:
        return Verdict(REFUTED, "answer outside tolerance", {"exact": str(truth), "approx": float(truth)})
    return Verdict(VERIFIED, "answer within tolerance", {"exact": str(truth), "approx": float(truth)})

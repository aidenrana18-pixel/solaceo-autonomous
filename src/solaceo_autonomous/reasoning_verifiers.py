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


# ----------------------------------------------------------- bayesian network

MAX_NET_NODES = 24
MAX_NET_STATES = 12
MAX_NET_JOINT = 300_000


def _check_network(nodes: Mapping[str, Any]) -> tuple[list[str], dict[str, dict[tuple, dict[str, Fraction]]]]:
    """Validate a network and return (topological order, per-node conditional tables).

    Each node is {"states": [...], "parents": [...], "cpt": [{"given": {parent: state},
    "dist": {state: p}}, ...]}. Every combination of parent states needs exactly one
    row, each row's distribution must name exactly the node's states and sum to 1, and
    the graph must be acyclic. Anything else raises _Malformed.
    """
    if not isinstance(nodes, Mapping) or not 0 < len(nodes) <= MAX_NET_NODES:
        raise _Malformed(f"nodes must be a mapping of 1 to {MAX_NET_NODES} nodes")
    tables: dict[str, dict[tuple, dict[str, Fraction]]] = {}
    parents_of: dict[str, list[str]] = {}
    for name, spec in nodes.items():
        if not isinstance(spec, Mapping) or set(spec) != {"states", "parents", "cpt"}:
            raise _Malformed(f"node {name!r} needs exactly: states, parents, cpt")
        states, parents, rows = spec["states"], spec["parents"], spec["cpt"]
        if (not isinstance(states, list) or not 2 <= len(states) <= MAX_NET_STATES
                or len(set(map(str, states))) != len(states) or not all(isinstance(s, str) for s in states)):
            raise _Malformed(f"node {name!r}: states must be 2 to {MAX_NET_STATES} distinct strings")
        if (not isinstance(parents, list) or len(set(parents)) != len(parents)
                or name in parents or any(p not in nodes for p in parents)):
            raise _Malformed(f"node {name!r}: parents must be distinct known nodes, not itself")
        parents_of[name] = list(parents)
        if not isinstance(rows, list):
            raise _Malformed(f"node {name!r}: cpt must be a list of rows")
        table: dict[tuple, dict[str, Fraction]] = {}
        for row in rows:
            if not isinstance(row, Mapping) or set(row) != {"given", "dist"}:
                raise _Malformed(f"node {name!r}: each row needs exactly given and dist")
            given, dist = row["given"], row["dist"]
            if not isinstance(given, Mapping) or set(given) != set(parents):
                raise _Malformed(f"node {name!r}: 'given' must name exactly the parents")
            for p in parents:
                if given[p] not in nodes[p]["states"]:
                    raise _Malformed(f"node {name!r}: unknown state {given[p]!r} of parent {p!r}")
            key = tuple(given[p] for p in parents)
            if key in table:
                raise _Malformed(f"node {name!r}: duplicate cpt row {key}")
            if not isinstance(dist, Mapping) or set(dist) != set(states):
                raise _Malformed(f"node {name!r}: dist must name exactly the states")
            probs = {s: _fraction(dist[s]) for s in states}
            if sum(probs.values()) != 1:
                raise _Malformed(f"node {name!r}: row {key} sums to {float(sum(probs.values())):.6g}, not 1")
            table[key] = probs
        expected = 1
        for p in parents:
            expected *= len(nodes[p]["states"])
        if len(table) != expected:
            raise _Malformed(f"node {name!r}: needs {expected} cpt rows, has {len(table)}")
        tables[name] = table
    order: list[str] = []
    placed: set[str] = set()
    while len(order) < len(nodes):
        ready = [n for n in nodes if n not in placed and all(p in placed for p in parents_of[n])]
        if not ready:
            raise _Malformed("the parent links contain a cycle")
        for n in ready:
            order.append(n)
            placed.add(n)
    return order, tables


def bayesnet_probability(nodes: Mapping[str, Any], evidence: Mapping[str, str], query_node: str,
                         query_state: str) -> Fraction:
    """Exact P(query_node = query_state | evidence) by enumeration over the relevant ancestors."""
    order, tables = _check_network(nodes)
    if query_node not in nodes or query_state not in nodes[query_node]["states"]:
        raise _Malformed("query names an unknown node or state")
    if not isinstance(evidence, Mapping):
        raise _Malformed("evidence must be a mapping")
    for node, state in evidence.items():
        if node not in nodes or state not in nodes[node]["states"]:
            raise _Malformed(f"evidence names an unknown node or state: {node!r}={state!r}")
    # Nodes that are neither relevant ancestors nor evidence sum out to 1, so skip them.
    relevant: set[str] = set()
    stack = [query_node, *evidence]
    while stack:
        n = stack.pop()
        if n not in relevant:
            relevant.add(n)
            stack.extend(nodes[n]["parents"])
    seq = [n for n in order if n in relevant]
    size = 1
    for n in seq:
        size *= len(nodes[n]["states"])
    if size > MAX_NET_JOINT:
        raise _Malformed(f"{size} joint states exceeds the bound of {MAX_NET_JOINT}")
    totals = {"evidence": Fraction(0), "both": Fraction(0)}

    def walk(i: int, weight: Fraction, chosen: dict[str, str]) -> None:
        if weight == 0:
            return
        if i == len(seq):
            totals["evidence"] += weight
            if chosen[query_node] == query_state:
                totals["both"] += weight
            return
        node = seq[i]
        dist = tables[node][tuple(chosen[p] for p in nodes[node]["parents"])]
        for state in nodes[node]["states"]:
            if node in evidence and evidence[node] != state:
                continue
            chosen[node] = state
            walk(i + 1, weight * dist[state], chosen)
        chosen.pop(node, None)

    walk(0, Fraction(1), {})
    if totals["evidence"] == 0:
        raise _Malformed("the evidence has probability 0 under this network")
    return totals["both"] / totals["evidence"]


def verify_bayesnet(nodes: Mapping[str, Any], evidence: Mapping[str, str], query: Mapping[str, Any],
                    answer: Any, tolerance: Any = "1/1000") -> Verdict:
    """Check a claimed conditional probability against exact inference on the claimed network.

    `tolerance` is relative to the exact value (with a floor of 1e-6), so small
    probabilities are held to a tight absolute error too. The verifier proves the answer
    follows from the network the model wrote down; it cannot tell whether that network
    matches the problem text.
    """
    try:
        if not isinstance(query, Mapping) or set(query) != {"node", "state"}:
            raise _Malformed("query needs exactly node and state")
        exact = bayesnet_probability(nodes, evidence, query["node"], query["state"])
        claimed, tol = _fraction(answer), Fraction(tolerance)
    except (_Malformed, ValueError, ZeroDivisionError, TypeError) as error:
        return _unverifiable(str(error))
    bound = max(abs(exact) * tol, Fraction(1, 1_000_000))
    if abs(claimed - exact) <= bound:
        return Verdict(VERIFIED, "answer matches exact inference on the stated network", float(exact))
    return Verdict(REFUTED, "answer differs from exact inference on the stated network",
                   {"exact": str(exact), "exact_float": float(exact), "claimed": str(claimed)})

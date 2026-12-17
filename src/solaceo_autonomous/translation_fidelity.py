"""Score whether a model's Horn formalization matches a benchmark's own structured theory.

The Horn solver only proves an answer follows from the model's formalization. This module
measures the other half: whether that formalization preserves the source facts, rules and
query. It uses the benchmark authors' structured annotation as the reference and makes no
model calls. Surface differences are normalised (case, underscores, a leading ``is_``, a
plural ``s`` on relations, the variable spelled ``?`` or ``something``), so a mismatch means
a different fact, not a different spelling.
"""
from __future__ import annotations

import re

ATOM = re.compile(r"(-?)([a-z][a-z0-9_]{0,24})\((\?|[a-z][a-z0-9_]{0,24})(?:,([a-z][a-z0-9_]{0,24}|\?))?\)")
GOLD_ATOM = re.compile(r'\("([^"]+)" "([^"]+)" "([^"]+)" "([+~-])"\)')
VARIABLE = "something"
VARIABLES = {"?", VARIABLE, "someone"}
ERRORS = ("facts_missing", "facts_invented", "facts_flipped",
          "rules_missing", "rules_invented", "rules_reversed")


def _entity(name: str) -> str:
    return VARIABLE if name in VARIABLES else name.lower().replace("_", "").replace(" ", "")


def _relation(name: str) -> str:
    name = name.lower().replace("_", "").replace(" ", "")
    return name if name == "is" or not name.endswith("s") else name[:-1]


def model_atom(text: str) -> tuple:
    """(subject, relation, object, polarity) for a model atom such as -sees(cat,dog)."""
    match = ATOM.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        raise ValueError("invalid atom")
    sign, pred, first, second = match.groups()
    polarity = "-" if sign else "+"
    if second is None:
        pred = pred[3:] if pred.startswith("is_") else pred
        return (_entity(first), "is", _entity(pred), polarity)
    return (_entity(first), _relation(pred), _entity(second), polarity)


def gold_atoms(representation: str) -> list[tuple]:
    # In OWA rule bodies ProofWriter marks "not" with "~"; it means the explicit negation.
    return [(_entity(s), _relation(r), _entity(o), "-" if p == "~" else p)
            for s, r, o, p in GOLD_ATOM.findall(representation)]


def gold_rule(representation: str) -> tuple:
    body, _, head = representation.partition("->")
    atoms, heads = gold_atoms(body), gold_atoms(head)
    if len(heads) != 1 or not atoms:
        raise ValueError("unparseable gold rule")
    return (frozenset(atoms), heads[0])


def reference(theory: dict, query_representation: str) -> dict:
    """Canonical reference from a ProofWriter-style record's triples, rules and question."""
    queries = gold_atoms(query_representation)
    if len(queries) != 1:
        raise ValueError("unparseable gold query")
    return {"facts": {a for t in theory["triples"].values() for a in gold_atoms(t["representation"])},
            "rules": {gold_rule(r["representation"]) for r in theory["rules"].values()},
            "query": queries[0]}


def formalization(claim: dict) -> dict:
    """Canonical form of a {"facts", "rules", "query"} claim."""
    return {"facts": {model_atom(f) for f in claim["facts"]},
            "rules": {(frozenset(model_atom(a) for a in r["if"]), model_atom(r["then"]))
                      for r in claim["rules"]},
            "query": model_atom(claim["query"])}


def _flip(atom: tuple) -> tuple:
    return (*atom[:3], "-" if atom[3] == "+" else "+")


def compare(claim: dict, ref: dict) -> dict:
    """Diagnose omissions, inventions, polarity flips and reversed rules."""
    try:
        got = formalization(claim)
    except (KeyError, TypeError, ValueError):
        return {"parsed": False, "faithful": False}
    facts, rules = got["facts"], got["rules"]
    flipped = {a for a in facts - ref["facts"] if _flip(a) in ref["facts"]}
    reversed_rules = {r for r in rules - ref["rules"]
                      if len(r[0]) == 1 and (frozenset([r[1]]), next(iter(r[0]))) in ref["rules"]}
    out = {
        "parsed": True,
        "facts_missing": len(ref["facts"] - facts),
        "facts_invented": len(facts - ref["facts"] - flipped),
        "facts_flipped": len(flipped),
        "rules_missing": len(ref["rules"] - rules),
        "rules_invented": len(rules - ref["rules"] - reversed_rules),
        "rules_reversed": len(reversed_rules),
        "query_ok": got["query"] == ref["query"],
        "query_negation_flipped": got["query"] == _flip(ref["query"]),
    }
    out["faithful"] = out["query_ok"] and not any(out[k] for k in ERRORS)
    return out


def summarise(rows: list[dict]) -> dict:
    """Aggregate per-item comparisons and how often faithful claims gave the right answer."""
    parsed = [r for r in rows if r.get("parsed")]
    summary = {"items": len(rows), "parsed": len(parsed),
               "faithful": sum(r["faithful"] for r in parsed),
               "query_wrong": sum(not r["query_ok"] for r in parsed)}
    summary.update({k: sum(1 for r in parsed if r[k]) for k in ERRORS})
    for flag in (True, False):
        group = [r for r in parsed if r["faithful"] is flag and "answer_correct" in r]
        summary["correct_when_faithful" if flag else "correct_when_unfaithful"] = {
            "n": len(group), "correct": sum(bool(r["answer_correct"]) for r in group)}
    return summary

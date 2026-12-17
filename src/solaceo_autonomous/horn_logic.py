"""Open-world Horn-rule reasoning: a model formalizes, an exact forward-chainer decides.

Measured on AI2 ProofWriter (OWA, depth 5): 120/120 with this route against 106/120 for the same
model answering directly (docs/reports/phase10/proofwriter-n120). The solver checks the
formalization's logic, not whether it matches the English text.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable

LABELS = ("true", "false", "unknown")
FIELD = {"type": "string", "maxLength": 100}
CLAIM = {
    "type": "object",
    "properties": {
        "facts": {"type": "array", "items": FIELD},
        "rules": {"type": "array", "items": {
            "type": "object", "properties": {"if": {"type": "array", "items": FIELD}, "then": FIELD},
            "required": ["if", "then"], "additionalProperties": False,
        }},
        "query": FIELD,
    },
    "required": ["facts", "rules", "query"], "additionalProperties": False,
}
ATOM = re.compile(r"(-?)([a-z][a-z0-9_]{0,24})\((\?|[a-z][a-z0-9_]{0,24})(?:,([a-z][a-z0-9_]{0,24}|\?))?\)")
INSTRUCTIONS = (
    "Translate every fact and rule and the query into atoms pred(name) or pred(name,object). "
    "Use a leading minus for explicit negation. Write a generic rule's single variable as ?. "
    "A rule is an object with an array 'if' of atoms jointly required and one atom 'then'. "
    "For direction-sensitive relations keep argument order. The query must represent the sentence "
    "as written, including any explicit negation. Provide the formalization, with no answer label. "
    "Use lowercase ASCII tokens with underscores, no spaces within atoms. Preserve every stated "
    "fact and rule. Do not add facts, reverse implications, or treat missing facts as negatives."
)



OWA_PREAMBLE = ("Under open-world rules, true means derivable, false means the explicit "
                "negation is derivable, and unknown means neither is derivable. "
                "Use only the stated facts and implications.")


def classify(claim):
    def atom(text):
        if not isinstance(text, str) or not (match := ATOM.fullmatch(text)):
            raise ValueError("invalid atom")
        return tuple(part for part in match.groups() if part is not None)

    if set(claim) != set(CLAIM["required"]) or len(claim["facts"]) > 128 or len(claim["rules"]) > 64:
        raise ValueError("invalid formalization")
    state = {atom(fact) for fact in claim["facts"]}
    query = atom(claim["query"])
    if any("?" in row[2:] for row in {*state, query}):
        raise ValueError("facts and query must be ground")
    rules = []
    universe = {arg for row in {*state, query} for arg in row[2:]}
    for rule in claim["rules"]:
        if set(rule) != {"if", "then"} or not 1 <= len(rule["if"]) <= 8:
            raise ValueError("invalid rule")
        body = tuple(atom(text) for text in rule["if"])
        head = atom(rule["then"])
        if "?" in head and not any("?" in row for row in body):
            raise ValueError("unbound head variable")
        universe.update(arg for row in (*body, head) for arg in row[2:] if arg != "?")
        rules.append((body, head))
    if len(universe) > 64:
        raise ValueError("too many constants")

    grounded = []
    for body, head in rules:
        if any("?" in row for row in (*body, head)):
            for name in sorted(universe):
                grounded.append((frozenset(tuple(name if v == "?" else v for v in row) for row in body),
                                 tuple(name if v == "?" else v for v in head)))
        else:
            grounded.append((frozenset(body), head))
    for _ in range(len(grounded) + 1):
        extra = {head for body, head in grounded if body <= state} - state
        if not extra:
            break
        state.update(extra)
    opposite = ("" if query[0] else "-", *query[1:])
    if query in state and opposite in state:
        raise ValueError("formalization entails both polarities")
    return "true" if query in state else "false" if opposite in state else "unknown"



def answer(formalize: Callable[[str, dict], str], theory: str, statement: str, *, retry: bool = True) -> dict:
    """Ask `formalize(prompt, schema)` for a Horn formalization and derive the label exactly.

    On a rejected formalization, one repair attempt is made with the solver's complaint (never the
    answer). Returns label, attempts and whether a repair was needed.
    """
    prompt = f"{OWA_PREAMBLE}\nTheory: {theory}\nStatement: {statement}\n{INSTRUCTIONS}"
    try:
        return {"label": classify(json.loads(formalize(prompt, CLAIM))), "attempts": 1, "repaired": False}
    except ValueError as invalid:
        if not retry:
            raise
        followup = (prompt + f"\nYour previous formalization was rejected by the solver: {invalid}. "
                    "Return a corrected formalization.")
        return {"label": classify(json.loads(formalize(followup, CLAIM))), "attempts": 2, "repaired": True}

"""Adapter from QUITE (Bayesian-network word problems) to `bayesnet` claims.

QUITE (Schrader et al., EMNLP 2024, Bosch Research) is public, CC BY 4.0, and its
authors ask for citation. Cite: "QUITE: Quantifying Uncertainty in Natural Language Text
in Bayesian Reasoning Scenarios". It is public, so models may have seen it. This module
holds no data; the caller names a directory of QUITE `data/<file>.json` files, which
stay outside the repository.

A problem gives the numeric premises (probabilities in words), the network's nodes,
states and parent links, then evidence statements and a query in plain language. The
model must turn the premises into conditional tables, map the evidence and the query to
nodes and states, and compute the probability. The checker then recomputes it exactly.

Three separate scores are reported, because they fail separately:
  structure_ok  the claim's nodes, states and parents match the network we gave it
  verified      the claim's answer follows from the tables the model wrote
  correct       the claim's answer matches QUITE's own answer
"verified but not correct" means the model mis-read a premise, the evidence or the query.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import claim_schema

REL_TOL = 1e-3
ABS_FLOOR = 1e-5
# Networks with at most this many nodes keep claims short enough for a cheap trial.
SMALL_NETWORK = 7


@dataclass(frozen=True)
class Item:
    network: str
    qe_id: int
    text: str
    answer: float
    structure: Mapping[str, Any]   # {node: {"states": [...], "parents": [...]}}
    query_text: str


def close(a: float, b: float) -> bool:
    return abs(a - b) <= max(abs(b) * REL_TOL, ABS_FLOOR)


def _structure(data: Mapping[str, Any]) -> dict[str, dict[str, list[str]]]:
    parents = {c["node"]: list(c["incoming"]) for c in data["connectivity"]}
    return {n["name"]: {"states": list(n["states"]), "parents": parents.get(n["name"], [])}
            for n in data["nodes"]}


def _text(network: str, data: Mapping[str, Any], qe: Mapping[str, Any]) -> str:
    structure = _structure(data)
    lines = [f"Network: {network}", "", "Nodes (name: states; parents):"]
    for name, spec in structure.items():
        parents = ", ".join(spec["parents"]) or "none"
        lines.append(f"- {name}: {' | '.join(spec['states'])}; parents: {parents}")
    lines += ["", "Probabilistic premises:"]
    lines += [f"{i + 1}. {p['content']}" for i, p in enumerate(data["numeric_premises"])]
    lines += ["", "Evidence:"] + [f"- {e}" for e in qe["evidences"]] + ["", f"Question: {qe['query']}"]
    return "\n".join(lines)


def load_items(data_dir: str | Path, *, limit: int | None = None, seed: int = 0,
               max_nodes: int | None = SMALL_NETWORK, networks: Sequence[str] | None = None) -> list[Item]:
    items: list[Item] = []
    for path in sorted(Path(data_dir).glob("*.json")):
        if networks is not None and path.stem not in networks:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if max_nodes is not None and len(data["nodes"]) > max_nodes:
            continue
        structure = _structure(data)
        for qe in data["evidence_query_pairs"]:
            items.append(Item(path.stem, qe["id"], _text(path.stem, data, qe), float(qe["answer"]),
                              structure, qe["query"]))
    random.Random(seed).shuffle(items)
    return items[:limit] if limit is not None else items


def direct_prompt(item: Item) -> str:
    return (f"{item.text}\n\nAssume the premises fully define the network. Give the probability "
            'asked for as a decimal number. Return JSON: {"answer": <number between 0 and 1>}')


def score_direct(item: Item, text: Any) -> bool:
    try:
        value = float(json.loads(text).get("answer"))
    except (ValueError, TypeError, AttributeError):
        return False
    return close(value, item.answer)


def structure_ok(item: Item, claim: Mapping[str, Any] | None) -> bool:
    """Do the claim's nodes, states and parent links match the network given in the problem?"""
    try:
        nodes = claim["payload"]["nodes"]
        return (set(nodes) == set(item.structure) and all(
            list(nodes[n]["states"]) == item.structure[n]["states"]
            and set(nodes[n]["parents"]) == set(item.structure[n]["parents"]) for n in nodes))
    except (KeyError, TypeError):
        return False


def score_claim(item: Item, claim: Mapping[str, Any] | None) -> dict[str, bool]:
    if not claim or claim.get("mode") != "bayesnet":
        return {"verified": False, "correct": False, "structure_ok": False}
    verified = claim_schema.verify_claim(claim).ok
    try:
        correct = verified and close(float(claim_schema.rv._fraction(claim["payload"]["answer"])), item.answer)
    except (KeyError, TypeError, ValueError):
        correct = False
    return {"verified": verified, "correct": bool(correct), "structure_ok": structure_ok(item, claim)}


def summarise(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    accepted = [r for r in rows if r["final"]["verified"]]
    return {
        "n": n,
        "direct_correct": sum(r["direct"] for r in rows),
        "claim_first_correct": sum(r["first"]["correct"] for r in rows),
        "claim_final_correct": sum(r["final"]["correct"] for r in rows),
        "accepted": len(accepted),
        "accepted_and_correct": sum(r["final"]["correct"] for r in accepted),
        "accepted_but_wrong": sum(not r["final"]["correct"] for r in accepted),
        "structure_ok": sum(r["final"]["structure_ok"] for r in rows),
        "unverified": n - len(accepted),
        "errors": sum(bool(r.get("error")) for r in rows),
    }

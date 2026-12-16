"""Adapter from BIG-Bench Hard logic tasks to reasoning claims (Phase 2, external test set).

BBH is public, MIT licensed, probably seen by the models we test, and its files carry a
canary string: the data must never be committed or used for training. This module holds
no data. It reads task files from a directory the caller names.

Tasks covered, and how each BBH answer maps to a claim in `claim_schema`:
  boolean_expressions  True -> "entails", False -> "not_entails"
  web_of_lies          Yes  -> "entails", No    -> "not_entails"
  formal_fallacies     valid -> "entails", invalid -> "not_entails"

All three use the entailment mode: the model writes premises and a conclusion, and says
whether the premises entail it. For the first two the premises fix every truth value, so
"entails" means the conclusion is true and "not_entails" means it is false.

formal_fallacies items are first-order. The checker is propositional, so an item is
in scope only if its premises and conclusion are purely universal ("whoever is X is Y",
"no X is Y"), where treating one arbitrary individual as a proposition is sound. Items
with "some", "there is" and similar existential wording are out of scope and counted,
not hidden. This is a text filter, not a parser, so a few in-scope items may still use
a relation the checker cannot express; they will show up as unverifiable.
Not covered: logical_deduction (needs a constraint mode), causal_judgement.
"""

from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import claim_schema

TASKS = ("boolean_expressions", "web_of_lies", "formal_fallacies")
_ANSWER = {
    "boolean_expressions": {"True": "entails", "False": "not_entails"},
    "web_of_lies": {"Yes": "entails", "No": "not_entails"},
    "formal_fallacies": {"valid": "entails", "invalid": "not_entails"},
}
_HINT = {
    "boolean_expressions": (
        "Formalise with entailment. Use the atoms \"true\" and \"false\" with premises "
        "\"true\" and [\"not\", \"false\"], and write the expression as the conclusion. "
        "claim = \"entails\" if the expression is True, otherwise \"not_entails\"."),
    "web_of_lies": (
        "Formalise with entailment. Give each person an atom meaning \"tells the truth\". "
        "A person who says X is truthful iff X holds. Conclusion: the person asked about "
        "tells the truth. claim = \"entails\" if the answer is Yes, otherwise \"not_entails\"."),
    "formal_fallacies": (
        "Formalise with entailment. Treat each property of one arbitrary individual as an "
        "atom, and each \"whoever/everyone who ... is ...\" statement as an implication. "
        "claim = \"entails\" if the argument is deductively valid, otherwise \"not_entails\"."),
}
_NOT_UNIVERSAL = re.compile(r"\b(some|there is|there exists|at least one|exactly one|nobody except|no one except)\b", re.I)


@dataclass(frozen=True)
class Item:
    task: str
    index: int
    text: str
    target: str
    in_scope: bool

    @property
    def expected_claim(self) -> str:
        return _ANSWER[self.task][self.target]


def _in_scope(task: str, text: str) -> bool:
    if task != "formal_fallacies":
        return True
    premises = text.split("Is the argument", 1)[0]
    return not _NOT_UNIVERSAL.search(premises)


def load_items(data_dir: str | Path, task: str, *, limit: int | None = None, seed: int = 0,
               in_scope_only: bool = True) -> list[Item]:
    """Load one task, deterministically shuffled by `seed`, optionally capped at `limit`."""
    if task not in TASKS:
        raise ValueError(f"unsupported task {task!r}")
    raw = json.loads((Path(data_dir) / f"{task}.json").read_text(encoding="utf-8"))
    items = []
    for i, example in enumerate(raw["examples"]):
        if example["target"] not in _ANSWER[task]:
            raise ValueError(f"unexpected target {example['target']!r} in {task}")
        items.append(Item(task, i, example["input"].strip(), example["target"], _in_scope(task, example["input"])))
    random.Random(f"{seed}:{task}").shuffle(items)
    if in_scope_only:
        items = [i for i in items if i.in_scope]
    return items[:limit] if limit is not None else items


def problem_text(item: Item) -> str:
    """The text given to the claim prompt: the BBH item plus a task-specific hint."""
    return f"{item.text}\n\n{_HINT[item.task]}"


def direct_prompt(item: Item) -> str:
    """Baseline prompt with no formalisation and no verifier, for the same model."""
    options = " or ".join(_ANSWER[item.task])
    return (f"{item.text}\n\nAnswer with exactly one of: {options}. "
            'Return JSON: {"answer": "<one option>"}')


def score_direct(item: Item, text: Any) -> bool:
    try:
        answer = json.loads(text).get("answer") if isinstance(text, str) else None
    except (ValueError, AttributeError):
        return False
    return isinstance(answer, str) and answer.strip().lower() == item.target.lower()


def score_claim(item: Item, claim: Mapping[str, Any] | None) -> dict[str, bool]:
    """Score one claim against BBH's own answer.

    `verified` says the checker accepted the model's formalisation; `correct` says the
    model's answer matches BBH. A claim that is verified but incorrect is a faithful-
    looking but wrong formalisation, the failure the checker cannot see by itself.
    """
    if not claim:
        return {"verified": False, "correct": False}
    verified = claim_schema.verify_claim(claim).ok
    payload = claim.get("payload") if isinstance(claim.get("payload"), Mapping) else {}
    correct = claim.get("mode") == "entailment" and payload.get("claim") == item.expected_claim
    return {"verified": verified, "correct": bool(correct)}


def summarise(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate per-item records with keys task, verified_correct counts etc.

    Each row: {"task", "direct": bool, "first": {"verified","correct"}, "final": {...}}.
    "Accepted" means verified; accuracy among accepted items is the number that matters
    if the verifier is used as a gate.
    """
    out: dict[str, Any] = {"n": len(rows), "by_task": {}}
    for task in sorted({r["task"] for r in rows}):
        group = [r for r in rows if r["task"] == task]
        n = len(group)
        accepted = [r for r in group if r["final"]["verified"]]
        out["by_task"][task] = {
            "n": n,
            "direct_correct": sum(r["direct"] for r in group),
            "claim_first_correct": sum(r["first"]["correct"] for r in group),
            "claim_final_correct": sum(r["final"]["correct"] for r in group),
            "accepted": len(accepted),
            "accepted_and_correct": sum(r["final"]["correct"] for r in accepted),
            "unverified": n - len(accepted),
            "errors": sum(bool(r.get("error")) for r in group),
        }
    return out

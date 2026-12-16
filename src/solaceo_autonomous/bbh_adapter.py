"""Adapter from BIG-Bench Hard logic tasks to the reasoning-claim checker (Phase 2).

For each BBH item the model states its answer in BBH's own format AND returns a claim in
`claim_schema` form that should justify it. We then score three separate things:

  answer_correct     the stated answer equals BBH's target (the external measure)
  verified           the claim passes the deterministic checker
  claim_matches      the answer implied by the claim equals the stated answer

`verified and not answer_correct` is the important failure: the checker accepted a claim
whose formalisation was wrong. It is reported, never hidden.

BBH data is external and public (see benchmarks/external/bbh/README.md); it may be in the
model's training data. No model, network or file write happens here: the model client is
injected, and the data directory is passed in.
"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from . import claim_prompt, claim_schema
from . import reasoning_verifiers as rv

# task -> (answer labels, how the claim encodes the answer, task hint for the prompt)
TASKS: dict[str, dict[str, Any]] = {
    "formal_fallacies": {
        "labels": ("valid", "invalid"),
        "kind": "binary",
        "from_claim": {"entails": "valid", "not_entails": "invalid"},
        "hint": ("Use mode entailment. Formalise the argument propositionally for one arbitrary "
                 "individual: each predicate applied to that individual is an atom. Premises are the "
                 "stated premises, conclusion is the stated conclusion. claim \"entails\" means valid, "
                 "\"not_entails\" means invalid. answer is \"valid\" or \"invalid\"."),
    },
    "web_of_lies": {
        "labels": ("Yes", "No"),
        "kind": "binary",
        "from_claim": {"entails": "Yes", "not_entails": "No"},
        "hint": ("Use mode entailment. One atom per person meaning that person tells the truth. "
                 "\"X says Y tells the truth\" is [\"iff\", x, y]; \"X says Y lies\" is "
                 "[\"iff\", x, [\"not\", y]]. Conclusion is the atom of the person asked about. "
                 "claim \"entails\" means Yes, \"not_entails\" means No. answer is \"Yes\" or \"No\"."),
    },
    "boolean_expressions": {
        "labels": ("True", "False"),
        "kind": "binary",
        "from_claim": {"entails": "True", "not_entails": "False"},
        "hint": ("Use mode entailment. Premises are [\"t\", [\"not\", \"f\"]]; write the expression as "
                 "the conclusion using atom t for True and f for False. claim \"entails\" means the "
                 "expression is True, \"not_entails\" means False. answer is \"True\" or \"False\"."),
    },
}
for _n in ("three", "five", "seven"):
    TASKS[f"logical_deduction_{_n}_objects"] = {
        "labels": None,
        "kind": "option",
        "from_claim": None,
        "hint": ("Use mode entailment. Atoms are short \"<object><position>\" names such as \"jay1\" "
                 "(position 1 = leftmost/first/oldest/cheapest as the paragraph orders it). Keep the claim "
                 "compact: at most 8 premises. Put every 'each object in exactly one position and each "
                 "position holds exactly one object' constraint into ONE [\"and\", ...] premise, and "
                 "state each fact from the paragraph as one premise. The conclusion is the statement "
                 "of the option you choose, and claim is \"entails\". answer is the option letter in "
                 "parentheses, e.g. \"(B)\"."),
    }

API_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}, "claim_json": {"type": "string"}},
    "required": ["answer", "claim_json"],
}

_OPTION = re.compile(r"\(([A-G])\)")


def load_items(data_dir: Path, task: str, n: int, seed: int = 0) -> list[dict[str, Any]]:
    """A fixed, seeded sample of n items from one task file, each tagged with task and index."""
    examples = json.loads((Path(data_dir) / f"{task}.json").read_text(encoding="utf-8"))["examples"]
    order = list(range(len(examples)))
    random.Random(f"{task}:{seed}").shuffle(order)
    return [{"task": task, "index": i, "input": examples[i]["input"], "target": examples[i]["target"].strip()}
            for i in sorted(order[:n])]


def build_prompt(item: Mapping[str, Any], feedback: str | None = None) -> str:
    task = TASKS[item["task"]]
    text = (f"{claim_prompt.INSTRUCTIONS}\n\nAlso return `answer`, your final answer in the problem's own "
            f"format.\nFor this task: {task['hint']}\n\nProblem:\n{item['input'].strip()}\n")
    if feedback:
        text += f"\nYour previous claim was checked and found wrong:\n{feedback}\nReturn a corrected answer and claim.\n"
    return text


def normalise_answer(task: str, answer: Any) -> str | None:
    if not isinstance(answer, str):
        return None
    spec = TASKS[task]
    if spec["kind"] == "option":
        m = _OPTION.search(answer) or re.fullmatch(r"\s*([A-G])\s*", answer)
        return f"({m.group(1)})" if m else None
    for label in spec["labels"]:
        if answer.strip().strip(".").lower() == label.lower():
            return label
    return None


def claim_answer(task: str, claim: Mapping[str, Any] | None) -> str | None:
    """The answer the claim itself commits to, where the task makes that well defined."""
    spec = TASKS[task]
    if not claim or spec["from_claim"] is None or claim.get("mode") != "entailment":
        return None
    payload = claim.get("payload")
    return spec["from_claim"].get(payload.get("claim")) if isinstance(payload, Mapping) else None


def _parse(raw: Any) -> tuple[Any, dict[str, Any] | None, str]:
    try:
        outer = json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        return None, None, "output was not valid JSON"
    if not isinstance(outer, dict):
        return None, None, "output was not a JSON object"
    claim, error = claim_prompt.parse_claim_text(json.dumps({"claim_json": outer.get("claim_json")}))
    return outer.get("answer"), claim, error


def solve_item(call: Callable[[str], str], item: Mapping[str, Any], retries: int = 1) -> dict[str, Any]:
    """Ask, verify, retry once with the witness on a non-verified claim. One record per attempt."""
    task = item["task"]
    attempts: list[dict[str, Any]] = []
    feedback = None
    for _ in range(retries + 1):
        answer_raw, claim, error = _parse(call(build_prompt(item, feedback)))
        verdict = claim_schema.verify_claim(claim) if claim is not None else rv.Verdict(rv.UNVERIFIABLE, error)
        answer = normalise_answer(task, answer_raw)
        implied = claim_answer(task, claim)
        attempts.append({"status": verdict.status, "reason": verdict.reason, "answer": answer,
                         "answer_correct": answer == item["target"],
                         "claim_matches": None if implied is None else implied == answer,
                         "claim": claim})
        if verdict.ok:
            break
        feedback = claim_prompt.describe(verdict)
    return {"task": task, "index": item["index"], "target": item["target"], "attempts": attempts,
            "final": attempts[-1]}


def summarise(results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Per task and overall: accuracy, verification, and the verified-but-wrong count."""
    def counts(rs: Sequence[Mapping[str, Any]]) -> dict[str, int]:
        first = [r["attempts"][0] for r in rs]
        final = [r["final"] for r in rs]
        return {
            "n": len(rs),
            "first_answer_correct": sum(a["answer_correct"] for a in first),
            "final_answer_correct": sum(a["answer_correct"] for a in final),
            "final_verified": sum(a["status"] == rv.VERIFIED for a in final),
            "final_unverifiable": sum(a["status"] == rv.UNVERIFIABLE for a in final),
            "final_refuted": sum(a["status"] == rv.REFUTED for a in final),
            "verified_and_correct": sum(a["status"] == rv.VERIFIED and a["answer_correct"] for a in final),
            "verified_but_wrong": sum(a["status"] == rv.VERIFIED and not a["answer_correct"] for a in final),
            "claim_answer_mismatch": sum(a["claim_matches"] is False for a in final),
            "retries_used": sum(len(r["attempts"]) > 1 for r in rs),
        }
    tasks = sorted({r["task"] for r in results})
    return {"overall": counts(results), "by_task": {t: counts([r for r in results if r["task"] == t]) for t in tasks}}

"""Phase 2 logic track: BIG-Bench Hard logic tasks, the claim checker against a direct answer.

The data is external and public (MIT, BIG-bench canary GUID), probably in the model's training
data, and never committed: ``freeze`` reads a local copy whose file hashes must match the pinned
manifest (``benchmarks/external/bbh/manifest.json``). Items that earlier trials sampled (seeds 0
and 1, up to 40 per task) are excluded, so every campaign item is fresh to Solaceo's development.

Arms:

* ``direct``: the model answers in BBH's own format, nothing else (the baseline);
* the Solaceo arm: the model answers AND formalises a claim that the deterministic checker
  verifies (``bbh_adapter.solve_item``); a claim that fails is sent back once with the checker's
  witness. Options are bounded hypotheses for the development rounds.
"""
from __future__ import annotations

import json
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import bbh_adapter
from ..reasoning_verifiers import VERIFIED
from .core import CampaignError, file_sha256, write_json

NAME = "bbh_logic"
PHASE = 2
DIMENSION = "reasoning"
TASKS = ("boolean_expressions", "formal_fallacies", "web_of_lies", "logical_deduction_three_objects",
         "logical_deduction_five_objects")
GROUP_SIZES = {"dev": 8, "A": 25, "B": 25}  # per task
USED_BEFORE = {"seeds": (0, 1), "per_task": 40}  # earlier trials' samples, excluded
TASK_OUTPUT_TOKENS = 12_000
ATTEMPT_TOKENS = 4_000
BASELINE_ARM = "direct"
INCUMBENT = {"retries": 1, "trust_claim": False}
CANDIDATES = [  # (option, value, failure categories it targets, relative cost rank)
    ("trust_claim", True, {"claim_answer_mismatch"}, 0),
    ("retries", 2, {"unverified_wrong", "refuted_wrong", "invalid_response"}, 1),
]
DIRECT_SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}
MANIFEST_PATH = Path(__file__).resolve().parents[3] / "benchmarks/external/bbh/manifest.json"
UPSTREAM = {"name": "BIG-Bench Hard", "url": "https://github.com/suzgunmirac/BIG-Bench-Hard",
            "license": "MIT", "authors": "Mirac Suzgun, Nathan Scales, Nathanael Schärli, Sebastian Gehrmann, "
            "Yi Tay, Hyung Won Chung, Aakanksha Chowdhery, Quoc V. Le, Ed H. Chi, Denny Zhou and Jason Wei",
            "exposure": "public since 2022 with a canary GUID; probably in model training data"}


def _used(data_dir: Path, task: str) -> set[int]:
    return {it["index"] for seed in USED_BEFORE["seeds"]
            for it in bbh_adapter.load_items(data_dir, task, USED_BEFORE["per_task"], seed)}


def freeze(sources: dict[str, Any], inputs: Path, grader: Path, seed: int,
           sizes: dict[str, int] | None = None) -> dict[str, Any]:
    data_dir = Path(sources["bbh_dir"])
    pinned = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    for task in TASKS:
        expected = pinned["files"][f"{task}.json"]["sha256"]
        if file_sha256(data_dir / f"{task}.json") != expected:
            raise CampaignError(f"BBH {task}.json does not match the pinned hash")
    sizes = sizes or GROUP_SIZES
    rng = random.Random(seed)
    groups: dict[str, dict[str, Any]] = {g: {} for g in sizes}
    labels: dict[str, Any] = {}
    excluded = {}
    for task in TASKS:
        examples = json.loads((data_dir / f"{task}.json").read_text(encoding="utf-8"))["examples"]
        used = _used(data_dir, task)
        excluded[task] = len(used)
        fresh = sorted(set(range(len(examples))) - used)
        rng.shuffle(fresh)
        need = sum(sizes.values())
        if len(fresh) < need:
            raise CampaignError(f"BBH {task}: {len(fresh)} fresh items, {need} needed")
        start = 0
        for group, n in sizes.items():
            for index in sorted(fresh[start:start + n]):
                tid = f"{group}:{task}/{index}"
                groups[group][tid] = {"task": task, "index": index, "input": examples[index]["input"]}
                labels[tid] = {"target": examples[index]["target"].strip(), "task": task}
            start += n
    write_json(inputs / "tasks.json", {"groups": groups})
    write_json(grader / "labels.json", labels)
    return {"upstream": {**UPSTREAM, "revision": pinned["commit"]},
            "splits": {g: sorted(rows) for g, rows in groups.items()},
            "excluded_previously_sampled": excluded, "group_sizes_per_task": sizes,
            "task_output_tokens": TASK_OUTPUT_TOKENS}


# ------------------------------------------------------------------------------- inference
def direct_prompt(task: dict[str, Any]) -> str:
    return (f"Solve the problem. Return `answer`, your final answer in the problem's own format "
            f"(an option letter in parentheses, or the word the question asks for).\n\nProblem:\n"
            f"{task['input'].strip()}\n")


def run_task(task: dict[str, Any], arm: str, options: dict[str, Any], call: Callable,
             prepared: Any, root: Path) -> dict[str, Any]:
    from .providers import ModelFailure
    try:
        if arm == BASELINE_ARM:
            try:
                raw = json.loads(call(direct_prompt(task), DIRECT_SCHEMA, ATTEMPT_TOKENS)).get("answer")
            except ValueError:
                return {"error": "invalid_response"}
            return {"answer": bbh_adapter.normalise_answer(task["task"], raw)}
        result = bbh_adapter.solve_item(lambda prompt: call(prompt, bbh_adapter.API_SCHEMA, ATTEMPT_TOKENS),
                                        {**task, "target": None},  # the label never reaches the candidate
                                        retries=int(options.get("retries", 1)))
    except ModelFailure as exc:
        return {"error": exc.kind}
    final = result["final"]
    answer = final["answer"]
    implied = bbh_adapter.claim_answer(task["task"], final["claim"])
    if options.get("trust_claim") and final["status"] == VERIFIED and implied is not None:
        answer = implied  # a verified claim outranks a stated answer that contradicts it
    return {"answer": answer, "status": final["status"], "claim_answer": implied,
            "attempts": len(result["attempts"])}


# ------------------------------------------------------------------------------------ grade
def grade_in_worker(job: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for arm, answers in sorted(job["answers"].items()):
        graded = {}
        for tid, answer in sorted(answers.items()):
            label = job["labels"][tid]
            correct = answer.get("answer") is not None and answer.get("answer") == label["target"]
            if answer.get("state") and answer["state"] != "completed":
                category = answer["state"]
            elif answer.get("error"):
                category = answer["error"]
            elif correct:
                category = "correct"
            elif answer.get("answer") is None:
                category = "invalid_response"
            elif "status" not in answer:
                category = "wrong"
            elif answer.get("claim_answer") is not None and answer["claim_answer"] != answer["answer"]:
                category = "claim_answer_mismatch"
            elif answer["status"] == VERIFIED:
                category = "verified_but_wrong"
            else:
                category = f"{answer['status']}_wrong"
            graded[tid] = {"correct": category == "correct", "category": category, "kind": label["task"]}
        out[arm] = graded
    return out


def exposure_strings(labels: dict[str, Any]) -> dict[str, list[str]]:
    return {}  # targets are option letters or yes/no words that every prompt already lists


def regression_ok(incumbent: dict[str, dict], candidate: dict[str, dict]) -> tuple[bool, str]:
    for task in TASKS:
        ids = [t for t, g in incumbent.items() if g["kind"] == task]
        before = sum(incumbent[t]["correct"] for t in ids)
        after = sum(candidate[t]["correct"] for t in ids)
        if after < before:
            return False, f"{task} accuracy fell {before}->{after}"
    return True, "ok"


def options_key(options: dict[str, Any]) -> str:
    on = [f"{k}={v}" for k, v in sorted(options.items()) if INCUMBENT.get(k) != v]
    return "claims[" + ",".join(on) + "]" if on else "claims[incumbent]"

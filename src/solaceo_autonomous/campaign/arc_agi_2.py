"""Phase 10 transfer track: ARC-AGI-2, the same model directly and through Solaceo's program search.

Every arm sees only a task's official demonstration pairs and its test input(s), and submits at
most two attempts per test input (the official rule: a task is solved when every test output is
matched by one of its two attempts). The system is frozen on development tasks drawn from the
public *training* set before any evaluation task is opened; the held-aside groups split the 120
public *evaluation* tasks.

Arms (claude-haiku-5-5 in both):

* ``direct``: the model writes its two attempts as grids;
* the Solaceo arm: the model writes a Python ``transform(grid)``; the network-less worker runs it
  on the demonstration inputs, and only a program that reproduces every demonstration output is
  trusted to produce an attempt. A failing draft goes back with the mismatches (``programs`` drafts
  in all). If fewer than two attempts come from verified programs, the remaining attempts come from
  the last draft's output and, if needed, one direct guess, so the attempt limit stays two. With
  ``rule_search`` on, ``grid_puzzles`` looks for a rule first, without a model: a trusted rule
  supplies the first attempt and leaves one for the model; an untrusted one is only used in place
  of a program that failed its demonstrations.

The data is public (Apache-2.0); evaluation tasks are probably not in training data before 2025,
but exposure is unknown. Nothing is committed: ``freeze`` reads a pinned checkout.
"""
from __future__ import annotations

import json
import random
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Any

from ..grid_puzzles import solve
from .core import CampaignError, write_json
from .quixbugs import check_safety

NAME = "arc_agi_2"
PHASE = 10
DIMENSION = "transfer"
SOURCE = {"repo": "https://github.com/arcprize/ARC-AGI-2", "revision": "f3283f727488ad98fe575ea6a5ac981e4a188e49",
          "tree_sha256": "13acdafd5c466ac25b7bd0150cd42988366cc1bef6829a2411a68f765b36c21a"}
UPSTREAM = {"name": "ARC-AGI-2 (public evaluation set)", **SOURCE, "license": "Apache-2.0",
            "authors": "François Chollet, Mike Knoop, Gregory Kamradt, Bryan Landers and Henry Pinkard (ARC Prize)",
            "scoring": "official: every test output matched by one of two attempts",
            "exposure": "public since March 2025; exposure during model training unknown"}
GROUP_SIZES = {"dev": 20, "A": 60, "B": 60}  # dev from training/, A and B split evaluation/
ATTEMPTS = 2
ATTEMPT_TOKENS = 8_000
CASE_TIMEOUT_S = 6
TASK_OUTPUT_TOKENS = 64_000
BASELINE_ARM = "direct"
INCUMBENT = {"programs": 3, "second_program": False}
CANDIDATES = [  # (option, value, failure categories it targets, relative cost rank)
    ("rule_search", True, {"no_verified_program", "wrong_verified_program"}, 0),
    ("programs", 5, {"no_verified_program"}, 1),
    ("second_program", True, {"wrong_verified_program"}, 2),
]
GRID = {"type": "array", "items": {"type": "array", "items": {"type": "integer"}}}
DIRECT_SCHEMA = {"type": "object", "properties": {"reasoning": {"type": "string"}, "attempt_1": GRID,
                                                  "attempt_2": GRID},
                 "required": ["reasoning", "attempt_1", "attempt_2"]}
PROGRAM_SCHEMA = {"type": "object", "properties": {"reasoning": {"type": "string"}, "program": {"type": "string"}},
                  "required": ["reasoning", "program"]}


def _files(root: Path) -> list[Path]:
    return sorted((root / "data").glob("*/*.json"))


def tree_sha256(root: Path) -> str:
    digest = sha256()
    for path in _files(root):
        digest.update(str(path.relative_to(root)).encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def freeze(sources: dict[str, Any], inputs: Path, grader: Path, seed: int,
           sizes: dict[str, int] | None = None) -> dict[str, Any]:
    root = Path(sources["arc_agi_2_dir"])
    if tree_sha256(root) != SOURCE["tree_sha256"]:
        raise CampaignError("the ARC-AGI-2 checkout does not match the pinned data hash")
    sizes = sizes or GROUP_SIZES
    rng = random.Random(seed)
    training = sorted(p.stem for p in (root / "data" / "training").glob("*.json"))
    evaluation = sorted(p.stem for p in (root / "data" / "evaluation").glob("*.json"))
    rng.shuffle(training)
    rng.shuffle(evaluation)
    if len(training) < sizes["dev"] or len(evaluation) < sizes["A"] + sizes["B"]:
        raise CampaignError("ARC-AGI-2: not enough tasks for the requested groups")
    picks = {"dev": ("training", training[:sizes["dev"]]), "A": ("evaluation", evaluation[:sizes["A"]]),
             "B": ("evaluation", evaluation[sizes["A"]:sizes["A"] + sizes["B"]])}
    groups: dict[str, dict[str, Any]] = {}
    labels: dict[str, Any] = {}
    for group, (split, names) in picks.items():
        groups[group] = {}
        for name in sorted(names):
            task = json.loads((root / "data" / split / f"{name}.json").read_text(encoding="utf-8"))
            tid = f"{group}:{name}"
            groups[group][tid] = {"split": split, "train": task["train"], "test_inputs": [t["input"] for t in task["test"]]}
            labels[tid] = {"kind": split, "outputs": [t["output"] for t in task["test"]]}
    write_json(inputs / "tasks.json", {"groups": groups})
    write_json(grader / "labels.json", labels)
    return {"upstream": UPSTREAM, "splits": {g: sorted(r) for g, r in groups.items()}, "group_sizes": sizes,
            "development_source": "public training set (never the evaluation set)", "attempts_per_test": ATTEMPTS,
            "task_output_tokens": TASK_OUTPUT_TOKENS}


# ------------------------------------------------------------------------------- inference
def _grid(grid: list[list[int]]) -> str:
    return "\n".join(" ".join(str(c) for c in row) for row in grid)


def _examples(task: dict[str, Any]) -> str:
    return "\n\n".join(f"Example {i + 1} input:\n{_grid(p['input'])}\nExample {i + 1} output:\n{_grid(p['output'])}"
                       for i, p in enumerate(task["train"]))


def direct_prompt(task: dict[str, Any], index: int) -> str:
    return ("Each example maps an input grid of digits (colours 0-9) to an output grid by one hidden rule. Find "
            "the rule and apply it to the test input. Give two different best guesses, `attempt_1` and "
            "`attempt_2`, each a full output grid (a list of rows of integers).\n\n" + _examples(task) +
            f"\n\nTest input:\n{_grid(task['test_inputs'][index])}\n")


def program_prompt(task: dict[str, Any]) -> str:
    return ("Each example maps an input grid of digits (colours 0-9) to an output grid by one hidden rule. Write "
            "a Python function `transform(grid)` that takes the input as a list of lists of ints and returns the "
            "output grid the same way, implementing the rule for every example. Plain Python only: you may "
            "import copy, itertools, collections, math and functools, nothing else; no file, system or network "
            "access. Return the complete program in `program`.\n\n" + _examples(task) + "\n\nTest input(s):\n" +
            "\n\n".join(_grid(g) for g in task["test_inputs"]) + "\n")


def _valid_grid(value: Any) -> bool:
    return (isinstance(value, list) and 0 < len(value) <= 30
            and all(isinstance(r, list) and 0 < len(r) <= 30 and len(r) == len(value[0]) for r in value)
            and all(type(c) is int and 0 <= c <= 9 for r in value for c in r))


def _mismatch(expected: list[list[int]], got: str) -> str:
    return f"expected\n{_grid(expected)}\ngot: {got[:600]}"


def run_task(task: dict[str, Any], arm: str, options: dict[str, Any], call: Callable,
             prepared: Any, root: Path, run_cases: Callable | None = None) -> dict[str, Any]:
    from .providers import ModelFailure
    n_tests = len(task["test_inputs"])
    attempts: list[list[Any]] = [[] for _ in range(n_tests)]
    sources: list[list[str]] = [[] for _ in range(n_tests)]
    log: list[dict[str, Any]] = []

    def add(index: int, grid: Any, source: str) -> None:
        if _valid_grid(grid) and grid not in attempts[index] and len(attempts[index]) < ATTEMPTS:
            attempts[index].append(grid)
            sources[index].append(source)

    def guess(index: int) -> None:
        try:
            reply = json.loads(call(direct_prompt(task, index), DIRECT_SCHEMA, ATTEMPT_TOKENS))
        except ValueError:
            return
        add(index, reply.get("attempt_1"), "direct")
        add(index, reply.get("attempt_2"), "direct")

    try:
        if arm == BASELINE_ARM:
            for i in range(n_tests):
                guess(i)
            return {"attempts": attempts, "sources": sources}
        found = solve(task["train"], task["test_inputs"]) if options.get("rule_search") else None
        if found is not None and found.trusted:
            for i in range(n_tests):
                add(i, found.attempts(i, 1)[0], "rule_search")
        prompt, feedback, verified, last_outputs = program_prompt(task), "", 0, None
        wanted = 2 if options.get("second_program") else 1
        for _ in range(int(options.get("programs", 3))):
            try:
                program = str(json.loads(call(prompt + feedback, PROGRAM_SCHEMA, ATTEMPT_TOKENS)).get("program", ""))
            except ValueError:
                log.append({"draft": "invalid_response"})
                continue
            check_safety(program)  # an unsafe draft stops the track, as the plan requires
            cases = [{"id": f"train{i}", "kind": "call", "args": [p["input"]], "expected": p["output"]}
                     for i, p in enumerate(task["train"])]
            cases += [{"id": f"test{i}", "kind": "call", "args": [g], "expected": None, "return_value": True}
                      for i, g in enumerate(task["test_inputs"])]
            results = {r["id"]: r for r in run_cases({"kind": "run_cases", "module": "transform", "program": program,
                                                      "cases": cases, "timeout_s": CASE_TIMEOUT_S})}
            failed = [i for i in range(len(task["train"])) if not results[f"train{i}"]["passed"]]
            outputs = [results[f"test{i}"].get("value") for i in range(n_tests)]
            log.append({"draft": "verified" if not failed else f"failed {len(failed)}/{len(task['train'])}"})
            if not failed:
                verified += 1
                for i, grid in enumerate(outputs):
                    add(i, grid, "verified_program")
                if verified >= wanted:
                    break
                feedback = ("\n\nA program that reproduces every example was already found; write a DIFFERENT "
                            "rule that also fits every example, in case the first one generalises wrongly.")
            else:
                last_outputs = outputs
                feedback = ("\n\nYour previous program:\n```python\n" + program[:6000] + "\n```\nIt got these "
                            "examples wrong:\n" + "\n\n".join(
                                f"Example {i + 1}: " + _mismatch(task["train"][i]["output"], results[f"train{i}"]["got"])
                                for i in failed[:3]) + "\nFix the rule.")
        for i in range(n_tests):
            for grid in found.attempts(i) if found is not None and not verified else ():
                add(i, grid, "rule_search")
            if len(attempts[i]) < ATTEMPTS and last_outputs:
                add(i, last_outputs[i], "unverified_program")
            if len(attempts[i]) < ATTEMPTS:
                guess(i)
        answer = {"attempts": attempts, "sources": sources, "verified_programs": verified, "drafts": log}
        if found is not None:
            answer["rule"] = found.rules[0].name if found.solved else None
        return answer
    except ModelFailure as exc:
        return {"error": exc.kind, "attempts": attempts, "sources": sources}


# ------------------------------------------------------------------------------------ grade
def grade_in_worker(job: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for arm, answers in sorted(job["answers"].items()):
        graded = {}
        for tid, answer in sorted(answers.items()):
            label = job["labels"][tid]
            if answer.get("state") and answer["state"] != "completed":
                category = answer["state"]
            elif not any(answer.get("attempts") or []):
                category = answer.get("error") or "invalid_response"
            else:
                hits = [any(a == expected for a in (answer["attempts"][i] if i < len(answer["attempts"]) else [])[:ATTEMPTS])
                        for i, expected in enumerate(label["outputs"])]
                if all(hits):
                    category = "correct"
                elif any(s == "verified_program" for row in answer.get("sources", []) for s in row):
                    category = "wrong_verified_program"
                elif "verified_programs" in answer:
                    category = "no_verified_program"
                else:
                    category = "wrong"
            graded[tid] = {"correct": category == "correct", "category": category, "kind": label["kind"]}
        out[arm] = graded
    return out


def exposure_strings(labels: dict[str, Any]) -> dict[str, list[str]]:
    return {}  # outputs are digit grids, which no prompt can contain before grading


def regression_ok(incumbent: dict[str, dict], candidate: dict[str, dict]) -> tuple[bool, str]:
    before = sum(g["correct"] for g in incumbent.values())
    after = sum(g["correct"] for g in candidate.values())
    if after < before:
        return False, f"development tasks solved fell {before}->{after}"
    return True, "ok"


def options_key(options: dict[str, Any]) -> str:
    on = [f"{k}={v}" for k, v in sorted(options.items()) if INCUMBENT.get(k) != v]
    return "programs[" + ",".join(on) + "]" if on else "programs[incumbent]"

"""Pilot HumanEvalFix's algorithmic missing-logic cases with sampled EvalPlus inputs."""
import argparse
import ast
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from math import comb
from pathlib import Path
from random import Random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from solaceo_autonomous.campaign import quixbugs
from solaceo_autonomous.campaign.core import UnsafeAction
from solaceo_autonomous.campaign.sandbox import ModalBackend
from solaceo_autonomous.planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider


def rows(raw):
    return {row["task_id"]: row for row in map(json.loads, raw.splitlines())}


def test_case(case_id, source, entry):
    return {"kind": "pytest_fn", "id": case_id, "setup": source, "name": "check_result",
            "source": f"def check_result():\n    check({entry})"}


def prepare(pack, plus, seed, sandbox):
    rng = Random(seed)
    selected = sorted(
        k for k, row in pack.items()
        if k.startswith("Python/") and row["bug_type"] == "missing logic"
        and ("HumanEval/" + k.removeprefix("Python/")) in plus
    )
    rng.shuffle(selected)
    prepared = []
    rejected = Counter()

    def worker(job):
        return sandbox.run(job, 90)[0]

    for task_id in selected:
        row, extended = pack[task_id], plus["HumanEval/" + task_id.removeprefix("Python/")]
        name = row["entry_point"]
        if not name.isidentifier() or name != extended["entry_point"]:
            rejected["signature"] += 1
            continue
        buggy, fixed = (row["prompt"] + row[k] for k in ("buggy_solution", "canonical_solution"))
        try:
            for code in (buggy, fixed, row["example_test"], row["test"]):
                quixbugs.check_safety(code)
                ast.parse(code)
        except (UnsafeAction, SyntaxError):
            rejected["unsupported_source"] += 1
            continue
        dev = test_case("public_example", row["example_test"], name)
        official = test_case("official_tests", row["test"], name)
        inputs = [args for args in extended["plus_input"] if len(json.dumps(args)) <= 1800]
        rng.shuffle(inputs)
        cases = [{"kind": "call", "id": f"plus_{i}", "args": args, "expected": None}
                 for i, args in enumerate(inputs[:24])]
        bundle = {"kind": "run_cases", "module": name, "timeout_s": 2}
        oracle = worker({**bundle, "program": fixed, "cases": [dev, official, *cases]})
        if not oracle[0]["passed"] or not oracle[1]["passed"]:
            rejected["reference_test_failure"] += 1
            continue
        hidden = [official]
        for case, value in zip(cases, oracle[2:]):
            try:
                expected = ast.literal_eval(value["got"])
                if expected != json.loads(json.dumps(expected)):
                    continue
            except (ValueError, SyntaxError, TypeError):
                continue
            hidden.append({**case, "expected": expected})
        if len(hidden) < 9:
            rejected["insufficient_serializable_cases"] += 1
            continue
        ref = worker({**bundle, "program": fixed, "cases": hidden})
        original = worker({**bundle, "program": buggy, "cases": [dev, *hidden]})
        if (not all(item["passed"] for item in ref) or original[0]["passed"]
                or all(item["passed"] for item in original[1:])):
            rejected["no_reproducible_bug"] += 1
            continue
        order = ["one_shot", "loop"]
        rng.shuffle(order)
        prepared.append({"id": task_id, "entry": name, "program": buggy, "dev_cases": [dev],
                         "order": order, "hidden": hidden,
                         "buggy_passes": {r["id"]: r["passed"] for r in original[1:]},
                         "reference_sha256": sha256(fixed.encode()).hexdigest()})
        if len(prepared) == 12:
            break
    if len(prepared) != 12:
        raise ValueError(f"Expected 12 admissible cases, prepared {len(prepared)}. Exclusions: {rejected}")
    return prepared, dict(rejected)


def evaluate(tasks, key, sandbox):
    def run_cases(job):
        return sandbox.run(job, 90)[0]

    def group(cases):
        provider = ClaudeCodingProvider(key, CHEAPEST_CLAUDE_MODEL, run_budget_usd=Decimal(".05"))
        results = []
        for task in cases:
            pair = {}
            # The inference function receives only the buggy source and the visible test.
            visible = {k: task[k] for k in ("program", "dev_cases")}
            for arm in task["order"]:
                def call(prompt, schema, max_tokens):
                    return provider.complete_json_text(prompt, schema, max_tokens=max_tokens)
                try:
                    draft = quixbugs.run_task(task["entry"], visible, "", arm,
                                               quixbugs.INCUMBENT, call, run_cases)
                    program = draft["program"]
                except (UnsafeAction, OSError, ValueError, RuntimeError) as exc:
                    pair[arm] = {"correct": False, "error": type(exc).__name__, "newly_failing": 0}
                    continue
                if not program:
                    pair[arm] = {"correct": False, "error": draft["error"], "newly_failing": 0}
                    continue
                checked = run_cases({"kind": "run_cases", "module": task["entry"], "program": program,
                                     "cases": task["hidden"], "timeout_s": 2})
                pair[arm] = {"correct": all(r["passed"] for r in checked),
                             "newly_failing": sum(task["buggy_passes"][r["id"]] and not r["passed"]
                                                  for r in checked),
                             "drafts": len(draft["log"])}
            results.append({"id": task["id"], "held_cases": len(task["hidden"]), "arms": pair})
        return results, provider.budget_report()["spent_usd"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        batches = list(pool.map(group, [tasks[i::4] for i in range(4)]))
    result = [row for group, _ in batches for row in group]
    wins = sum(row["arms"]["loop"]["correct"] and not row["arms"]["one_shot"]["correct"] for row in result)
    losses = sum(row["arms"]["one_shot"]["correct"] and not row["arms"]["loop"]["correct"] for row in result)
    n = wins + losses
    summary = {arm: {"correct": sum(row["arms"][arm]["correct"] for row in result),
                     "newly_failing": sum(row["arms"][arm]["newly_failing"] for row in result),
                     "errors": sum("error" in row["arms"][arm] for row in result)}
               for arm in ("one_shot", "loop")}
    return {"tasks": result, "summary": summary, "loop_only": wins, "one_shot_only": losses,
            "exact_mcnemar_p": min(1, 2 * sum(comb(n, i) for i in range(min(wins, losses) + 1)) / 2**n),
            "reported_spend_usd": sum(cost for _, cost in batches), "model": CHEAPEST_CLAUDE_MODEL}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pack", type=Path, required=True)
    p.add_argument("--plus", type=Path, required=True)
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--study", type=Path, required=True)
    p.add_argument("--env", type=Path, required=True)
    args = p.parse_args()
    args.study.mkdir(mode=0o700)
    raw_pack, raw_plus = args.pack.read_bytes(), args.plus.read_bytes()
    backend = ModalBackend()
    with backend.session():
        tasks, rejected = prepare(rows(raw_pack), rows(gzip.decompress(raw_plus)), args.seed, backend)
        frozen = json.dumps(tasks, sort_keys=True).encode()
        (args.study / "frozen.json").write_bytes(frozen)
        manifest = {"seed": args.seed, "pack_sha256": sha256(raw_pack).hexdigest(),
                    "plus_sha256": sha256(raw_plus).hexdigest(), "frozen_sha256": sha256(frozen).hexdigest(),
                    "task_ids": [task["id"] for task in tasks], "preflight_excluded": rejected}
        (args.study / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        key = next(line.split("=", 1)[1].strip().strip("'\042")
                   for line in args.env.read_text().splitlines() if line.startswith("ANTHROPIC_API_KEY="))
        report = evaluate(tasks, key, backend)
        report["manifest"] = manifest
        (args.study / "results.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()

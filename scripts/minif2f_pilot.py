"""Freeze a miniF2F test sample and collect one proof proposal per theorem."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from solaceo_autonomous.planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider

SCHEMA = {"type": "object", "properties": {"proof": {"type": "string"}},
          "required": ["proof"], "additionalProperties": False}


def freeze(source, seed):
    catalog = re.findall(r"^(theorem\s+(\w+)\b.*?)\s*:= by\s*\n\s*sorry\b",
                         source.decode(), re.M | re.S)
    valid = [(statement, name) for statement, name in catalog
             if "\ntheorem " not in statement and "\nsorry" not in statement]
    if len(valid) < 12:
        raise ValueError("Cannot identify 12 untouched declarations")
    sample = Random(seed).sample(valid, 12)
    return {"seed": seed, "source_sha256": sha256(source).hexdigest(), "population": len(valid),
            "tasks": [{"id": name, "name": name, "statement": statement} for statement, name in sample]}


def collect(study, env):
    key = next(line.split("=", 1)[1].strip().strip("'\042") for line in env.read_text().splitlines()
               if line.startswith("ANTHROPIC_API_KEY="))

    def worker(tasks):
        provider = ClaudeCodingProvider(key, CHEAPEST_CLAUDE_MODEL, run_budget_usd=Decimal(".04"))
        answers = []
        for task in tasks:
            prompt = ("Prove this Lean 4 theorem in Mathlib 4.27. Return only the tactic "
                      "body after 'by' in the proof field. Do not change the statement. "
                      "No sorry, admit, declarations, or metaprogramming.\n" + task["statement"])
            try:
                proof = json.loads(provider.complete_json_text(prompt, SCHEMA, max_tokens=4000))["proof"]
                error = None
            except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
                proof, error = "", "output_limit" if "output limit" in str(exc) else type(exc).__name__
            answers.append({**task, "proof": proof, "error": error})
        return answers, provider.budget_report()["spent_usd"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        groups = list(pool.map(worker, [study["tasks"][i::4] for i in range(4)]))
    smoke = {"id": "verifier-smoke", "name": "smoke_answer",
             "statement": "theorem smoke_answer : (2 : ℕ) + 2 = 4", "proof": "norm_num"}
    return {"tasks": [smoke, *(answer for group, _ in groups for answer in group)],
            "model": CHEAPEST_CLAUDE_MODEL, "spend_usd": sum(cost for _, cost in groups)}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "collect"))
    parser.add_argument("input", type=Path)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--env", type=Path)
    args = parser.parse_args()
    if args.action == "freeze":
        result = freeze(args.input.read_bytes(), args.seed)
    else:
        result = collect(json.loads(args.input.read_text()), args.env)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

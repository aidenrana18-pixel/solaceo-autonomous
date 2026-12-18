"""miniF2F study: does Lean error feedback beat blind resampling at an equal attempt budget?

Every theorem gets one shared first attempt (the ``direct`` arm). When it fails, two arms each get up
to two more attempts: ``blind`` resamples the original prompt; ``feedback`` shows the previous proof
and Lean's errors. Arms stop at their first verified proof. Output cap 16,000 tokens per call.

    python scripts/minif2f_feedback.py freeze Test.lean --seed N --exclude seen.json > study.json
    python scripts/minif2f_feedback.py run study.json --env assistant/.env --out results.json
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from hashlib import sha256
import json
from math import comb
from pathlib import Path
from random import Random
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "modal"))

from solaceo_autonomous.planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider  # noqa: E402

SCHEMA = {"type": "object", "properties": {"proof": {"type": "string"}},
          "required": ["proof"], "additionalProperties": False}
MAX_TOKENS = 16_000
RETRIES = 2
PER_THEOREM_BUDGET = Decimal("0.08")  # 5 calls x 16k reserved output tokens fits; 24 theorems < $2
BASE = ("Prove this Lean 4 theorem in Mathlib 4.27. Return only the tactic body after 'by' in the "
        "proof field. Do not change the statement. No sorry, admit, declarations, or "
        "metaprogramming.\n")


def freeze(source: bytes, seed: int, exclude: set[str], n: int) -> dict:
    catalog = re.findall(r"^(theorem\s+(\w+)\b.*?)\s*:= by\s*\n\s*sorry\b", source.decode(), re.M | re.S)
    valid = [(s, name) for s, name in catalog
             if "\ntheorem " not in s and "\nsorry" not in s and name not in exclude]
    sample = Random(seed).sample(valid, n)
    return {"seed": seed, "source_sha256": sha256(source).hexdigest(), "population": len(valid),
            "excluded": sorted(exclude), "max_tokens": MAX_TOKENS, "retries": RETRIES,
            "tasks": [{"id": name, "statement": s} for s, name in sample]}


def run(study: dict, key: str) -> dict:
    import minif2f_feedback_grade as grader

    def attempt(provider, prompt):
        try:
            return json.loads(provider.complete_json_text(prompt, SCHEMA, max_tokens=MAX_TOKENS))["proof"], None
        except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
            return "", "truncated" if "output limit" in str(exc) else type(exc).__name__

    def lean(task, proof):
        return grader.check.remote(task["statement"], task["id"], proof)

    def theorem(task):
        provider = ClaudeCodingProvider(key, CHEAPEST_CLAUDE_MODEL, run_budget_usd=PER_THEOREM_BUDGET)
        prompt = BASE + task["statement"]
        log = []

        def record(arm, proof, error):
            verdict = lean(task, proof) if proof else {"verdict": "empty",
                                                         "feedback": "No proof was returned"
                                                         + (" (the output limit was reached)." if error == "truncated" else ".")}
            log.append({"arm": arm, "error": error, "verdict": verdict["verdict"], "proof": proof,
                        "feedback": verdict["feedback"][:1500]})
            return proof, verdict

        proof, verdict = record("first", *attempt(provider, prompt))
        arms = {"direct": verdict["verdict"] == "verified"}
        arms["blind"] = arms["feedback"] = arms["direct"]
        if not arms["direct"]:
            for _ in range(RETRIES):
                _, v = record("blind", *attempt(provider, prompt))
                if v["verdict"] == "verified":
                    arms["blind"] = True
                    break
            last_proof, last = proof, verdict
            for _ in range(RETRIES):
                shown = last_proof if last_proof else "(none)"
                fb_prompt = (prompt + "\n\nYour previous attempt was:\n" + shown[:6000]
                             + "\n\nIt failed. " + last["feedback"][:3000]
                             + "\nReturn a corrected tactic body.")
                last_proof, last = record("feedback", *attempt(provider, fb_prompt))
                if last["verdict"] == "verified":
                    arms["feedback"] = True
                    break
        return {"id": task["id"], "arms": arms, "attempts": log,
                "spend_usd": provider.budget_report()["spent_usd"]}

    with grader.app.run():
        smoke = grader.check.remote("theorem smoke_answer : (2 : ℕ) + 2 = 4", "smoke_answer", "norm_num")
        if smoke["verdict"] != "verified":
            raise RuntimeError(f"Lean smoke check failed: {smoke}")
        with ThreadPoolExecutor(max_workers=8) as pool:
            rows = list(pool.map(theorem, study["tasks"]))

    def discordant(a, b):
        wins = sum(r["arms"][a] and not r["arms"][b] for r in rows)
        losses = sum(r["arms"][b] and not r["arms"][a] for r in rows)
        n = wins + losses
        p = min(1, 2 * sum(comb(n, i) for i in range(min(wins, losses) + 1)) / 2 ** n) if n else 1
        return {"a_only": wins, "b_only": losses, "exact_mcnemar_p": p}

    attempts = [a for r in rows for a in r["attempts"]]
    return {
        "model": CHEAPEST_CLAUDE_MODEL, "n": len(rows),
        "verified": {arm: sum(r["arms"][arm] for r in rows) for arm in ("direct", "blind", "feedback")},
        "feedback_vs_blind": discordant("feedback", "blind"),
        "truncations": {arm: sum(a["error"] == "truncated" for a in attempts if a["arm"] == arm)
                        for arm in ("first", "blind", "feedback")},
        "calls": {arm: sum(a["arm"] == arm for a in attempts) for arm in ("first", "blind", "feedback")},
        "spend_usd": round(sum(r["spend_usd"] for r in rows), 6),
        "tasks": rows,
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "run"))
    parser.add_argument("input", type=Path)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--n", type=int, default=24)
    parser.add_argument("--exclude", type=Path)
    parser.add_argument("--env", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.action == "freeze":
        seen = {t["id"] for t in json.loads(args.exclude.read_text())["tasks"]} if args.exclude else set()
        print(json.dumps(freeze(args.input.read_bytes(), args.seed, seen, args.n), indent=2, ensure_ascii=False))
        return
    key = next(line.split("=", 1)[1].strip().strip("'\042") for line in args.env.read_text().splitlines()
               if line.startswith("ANTHROPIC_API_KEY="))
    result = run(json.loads(args.input.read_text()), key)
    result["study_sha256"] = sha256(args.input.read_bytes()).hexdigest()
    with args.out.open("x") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
        f.write("\n")


if __name__ == "__main__":
    main()

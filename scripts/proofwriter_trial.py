"""Paired ProofWriter test of direct answers and grounded Horn-rule inference."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from hashlib import sha256
import json
from math import comb
from pathlib import Path
from random import Random
import re
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from solaceo_autonomous.general_capability_scorecard import score
from solaceo_autonomous.planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider

LABELS = ("true", "false", "unknown")
ARMS = ("direct", "solaceo")
FIELD = {"type": "string", "maxLength": 100}
BASE = {"type": "object", "properties": {"label": {"type": "string", "enum": LABELS}},
        "required": ["label"], "additionalProperties": False}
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


def freeze(archive, output, seed, per_label=6, exclude=()):
    rng = Random(seed)
    excluded = {case.split("/", 1)[0] for case in exclude}
    output.mkdir(mode=0o700)
    with zipfile.ZipFile(archive) as z:
        names = [name for name in z.namelist() if name.endswith("/OWA/depth-5/meta-test.jsonl")]
        if len(names) != 1:
            raise ValueError("Expected the official OWA depth-5 test file")
        raw = z.read(names[0])
    buckets = {label: [] for label in LABELS}
    for theory in map(json.loads, raw.splitlines()):
        for qid, q in sorted(theory["questions"].items()):
            label = str(q["answer"]).lower()
            if label not in buckets:
                raise ValueError("Unexpected answer label")
            if label != "unknown" and (type(q.get("QDep")) is not int or q["QDep"] < 3):
                continue
            buckets[label].append((str(theory["id"]), qid, theory["theory"], q["question"], q.get("QDep")))
    used, tasks, gold = set(), [], {}
    for label in LABELS:
        rng.shuffle(buckets[label])
        chosen = 0
        for tid, qid, theory, question, depth in buckets[label]:
            if tid in used or tid in excluded:
                continue
            used.add(tid)
            case = f"{tid}/{qid}"
            order = list(ARMS)
            rng.shuffle(order)
            tasks.append({"id": case, "theory": theory, "question": question, "order": order})
            gold[case] = {"label": label, "depth": depth}
            chosen += 1
            if chosen == per_label:
                break
        if chosen != per_label:
            raise ValueError(f"Insufficient distinct theories for {label}")
    rng.shuffle(tasks)
    manifest = {"schema": "solaceo-capability-v1", "authorship": "independent",
                "author": "Oyvind Tafjord, Bhavana Dalvi and Peter Clark (AI2)",
                "exposure": "held_aside", "source": "ProofWriter V2020.12.3 OWA/depth-5/meta-test.jsonl",
                "source_sha256": sha256(raw).hexdigest(), "seed": seed, "per_label": per_label,
                "excluded_theories": len(excluded),
                "questions_sha256": digest(tasks), "labels_sha256": digest(gold),
                "tasks": [{"id": row["id"], "dimension": "reasoning"} for row in tasks]}
    for name, value in (("manifest", manifest), ("questions", tasks), ("labels", gold)):
        (output / f"{name}.json").write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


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


def infer(tasks, key, workers=4, budget_per_worker=".045", retry=False):
    def worker(cases):
        provider = ClaudeCodingProvider(key, CHEAPEST_CLAUDE_MODEL, run_budget_usd=Decimal(budget_per_worker))
        pairs = {}
        for row in cases:
            # No source IDs, annotations, labels, symbolic relations or proofs in prompts.
            prompt = ("Under open-world rules, true means derivable, false means the explicit "
                      "negation is derivable, and unknown means neither is derivable. "
                      "Use only the stated facts and implications.\n"
                      f"Theory: {row['theory']}\nStatement: {row['question']}")
            pair = {}
            for arm in row["order"]:
                try:
                    text = prompt + "\n" + (INSTRUCTIONS if arm == "solaceo" else "Return the answer label.")
                    output = provider.complete_json_text(text, CLAIM if arm == "solaceo" else BASE, max_tokens=5000)
                    value = json.loads(output)
                    if arm != "solaceo":
                        pair[arm] = {"label": value["label"]}
                        continue
                    try:
                        pair[arm] = {"label": classify(value)}
                    except ValueError as invalid:
                        if not retry:
                            raise
                        # One repair attempt: the solver's own complaint, never the answer.
                        output = provider.complete_json_text(
                            text + f"\nYour previous formalization was rejected by the solver: {invalid}. "
                            "Return a corrected formalization.", CLAIM, max_tokens=5000)
                        pair[arm] = {"label": classify(json.loads(output)), "repaired": True}
                except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
                    detail = str(exc)
                    pair[arm] = {"error": "output_limit" if "output limit" in detail else
                                 "rate_limit" if "HTTP 429" in detail else type(exc).__name__}
            pairs[row["id"]] = pair
        return pairs, provider.budget_report()["spent_usd"]

    with ThreadPoolExecutor(max_workers=workers) as pool:
        batches = list(pool.map(worker, [tasks[i::workers] for i in range(workers)]))
    return {"model": CHEAPEST_CLAUDE_MODEL, "questions_sha256": digest(tasks), "retry": retry,
            "answers": {k: v for pair, _ in batches for k, v in pair.items()},
            "spent_usd": sum(cost for _, cost in batches)}


def grade(manifest_bytes, labels, answers, expected_sha256):
    manifest = json.loads(manifest_bytes)
    if digest(labels) != manifest["labels_sha256"] or answers["questions_sha256"] != manifest["questions_sha256"]:
        raise ValueError("Frozen labels or questions differ")
    pairs = answers["answers"]
    if pairs.keys() != labels.keys() or any(set(pair) != set(ARMS) for pair in pairs.values()):
        raise ValueError("Paired model output does not cover the frozen manifest")
    tallies = {arm: {label: Counter() for label in LABELS} for arm in ARMS}
    failures = {arm: Counter() for arm in ARMS}
    results = {}
    for arm in ARMS:
        results[arm] = {}
        for case, gold in labels.items():
            response = pairs[case][arm]
            correct = response.get("label") == gold["label"]
            results[arm][case] = correct
            tallies[arm][gold["label"]]["correct" if correct else "wrong"] += 1
            if "error" in response:
                failures[arm][response["error"]] += 1
            if response.get("repaired"):
                failures[arm]["repaired_then_" + ("correct" if correct else "wrong")] += 1
    card = score(manifest_bytes, {"manifest_sha256": expected_sha256,
        "baseline": {"system": answers["model"] + " direct", "correct": results["direct"]},
        "candidate": {"system": "Solaceo Horn solver + " + answers["model"], "correct": results["solaceo"]}},
        expected_sha256=expected_sha256)
    reasoning = card["dimensions"]["reasoning"]
    wins, losses = reasoning["candidate_only"], reasoning["baseline_only"]
    n = wins + losses
    card.update(exact_mcnemar_p=min(1, 2 * sum(comb(n, j) for j in range(min(wins, losses) + 1)) / 2**n),
                by_label=tallies, response_errors=failures, model_spend_usd=answers["spent_usd"])
    return card


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "infer", "grade"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--env", type=Path)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--per-label", type=int, default=6)
    parser.add_argument("--exclude-manifest", type=Path, help="skip theories used in an earlier study")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--budget-per-worker", default=".045")
    parser.add_argument("--retry", action="store_true", help="one solver-feedback repair of an invalid formalization")
    args = parser.parse_args()
    directory = args.directory
    if args.action == "freeze":
        exclude = ([t["id"] for t in json.loads(args.exclude_manifest.read_text())["tasks"]]
                   if args.exclude_manifest else ())
        freeze(args.archive, directory, args.seed, args.per_label, exclude)
        return
    if args.action == "infer":
        key = next(line.split("=", 1)[1].strip().strip("'\042")
                   for line in args.env.read_text().splitlines() if line.startswith("ANTHROPIC_API_KEY="))
        value = infer(json.loads((directory / "questions.json").read_text()), key, args.workers,
                      args.budget_per_worker, args.retry)
    else:
        value = grade((directory / "manifest.json").read_bytes(), json.loads((directory / "labels.json").read_text()),
                      json.loads((directory / "answers.json").read_text()), args.expected_sha256)
    print(json.dumps(value, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

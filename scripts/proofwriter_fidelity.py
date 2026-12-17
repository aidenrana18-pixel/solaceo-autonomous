"""Measure whether Haiku's Horn translation matches ProofWriter's own structured theory.

freeze: draw one question per theory from the official OWA depth-5 test split, skipping every
        theory already used in an earlier trial. The structured reference stays outside Git.
infer:  one paid Haiku call per item (the Solaceo formalization arm only). Stores the claim.
grade:  offline. Compares each claim with the reference and reports faithfulness.
Prompts, claims and references stay out of Git; only aggregates are committed.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
from pathlib import Path
from random import Random
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import proofwriter_trial as pt  # noqa: E402
from solaceo_autonomous import translation_fidelity as tf  # noqa: E402
from solaceo_autonomous.planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider  # noqa: E402


def _dump(ref: dict) -> dict:
    return {"facts": sorted(map(list, ref["facts"])),
            "rules": sorted([sorted(map(list, body)), list(head)] for body, head in ref["rules"]),
            "query": list(ref["query"])}


def _load(raw: dict) -> dict:
    return {"facts": {tuple(a) for a in raw["facts"]},
            "rules": {(frozenset(tuple(a) for a in body), tuple(head)) for body, head in raw["rules"]},
            "query": tuple(raw["query"])}


def freeze(archive: Path, output: Path, seed: int, count: int, exclude: Path):
    excluded = {task["id"].split("/")[0] for task in json.loads(exclude.read_text())["tasks"]}
    rng = Random(seed)
    output.mkdir(mode=0o700)
    with zipfile.ZipFile(archive) as z:
        names = [n for n in z.namelist() if n.endswith("/OWA/depth-5/meta-test.jsonl")]
        if len(names) != 1:
            raise ValueError("Expected the official OWA depth-5 test file")
        raw = z.read(names[0])
    buckets = {label: [] for label in pt.LABELS}
    for theory in map(json.loads, raw.splitlines()):
        if str(theory["id"]) in excluded:
            continue
        for qid, q in sorted(theory["questions"].items()):
            label = str(q["answer"]).lower()
            if label != "unknown" and (type(q.get("QDep")) is not int or q["QDep"] < 3):
                continue
            buckets[label].append((theory, qid, q, label))
    tasks, gold = [], {}
    for label in pt.LABELS:
        rng.shuffle(buckets[label])
        seen, picked = set(), 0
        for theory, qid, q, _ in buckets[label]:
            tid = str(theory["id"])
            if tid in seen:
                continue
            seen.add(tid)
            case = f"{tid}/{qid}"
            tasks.append({"id": case, "theory": theory["theory"], "question": q["question"]})
            gold[case] = {"label": label, "reference": _dump(tf.reference(theory, q["representation"]))}
            picked += 1
            if picked == count // 3:
                break
        if picked != count // 3:
            raise ValueError(f"Insufficient distinct new theories for {label}")
    rng.shuffle(tasks)
    manifest = {"source": "ProofWriter V2020.12.3 OWA/depth-5/meta-test.jsonl", "seed": seed,
                "count": len(tasks), "excluded_theories": len(excluded),
                "questions_sha256": pt.digest(tasks), "gold_sha256": pt.digest(gold)}
    for name, value in (("manifest", manifest), ("questions", tasks), ("gold", gold)):
        (output / f"{name}.json").write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def infer(tasks: list[dict], key: str) -> dict:
    def worker(cases):
        provider = ClaudeCodingProvider(key, CHEAPEST_CLAUDE_MODEL, run_budget_usd=Decimal(".045"))
        out = {}
        for row in cases:
            prompt = ("Under open-world rules, true means derivable, false means the explicit "
                      "negation is derivable, and unknown means neither is derivable. "
                      "Use only the stated facts and implications.\n"
                      f"Theory: {row['theory']}\nStatement: {row['question']}\n" + pt.INSTRUCTIONS)
            try:
                claim = json.loads(provider.complete_json_text(prompt, pt.CLAIM, max_tokens=5000))
                try:
                    out[row["id"]] = {"claim": claim, "label": pt.classify(claim)}
                except ValueError as exc:
                    out[row["id"]] = {"claim": claim, "error": f"solver:{exc}"}
            except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
                detail = str(exc)
                out[row["id"]] = {"error": "output_limit" if "output limit" in detail else type(exc).__name__}
        return out, provider.budget_report()["spent_usd"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        batches = list(pool.map(worker, [tasks[i::4] for i in range(4)]))
    return {"model": CHEAPEST_CLAUDE_MODEL, "questions_sha256": pt.digest(tasks),
            "answers": {k: v for part, _ in batches for k, v in part.items()},
            "spent_usd": float(sum(cost for _, cost in batches))}


def grade(manifest: dict, gold: dict, answers: dict) -> dict:
    if pt.digest(gold) != manifest["gold_sha256"] or answers["questions_sha256"] != manifest["questions_sha256"]:
        raise ValueError("Frozen references or questions differ")
    if answers["answers"].keys() != gold.keys():
        raise ValueError("Answers do not cover the frozen sample")
    rows, wrong_but_accepted = [], 0
    for case, item in sorted(gold.items()):
        response = answers["answers"][case]
        row = tf.compare(response["claim"], _load(item["reference"])) if "claim" in response else {
            "parsed": False, "faithful": False}
        if "label" in response:
            row["answer_correct"] = response["label"] == item["label"]
            wrong_but_accepted += not row["answer_correct"]
        rows.append(row)
    summary = tf.summarise(rows)
    summary.update(solver_accepted_wrong_answer=wrong_but_accepted,
                   answered=sum("answer_correct" in r for r in rows),
                   model_spend_usd=answers["spent_usd"])
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "infer", "grade"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--count", type=int, default=60)
    parser.add_argument("--exclude", type=Path, help="Earlier manifest whose theories are skipped")
    parser.add_argument("--env", type=Path)
    args = parser.parse_args()
    directory = args.directory
    if args.action == "freeze":
        freeze(args.archive, directory, args.seed, args.count, args.exclude)
        return
    if args.action == "infer":
        key = next(line.split("=", 1)[1].strip().strip("'\042")
                   for line in args.env.read_text().splitlines() if line.startswith("ANTHROPIC_API_KEY="))
        value = infer(json.loads((directory / "questions.json").read_text()), key)
    else:
        value = grade(json.loads((directory / "manifest.json").read_text()),
                      json.loads((directory / "gold.json").read_text()),
                      json.loads((directory / "answers.json").read_text()))
    print(json.dumps(value, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

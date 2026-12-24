"""Score the story checker on published CLUTRR stories no earlier Solaceo work has used. No model calls.

    PYTHONPATH=src python scripts/eval_story_checker_fresh.py --stories FILE --chains FILE [--out FILE]

FILE is a published split (kendrivp/CLUTRR_v1_extracted, gen_train23_test2to10 test); --chains is the published
training file the family rules are learned from. For every story the checker is given two answers: the published
one, and a wrong one. The wrong one is what Solaceo's own rules say after ONE link of the published chain is
misread, which is how its real mistakes happen. Stories whose text contradicts their own label
(``kinship.label_conflicts``, which never sees an answer) are left out.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

from solaceo_autonomous import story_checker
from solaceo_autonomous.campaign import clutrr, kinship

SEED = 20261223


def load(path: Path) -> list[dict]:
    """Stories with a usable label: {story, people, label, chain}."""
    out = []
    for row in json.loads(path.read_text(encoding="utf-8")):
        people = [entry.split(":") for entry in row["genders"].split(",")]
        chain, pairs = ast.literal_eval(row["edge_types"]), ast.literal_eval(row["story_edges"])
        if len(chain) != len(pairs):
            continue
        edges = [(people[a][0], relation, people[b][0]) for (a, b), relation in zip(pairs, chain)]
        if not kinship.label_conflicts(row["story"], edges, dict(people)):
            out.append({"id": row["id"], "story": row["story"], "people": list(ast.literal_eval(row["query"])),
                        "label": row["target_text"], "chain": chain})
    return out


def misread(row: dict, rules: dict, rng: random.Random) -> str | None:
    """Solaceo's answer after one link of the chain is read as another relation; None if it is never wrong."""
    options = [(i, word) for i in range(len(row["chain"])) for word in clutrr.EDGE_VOCAB if word != row["chain"][i]]
    rng.shuffle(options)
    for i, word in options:
        reduced = clutrr.reduce_with_rules([*row["chain"][:i], word, *row["chain"][i + 1:]], rules, 1)
        if len(reduced) == 1 and reduced[0] != row["label"]:
            return reduced[0]
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stories", type=Path, required=True)
    parser.add_argument("--chains", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    rows, rng = load(args.stories), random.Random(SEED)
    rules = clutrr.consolidate(json.loads(args.chains.read_text(encoding="utf-8")))
    right, wrong, refused = Counter(), Counter(), Counter()
    for row in rows:
        verdict = story_checker.check(row["story"], row["people"], row["label"])
        right[verdict["check"]] += 1
        if verdict["check"] == "failed":
            in_law = any(a == f"{row['label']}-in-law" for a in verdict["answers"])
            refused["label_is_the_loose_word_for_an_in_law" if in_law else "other"] += 1
        if answer := misread(row, rules, rng):
            wrong[story_checker.check(row["story"], row["people"], answer)["check"]] += 1
    report = {"checker_sha256": hashlib.sha256(Path(story_checker.__file__).read_bytes()).hexdigest(),
              "stories_sha256": hashlib.sha256(args.stories.read_bytes()).hexdigest(), "stories": len(rows),
              "published_answer": dict(sorted(right.items())), "answer_after_one_misread_link": dict(sorted(wrong.items())),
              "published_answer_rejected_because": dict(refused)}
    if args.out:
        args.out.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()

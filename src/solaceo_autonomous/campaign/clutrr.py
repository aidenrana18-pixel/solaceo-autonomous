"""Phase 4 learning track (CLUTRR): persistent rule consolidation against the same system reset.

CLUTRR stories describe a family; the question names two people and asks how the second is related
to the first. The system works in two steps. The model reads the story and writes the ordered chain
of relations from the first person to the second (extraction). The chain is then collapsed into one
relation by composition rules.

* ``consolidated`` (Solaceo): composition rules were learned once from the published training
  and validation chains (k = 2 to 4), by reducing every split of every training chain until a rule
  for each pair of relations (including composed ones) is stored with its support count. At test
  time the rule table is frozen and the model is only used for extraction.
* ``reset`` (the same system with its memory cleared between tasks): the model also performs every
  composition itself, one call per step, with no memory of earlier tasks.

Held-aside tasks are the published test chains: ``long`` (k = 5 to 10, longer than anything learned)
and ``retention`` (k = 2 to 4, the earlier skills). Correct means the final relation matches the published
answer. Whether the extracted chain equals the published chain is recorded separately
(``chain_match``), as are extraction and composition failures, so a right answer from a shortened
chain is visible without being scored as a miscopy.
"""
from __future__ import annotations

import ast
import csv
import json
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path
from random import Random
from typing import Any

from .core import file_sha256, write_json

NAME = "clutrr"
PHASE = 4
DIMENSION = "learning"
KINDS = ("long", "retention")
GROUP_SIZES = {"long_per_k": {"dev": 10, "A": 25, "B": 25}, "retention_per_k": {"dev": 3, "A": 7, "B": 7}}
TASK_OUTPUT_TOKENS = 9_000
PREPARE_OUTPUT_TOKENS = 1_000
EXTRACT_TOKENS = 1_500  # campaign 2 used 300; 74% of its calls hit that cap before answering
COMPOSE_TOKENS = 300
BASELINE_ARM = "reset"
INCUMBENT = {"min_support": 1, "validate_extraction": False, "fallback": False}
CANDIDATES = [  # (option, value, failure categories it targets, relative cost rank)
    ("validate_extraction", True, {"wrong_extraction", "invalid_response"}, 2),
    ("min_support", 2, {"wrong_composition"}, 0),
    ("fallback", True, {"unknown_rule"}, 1),
]
EDGE_VOCAB = ["aunt", "brother", "daughter", "father", "granddaughter", "grandfather", "grandmother",
              "grandson", "husband", "mother", "sister", "son", "uncle", "wife"]
LABEL_VOCAB = sorted(set(EDGE_VOCAB) | {"nephew", "niece", "mother-in-law", "father-in-law", "son-in-law",
                                         "daughter-in-law"})
EXTRACT_SCHEMA = {"type": "object", "properties": {"chain": {"type": "array", "items": {
    "type": "string", "enum": EDGE_VOCAB}, "maxItems": 12}}, "required": ["chain"], "additionalProperties": False}
COMPOSE_SCHEMA = {"type": "object", "properties": {"relation": {"type": "string", "enum": LABEL_VOCAB}},
                  "required": ["relation"], "additionalProperties": False}
UPSTREAM = {"name": "CLUTRR", "url": "https://github.com/facebookresearch/clutrr",
            "data": "https://github.com/kliang5/CLUTRR_huggingface_dataset (gen_train234_test2to10)",
            "license": "CC BY-NC 4.0 (non-commercial research use)",
            "authors": "Koustuv Sinha, Shagun Sodhani, Jin Dong, Joelle Pineau and William L. Hamilton"}


def _chain(text: str) -> list[str]:
    return list(ast.literal_eval(text))


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


# ------------------------------------------------------------------------------------ freeze
def freeze(data_dir: Path, inputs: Path, grader: Path, seed: int, sizes: dict | None = None) -> dict[str, Any]:
    sizes = sizes or GROUP_SIZES
    rng = Random(f"{seed}:{NAME}")
    train = _read(data_dir / "train.csv") + _read(data_dir / "validation.csv")
    test = _read(data_dir / "test.csv")
    by_k: dict[int, list[dict[str, str]]] = defaultdict(list)
    for row in test:
        by_k[int(row["task_name"].split(".")[1])].append(row)
    tasks: dict[str, dict[str, Any]] = {g: {} for g in ("dev", "A", "B")}
    labels: dict[str, Any] = {}
    for k in sorted(by_k):
        rows = sorted(by_k[k], key=lambda r: r["id"])
        rng.shuffle(rows)
        kind = "long" if k >= 5 else "retention"
        per_group = sizes["long_per_k" if kind == "long" else "retention_per_k"]
        cursor = 0
        for group in ("dev", "A", "B"):
            for row in rows[cursor:cursor + per_group[group]]:
                tid = f"{group}:k{k}/{row['id'][:8]}"
                tasks[group][tid] = {"id": tid, "kind": kind, "story": row["story"],
                                     "people": list(ast.literal_eval(row["query"]))}
                labels[tid] = {"kind": kind, "k": k, "target": row["target_text"], "chain": _chain(row["edge_types"])}
            cursor += per_group[group]
            if cursor > len(rows):
                raise ValueError(f"not enough CLUTRR rows for k={k}")
    published = [[_chain(r["edge_types"]), r["target_text"]] for r in train]
    write_json(inputs / "tasks.json", {"groups": tasks, "relations": EDGE_VOCAB, "labels": LABEL_VOCAB})
    write_json(inputs / "train_chains.json", published)  # published training data: visible by design
    write_json(grader / "labels.json", labels)
    upstream = {**UPSTREAM, "revision": _git(data_dir.parent),
                "files": {n: file_sha256(data_dir / n) for n in ("train.csv", "validation.csv", "test.csv")}}
    return {"upstream": upstream, "splits": {g: sorted(t) for g, t in tasks.items()},
            "group_sizes": sizes, "task_output_tokens": TASK_OUTPUT_TOKENS,
            "selection": "published test file; per chain length k, rows ordered by id and shuffled with the seed, "
                         "dealt to dev, A, B; k>=5 is 'long', k<=4 is 'retention'; rules are learned only from "
                         "the published train and validation files",
            "training_rows": len(published)}


def _git(path: Path) -> str:
    import subprocess
    return subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


# ----------------------------------------------------------------------------- consolidation
def consolidate(rows: list[list]) -> dict[str, dict[str, int]]:
    """Learn pairwise composition rules (with support counts) from labelled chains, shortest first."""
    table: dict[tuple[str, str], Counter] = defaultdict(Counter)

    def best(a: str, b: str) -> str | None:
        counts = table.get((a, b))
        return counts.most_common(1)[0][0] if counts else None

    def reduce_span(chain: list[str]) -> str | None:
        chain = list(chain)
        while len(chain) > 1:
            for i in range(len(chain) - 1):
                merged = best(chain[i], chain[i + 1])
                if merged is not None:
                    chain[i:i + 2] = [merged]
                    break
            else:
                return None
        return chain[0]

    ordered = sorted(rows, key=lambda r: (len(r[0]), r[0], r[1]))
    for chain, target in ordered:
        if len(chain) == 2:
            table[(chain[0], chain[1])][target] += 1
            continue
        for split in range(1, len(chain)):
            left, right = reduce_span(chain[:split]), reduce_span(chain[split:])
            if left is not None and right is not None:
                table[(left, right)][target] += 1
    return {f"{a}|{b}": dict(sorted(c.items())) for (a, b), c in sorted(table.items())}


def reduce_with_rules(chain: list[str], rules: dict[str, dict[str, int]], min_support: int) -> list[str]:
    def best(a: str, b: str) -> str | None:
        counts = rules.get(f"{a}|{b}")
        if not counts:
            return None
        label, support = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0]
        return label if support >= min_support else None

    chain = list(chain)
    while len(chain) > 1:
        for i in range(len(chain) - 1):
            merged = best(chain[i], chain[i + 1])
            if merged is not None:
                chain[i:i + 2] = [merged]
                break
        else:
            break
    return chain


# --------------------------------------------------------------------------------- inference
def load_inputs(root: Path) -> list[list]:
    return json.loads((root / "inputs" / NAME / "train_chains.json").read_text(encoding="utf-8"))


def prepare_units(root: Path) -> list[str]:
    return ["memory"]


def prepare_key(arm: str, options: dict[str, Any]) -> str:
    return arm if arm == BASELINE_ARM else "consolidated"


def prepare(unit: str, arm: str, options: dict[str, Any], call: Callable, root: Path) -> dict[str, Any] | None:
    if arm == BASELINE_ARM:
        return None
    rules = consolidate(load_inputs(root))
    return {"rules": rules, "rule_count": len(rules), "training_rows": len(load_inputs(root))}


def extraction_prompt(task: dict[str, Any]) -> str:
    first, last = task["people"]
    return (f"Story: {task['story']}\n\nStarting at {first}, follow the family relations stated in the story to "
            f"reach {last}. List the relations in order: each item says how the next person is related to the "
            f"previous one (for example 'granddaughter' if the next person is the previous person's granddaughter). "
            f"Write one item per link between two people along the path; do not merge links. "
            f"Use only these words: {', '.join(EDGE_VOCAB)}.")


def compose_prompt(first: str, second: str) -> str:
    return (f"If B is A's {first}, and C is B's {second}, how is C related to A? "
            f"Answer with one word from: {', '.join(LABEL_VOCAB)}.")


def _extract(task: dict[str, Any], options: dict[str, Any], call: Callable) -> list[str] | None:
    def once() -> list[str] | None:
        try:
            chain = json.loads(call(extraction_prompt(task), EXTRACT_SCHEMA, EXTRACT_TOKENS))["chain"]
        except ValueError:
            return None
        return chain if chain and all(c in EDGE_VOCAB for c in chain) else None

    first = once()
    if not options.get("validate_extraction"):
        return first
    second = once()
    if first is not None and first == second:
        return first
    third = once()
    votes = Counter(tuple(c) for c in (first, second, third) if c is not None)
    return list(votes.most_common(1)[0][0]) if votes else None


def _compose_with_model(first: str, second: str, call: Callable) -> str | None:
    try:
        label = json.loads(call(compose_prompt(first, second), COMPOSE_SCHEMA, COMPOSE_TOKENS))["relation"]
    except ValueError:
        return None
    return label if label in LABEL_VOCAB else None


def run_task(task: dict[str, Any], arm: str, options: dict[str, Any], call: Callable,
             prepared: dict[str, Any] | None, root: Path) -> dict[str, Any]:
    from .providers import ModelFailure
    try:
        chain = _extract(task, options, call)
        if chain is None:
            return {"error": "invalid_response"}
        if arm == BASELINE_ARM:  # memory reset: the model composes every step itself
            current = chain[0]
            for relation in chain[1:]:
                current = _compose_with_model(current, relation, call)
                if current is None:
                    return {"error": "invalid_response", "chain": chain}
                current = current
            return {"chain": chain, "answer": current}
        memory = (prepared or {}).get("memory")
        if not memory:
            return {"error": "memory_missing", "chain": chain}
        reduced = reduce_with_rules(chain, memory["rules"], int(options.get("min_support", 1)))
        if len(reduced) > 1 and options.get("fallback"):
            current = reduced[0]
            for relation in reduced[1:]:
                current = _compose_with_model(current, relation, call)
                if current is None:
                    return {"error": "invalid_response", "chain": chain}
            reduced = [current]
        if len(reduced) > 1:
            return {"error": "unknown_rule", "chain": chain, "stuck_at": reduced}
        return {"chain": chain, "answer": reduced[0]}
    except ModelFailure as exc:
        return {"error": exc.kind}


# -------------------------------------------------------------------------------------- grade
def grade_in_worker(job: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for arm, answers in sorted(job["answers"].items()):
        graded = {}
        for task, answer in sorted(answers.items()):
            label = job["labels"][task]
            if answer.get("state") and answer["state"] != "completed":
                category = answer["state"]
            elif answer.get("error"):
                category = answer["error"]
            elif answer.get("answer") == label["target"]:
                category = "correct"
            elif answer.get("chain") != label["chain"]:
                category = "wrong_extraction"
            else:
                category = "wrong_composition"
            graded[task] = {"correct": category == "correct", "category": category, "kind": label["kind"],
                            "k": label["k"], "chain_match": answer.get("chain") == label["chain"]}
        out[arm] = graded
    return out


def exposure_strings(labels: dict[str, Any]) -> dict[str, list[str]]:
    return {}  # labels are single relation words that the story itself contains; the read guard isolates them


def regression_ok(incumbent: dict[str, dict], candidate: dict[str, dict]) -> tuple[bool, str]:
    for kind in KINDS:
        tasks = [t for t, g in incumbent.items() if g["kind"] == kind]
        before = sum(incumbent[t]["correct"] for t in tasks)
        after = sum(candidate[t]["correct"] for t in tasks)
        if after < before:
            return False, f"{kind} accuracy fell {before}->{after}"
    return True, "ok"


def options_key(options: dict[str, Any]) -> str:
    on = [f"{k}={v}" for k, v in sorted(options.items()) if INCUMBENT.get(k) != v]
    return "consolidated[" + ",".join(on) + "]" if on else "consolidated[incumbent]"

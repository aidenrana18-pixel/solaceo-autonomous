"""Phase 2 deduction track: fresh ProofWriter theories, direct answers vs the Horn-solver route.

The incumbent Solaceo arm is the frozen Phase 10 trial (scripts/proofwriter_trial.py, loaded by
path so its bytes are hashed into the manifest and never edited). Candidates are bounded options
layered on it. The grader separates three failure families so a correct calculation on
miscopied premises cannot pass as a proof:

* ``formalization_invalid`` / ``output_limit``: no usable formalization, so no proof ran;
* ``translation_failure``: the formalization was valid and the solver ran, but its premises do
  not match the theory (the answer disagrees with the label while the gold representation,
  run through the same solver, agrees);
* ``solver_failure``: the gold representation itself does not yield the gold label.
"""
from __future__ import annotations

import importlib.util
import json
import re
import zipfile
from collections.abc import Callable
from pathlib import Path
from random import Random
from typing import Any

from .core import digest, file_sha256, write_json

TRIAL_PATH = Path(__file__).resolve().parents[3] / "scripts" / "proofwriter_trial.py"
LABELS = ("true", "false", "unknown")
NAME = "proofwriter"
PHASE = 2
DIMENSION = "reasoning"
GROUP_SIZES = {"dev": 20, "A": 50, "B": 50}  # per label
TASK_OUTPUT_TOKENS = 10_000                  # matched per-task output-token cap, every arm
BASELINE_ARM = "direct"
INCUMBENT = {"retry_invalid": False, "coverage_check": False, "vocabulary": False, "dual": False}
# Bounded hypotheses: (option, failure categories it targets, relative cost rank).
CANDIDATES = [  # (option, value, failure categories it targets, relative cost rank)
    ("retry_invalid", True, {"formalization_invalid", "output_limit", "invalid_response"}, 1),
    ("vocabulary", True, {"translation_failure"}, 0),
    ("coverage_check", True, {"translation_failure", "formalization_invalid"}, 1),
    ("dual", True, {"translation_failure", "formalization_invalid"}, 2),
]
VOCABULARY_NOTE = (" Before writing atoms, fix one spelling for every entity and predicate (lowercase, "
                   "singular, no articles: 'the bald eagle' becomes bald_eagle) and reuse it exactly "
                   "in facts, rules and the query.")
RULE_SENTENCE = re.compile(r"^(if |all )|\b(people|things) are\b", re.IGNORECASE)


def load_trial():
    spec = importlib.util.spec_from_file_location("proofwriter_trial_frozen", TRIAL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


# ---------------------------------------------------------------- gold representation -> atoms
TOKEN = re.compile(r'"([^"]*)"|(\()|(\))|(->)')
VARIABLES = {"something", "someone", "it", "they"}


def _sexpr(text: str) -> Any:
    stack: list[list] = [[]]
    for quoted, open_, close, arrow in TOKEN.findall(text):
        if open_:
            stack.append([])
        elif close:
            done = stack.pop()
            stack[-1].append(done)
        elif arrow:
            stack[-1].append("->")
        else:
            stack[-1].append(("str", quoted))
    return stack[0][0]


def _name(text: str) -> str:
    words = [w for w in text.lower().split() if w not in {"the", "a", "an"}]
    return "?" if " ".join(words) in VARIABLES else "_".join(words)


def _atom(node: list) -> str:
    subject, relation, obj, polarity = (part[1] for part in node)
    sign = "-" if polarity in {"-", "~"} else ""  # "~" marks a negated rule condition
    if relation == "is":
        return f"{sign}{_name(obj)}({_name(subject)})"
    return f"{sign}{_name(relation)}({_name(subject)},{_name(obj)})"


def gold_formalization(theory: dict[str, Any], question: dict[str, Any]) -> dict[str, Any]:
    facts = [_atom(_sexpr(t["representation"])) for _, t in sorted(theory["triples"].items())]
    rules = []
    for _, rule in sorted(theory["rules"].items()):
        body, arrow, head = _sexpr(rule["representation"])
        assert arrow == "->"
        rules.append({"if": [_atom(part) for part in body], "then": _atom(head)})
    return {"facts": facts, "rules": rules, "query": _atom(_sexpr(question["representation"]))}


# ---------------------------------------------------------------------------------- freeze
def _bucketed(raw: bytes, exclude: set[str]) -> dict[str, list]:
    buckets: dict[str, list] = {label: [] for label in LABELS}
    for theory in map(json.loads, raw.splitlines()):
        if theory["id"] in exclude:
            continue
        for qid, q in sorted(theory["questions"].items()):
            label = str(q["answer"]).lower()
            if label != "unknown" and (type(q.get("QDep")) is not int or q["QDep"] < 3):
                continue
            buckets[label].append((theory, qid, q))
    return buckets


def freeze(archive: Path, inputs: Path, grader: Path, seed: int, excluded_theories: list[str],
           sizes: dict[str, int] | None = None) -> dict[str, Any]:
    """Draw dev from meta-dev and two disjoint held-aside groups from meta-test.

    One question per theory; True/False need annotated depth >= 3 (as in the original trial).
    The theories of the original 18-task trial are excluded entirely.
    """
    rng = Random(seed)
    sizes = sizes or GROUP_SIZES
    trial = load_trial()
    with zipfile.ZipFile(archive) as z:
        def member(split: str) -> bytes:
            names = [n for n in z.namelist() if n.endswith(f"/OWA/depth-5/meta-{split}.jsonl")]
            if len(names) != 1:
                raise ValueError(f"expected exactly one OWA depth-5 {split} file")
            return z.read(names[0])
        raw = {"dev": member("dev"), "test": member("test")}
    tasks: dict[str, list] = {}
    labels: dict[str, dict] = {}
    used: set[str] = set()
    exclude = set(excluded_theories)
    for group, source in (("dev", "dev"), ("A", "test"), ("B", "test")):
        buckets = _bucketed(raw[source], exclude)
        rows = []
        for label in LABELS:
            pool = sorted(buckets[label], key=lambda item: (item[0]["id"], item[1]))
            rng.shuffle(pool)
            chosen = 0
            for theory, qid, q in pool:
                if theory["id"] in used:
                    continue
                gold = gold_formalization(theory, q)
                if trial.classify(gold) != label:
                    continue  # the grader's own solver check must hold before a task is admitted
                used.add(theory["id"])
                case = f"{group}:{theory['id']}/{qid}"
                order = [BASELINE_ARM, "solaceo"]
                rng.shuffle(order)
                rows.append({"id": case, "theory": theory["theory"], "question": q["question"], "order": order})
                labels[case] = {"label": label, "depth": q.get("QDep"), "gold": gold,
                                "family": theory["id"].split("-")[0],
                                "forbidden": [q["representation"], str(q.get("proofs", ""))]}
                chosen += 1
                if chosen == sizes[group]:
                    break
            if chosen != sizes[group]:
                raise ValueError(f"insufficient theories for {group}/{label}")
        rng.shuffle(rows)
        tasks[group] = rows
    write_json(inputs / "tasks.json", tasks)
    write_json(grader / "labels.json", labels)
    families: dict[str, dict[str, int]] = {}
    for case, row in labels.items():
        g = case.split(":")[0]
        families.setdefault(g, {}).setdefault(row["family"], 0)
        families[g][row["family"]] += 1
    return {
        "upstream": {"name": "ProofWriter", "release": "V2020.12.3",
                     "url": "https://aristo-data-public.s3.amazonaws.com/proofwriter/proofwriter-dataset-V2020.12.3.zip",
                     "archive_sha256": file_sha256(archive),
                     "dev_sha256": __import__("hashlib").sha256(raw["dev"]).hexdigest(),
                     "test_sha256": __import__("hashlib").sha256(raw["test"]).hexdigest(),
                     "authors": "Oyvind Tafjord, Bhavana Dalvi and Peter Clark (AI2)"},
        "excluded_theories": sorted(exclude),
        "splits": {g: [row["id"] for row in rows] for g, rows in tasks.items()},
        "families": families,
        "selection": "one question per theory; balanced labels; True/False QDep>=3; theory admitted "
                     "only if its gold representation solves to the gold label",
        "incumbent_code_sha256": file_sha256(TRIAL_PATH),
        "task_output_tokens": TASK_OUTPUT_TOKENS, "group_sizes_per_label": sizes,
    }


# ------------------------------------------------------------------------------- inference
def _prompt(row: dict[str, Any]) -> str:
    # Same wording as the frozen trial: no source IDs, annotations, labels or proofs.
    return ("Under open-world rules, true means derivable, false means the explicit "
            "negation is derivable, and unknown means neither is derivable. "
            "Use only the stated facts and implications.\n"
            f"Theory: {row['theory']}\nStatement: {row['question']}")


def sentence_counts(theory: str) -> tuple[int, int]:
    sentences = [s.strip() for s in re.split(r"(?<=\.)\s+", theory.strip()) if s.strip()]
    rules = sum(bool(RULE_SENTENCE.search(s)) for s in sentences)
    return len(sentences) - rules, rules


Call = Callable[[str, dict, int], str]


def run_task(row: dict[str, Any], arm: str, options: dict[str, bool], call: Call) -> dict[str, Any]:
    """Return {'label'|'error', 'formalization', 'steps'}; model failures become graded errors."""
    from .providers import ModelFailure
    trial = load_trial()
    prompt = _prompt(row)
    if arm == BASELINE_ARM:
        try:
            value = json.loads(call(prompt + "\nReturn the answer label.", trial.BASE, TASK_OUTPUT_TOKENS))
            return {"label": value["label"] if value.get("label") in LABELS else None,
                    "error": None if value.get("label") in LABELS else "invalid_label", "steps": ["answer"]}
        except ModelFailure as exc:
            return {"label": None, "error": exc.kind, "steps": ["answer"]}
        except (ValueError, KeyError, TypeError):
            return {"label": None, "error": "invalid_response", "steps": ["answer"]}

    instructions = trial.INSTRUCTIONS + (VOCABULARY_NOTE if options.get("vocabulary") else "")
    first_tokens = 3500 if options.get("dual") else 5000
    steps: list[str] = []

    def formalize(extra: str, tokens: int) -> tuple[dict | None, str | None, str | None]:
        try:
            claim = json.loads(call(prompt + "\n" + instructions + extra, trial.CLAIM, tokens))
        except ModelFailure as exc:
            return None, None, exc.kind
        except (ValueError, TypeError):
            return None, None, "invalid_response"
        try:
            return claim, trial.classify(claim), None
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            return claim, None, "formalization_invalid:" + str(exc)[:80]

    claim, label, error = formalize("", first_tokens)
    steps.append("formalize")
    if options.get("dual"):
        claim2, label2, error2 = formalize("", first_tokens)
        steps.append("formalize_second")
        if error and not error2:
            claim, label, error = claim2, label2, None
        elif not error and not error2 and label != label2:
            size = lambda c: len(c["facts"]) + len(c["rules"])
            if size(claim2) > size(claim):
                claim, label = claim2, label2
            steps.append("dual_disagreed")
    retry_reason = None
    if error and options.get("retry_invalid"):
        retry_reason = f" Your previous formalization was rejected ({error.split(':', 1)[-1]}). Fix it."
    elif not error and options.get("coverage_check") and claim is not None:
        n_facts, n_rules = sentence_counts(row["theory"])
        if len(claim["facts"]) < n_facts or len(claim["rules"]) < n_rules:
            retry_reason = (f" Your previous formalization had {len(claim['facts'])} facts and "
                            f"{len(claim['rules'])} rules, but the theory states {n_facts} facts and "
                            f"{n_rules} rules. Transcribe every one.")
    if retry_reason:
        claim3, label3, error3 = formalize(retry_reason, 3000)
        steps.append("retry")
        if not error3:
            claim, label, error = claim3, label3, None
    return {"label": label, "error": None if label else (error or "no_label").split(":")[0],
            "formalization": claim, "steps": steps}


# ------------------------------------------------------------------------------------ grade
def grade_in_worker(job: dict[str, Any]) -> dict[str, Any]:
    """Runs inside the isolated worker. Labels and gold forms arrive only here."""
    trial = load_trial()
    assert trial.classify({"facts": ["wet(eli)"], "rules": [
        {"if": ["wet(?)"], "then": "-dry(?)"}, {"if": ["-dry(?)"], "then": "damp(?)"}],
        "query": "damp(eli)"}) == "true"
    assert trial.classify({"facts": ["-dry(eli)"], "rules": [], "query": "dry(eli)"}) == "false"
    assert trial.classify({"facts": ["wet(eli)"], "rules": [], "query": "dry(eli)"}) == "unknown"
    labels = job["labels"]
    out: dict[str, Any] = {}
    for arm, answers in sorted(job["answers"].items()):
        graded = {}
        for task, answer in sorted(answers.items()):
            gold = labels[task]
            solver_ok = trial.classify(gold["gold"]) == gold["label"]
            if answer.get("state") and answer["state"] != "completed":
                category = answer["state"]
            elif answer.get("label") == gold["label"]:
                category = "correct"
            elif answer.get("error"):
                category = answer["error"]
            elif not solver_ok:
                category = "solver_failure"
            elif arm == BASELINE_ARM:
                category = "wrong_answer"
            else:
                category = "translation_failure"
            graded[task] = {"correct": category == "correct", "category": category,
                            "solver_check": solver_ok, "label": gold["label"]}
        out[arm] = graded
    return out


def exposure_strings(labels: dict[str, Any]) -> dict[str, list[str]]:
    return {task: [s for s in row["forbidden"] if len(s) >= 12] for task, row in labels.items()}


def regression_ok(incumbent: dict[str, dict], candidate: dict[str, dict]) -> tuple[bool, str]:
    """No label class may lose accuracy, and the solver checks must all hold."""
    for label in LABELS:
        tasks = [t for t, g in incumbent.items() if g["label"] == label]
        before = sum(incumbent[t]["correct"] for t in tasks)
        after = sum(candidate[t]["correct"] for t in tasks)
        if after < before:
            return False, f"{label} accuracy fell {before}->{after}"
    if not all(g["solver_check"] for g in candidate.values()):
        return False, "solver check failed"
    return True, "ok"


def options_key(options: dict[str, bool]) -> str:
    on = [k for k, v in sorted(options.items()) if v]
    return "solaceo[" + ",".join(on) + "]" if on else "solaceo[incumbent]"


def manifest_digest(section: dict[str, Any]) -> str:
    return digest(section)

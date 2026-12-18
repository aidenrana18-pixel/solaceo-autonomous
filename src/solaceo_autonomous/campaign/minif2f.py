"""Phase 2 formal-mathematics track: miniF2F test theorems proved in Lean 4 + Mathlib.

The answer key is Lean itself: a proof counts only if the pinned Lean/Mathlib kernel accepts it
and it depends on no axiom beyond ``propext``, ``Classical.choice`` and ``Quot.sound``. Every
Lean run happens in a network-blocked worker that has the pinned miniF2F project built
(``scripts/modal/campaign_sandbox.py``, ``run_lean_job``); jobs say ``"needs": "lean"``.

The 36 theorems seen by the 18 December pilot and feedback study are excluded. Arms:

* ``direct``: one proof attempt (the baseline);
* the Solaceo arm: the first attempt, then up to ``retries`` more attempts, checked by Lean during
  the run and stopping at the first verified proof. Development options: try a deterministic
  tactic portfolio first (no model), and show Lean's errors to the retry instead of resampling.

Grading rechecks each arm's final proof with Lean from scratch; the candidate's own check is
never trusted.
"""
from __future__ import annotations

import json
import random
import re
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Any

from .core import CampaignError, write_json

NAME = "minif2f"
PHASE = 2
DIMENSION = "reasoning"
SOURCE = {"repo": "https://github.com/google-deepmind/miniF2F", "revision": "f0a20e14c1eeccd859d51bb4c2b3ee487889c303",
          "file": "MiniF2F/Test.lean",
          "sha256": "8e135204947654a6f5234ee3da830ea7b72337f33dc29229fd8be6c69ac1c0b7"}
SEEN_STUDIES = ("docs/reports/pilots-20261218/minif2f/study.json", "docs/reports/minif2f-feedback-20261218/study.json")
GROUP_SIZES = {"dev": 24, "A": 60, "B": 60}
PROOF_TOKENS = 16_000
MAX_RETRIES = 3
TASK_OUTPUT_TOKENS = PROOF_TOKENS * (1 + MAX_RETRIES)
BASELINE_ARM = "direct"
INCUMBENT = {"retries": 2, "feedback": False, "portfolio": False}
CANDIDATES = [  # (option, value, failure categories it targets, relative cost rank)
    ("portfolio", True, {"rejected", "no_proof", "timeout"}, 0),
    ("feedback", True, {"rejected"}, 1),
    ("retries", 3, {"rejected", "no_proof", "timeout"}, 2),
]
SCHEMA = {"type": "object", "properties": {"proof": {"type": "string"}}, "required": ["proof"],
          "additionalProperties": False}
PROMPT = ("Prove this Lean 4 theorem in Mathlib 4.27. Return only the tactic body after 'by' in the proof field. "
          "Do not change the statement. No sorry, admit, declarations, or metaprogramming.\n")
PORTFOLIO = ("first\n  | (norm_num <;> done)\n  | (omega <;> done)\n  | (ring <;> done)\n  | (linarith <;> done)\n"
             "  | (nlinarith <;> done)\n  | (simp_all <;> done)\n  | (positivity <;> done)")
FORBIDDEN = re.compile(
    r"\b(?:sorry|admit|sorryAx|run_tac|run_elab|unsafe|axiom|elab|macro|native_decide|"
    r"Lean|IO|import|theorem|def|set_option|include|export|namespace|section|attribute)\b|[#`]|/-|--")
AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
LEAN_PROJECT = "/opt/minif2f"
REPO = Path(__file__).resolve().parents[3]
UPSTREAM = {"name": "miniF2F (Lean 4)", **SOURCE, "license": "Apache-2.0 / MIT (upstream statements)",
            "authors": "Kunhao Zheng, Jesse Michael Han and Stanislas Polu; Lean 4 port by Google DeepMind",
            "exposure": "public since 2021; probably in model training data",
            "validator": {"name": "Lean 4 + Mathlib via lake", "revision": SOURCE["revision"]}}


def catalog(source: bytes) -> list[tuple[str, str]]:
    found = re.findall(r"^(theorem\s+(\w+)\b.*?)\s*:= by\s*\n\s*sorry\b", source.decode(), re.MULTILINE | re.DOTALL)
    return [(statement, name) for statement, name in found if "\ntheorem " not in statement and "\nsorry" not in statement]


def seen_before() -> set[str]:
    out = set()
    for rel in SEEN_STUDIES:
        out |= {t["id"] for t in json.loads((REPO / rel).read_text(encoding="utf-8"))["tasks"]}
    return out


def freeze(sources: dict[str, Any], inputs: Path, grader: Path, seed: int,
           sizes: dict[str, int] | None = None) -> dict[str, Any]:
    source = Path(sources["minif2f_test_lean"]).read_bytes()
    if sha256(source).hexdigest() != SOURCE["sha256"]:
        raise CampaignError("miniF2F Test.lean does not match the pinned hash")
    seen = seen_before()
    eligible = [(s, n) for s, n in catalog(source) if n not in seen]
    sizes = sizes or GROUP_SIZES
    need = sum(sizes.values())
    if len(eligible) < need:
        raise CampaignError(f"miniF2F: {len(eligible)} unseen theorems, {need} needed")
    sample = random.Random(seed).sample(eligible, need)
    groups: dict[str, dict[str, Any]] = {}
    labels: dict[str, Any] = {}
    start = 0
    for group, n in sizes.items():
        groups[group] = {}
        for statement, name in sorted(sample[start:start + n], key=lambda row: row[1]):
            tid = f"{group}:{name}"
            groups[group][tid] = {"name": name, "statement": statement}
            labels[tid] = {"name": name, "statement": statement, "kind": "formal_math"}
        start += n
    write_json(inputs / "tasks.json", {"groups": groups})
    write_json(grader / "labels.json", labels)
    return {"upstream": UPSTREAM, "splits": {g: sorted(rows) for g, rows in groups.items()},
            "eligible": len(eligible), "excluded_seen": sorted(seen), "group_sizes": sizes,
            "proof_tokens": PROOF_TOKENS, "task_output_tokens": TASK_OUTPUT_TOKENS}


# ---------------------------------------------------------------------------------- Lean check
def lean_check(statement: str, name: str, body: str, *, project: str = LEAN_PROJECT,
               runner: Callable[[list[str], str], tuple[int, str, str]] | None = None) -> dict[str, str]:
    """One kernel and axiom check; returns {"status": verified|rejected|timeout|axioms|no_proof, "errors"}."""
    import subprocess
    import tempfile
    if not body or not body.strip():
        return {"status": "no_proof", "errors": "No proof was returned."}
    if len(body) > 8192:
        return {"status": "rejected", "errors": "The proof is longer than 8192 characters."}
    bad = FORBIDDEN.search(body)
    if bad:
        return {"status": "rejected", "errors": f"The proof uses the forbidden token {bad.group(0)!r}; tactics only."}
    source = ("import MiniF2F.ProblemImports\nopen scoped Nat Real\nset_option autoImplicit false\n"
              "set_option maxHeartbeats 350000\n" f"{statement.replace(name, 'evaluation_claim', 1)} := by\n"
              + "".join("  " + line + "\n" for line in body.splitlines()) + "#print axioms evaluation_claim\n")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "Proof.lean"
        path.write_text(source, encoding="utf-8")
        if runner is None:
            def runner(cmd: list[str], cwd: str) -> tuple[int, str, str]:
                run = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=190, check=False)
                return run.returncode, run.stdout, run.stderr
        try:
            code, stdout, stderr = runner(["lake", "env", "lean", str(path)], project)
        except subprocess.TimeoutExpired:
            return {"status": "timeout", "errors": "Lean did not finish within 190 seconds."}
    text = (stdout + stderr).replace(str(path), "Proof.lean")
    if code:
        errors = [b for b in re.split(r"\n(?=Proof\.lean:\d+:\d+: )", text) if ": error" in b[:60]]
        first = 5 + statement.count("\n") + 1
        return {"status": "rejected", "errors": (f"Lean errors (your first tactic line is line {first} of Proof.lean):\n"
                                                 + "\n".join(errors))[:3000]}
    if "evaluation_claim' does not depend on any axioms" in stdout:
        return {"status": "verified", "errors": ""}
    match = re.search(r"'evaluation_claim' depends on axioms:\s*\[([^\]]*)\]", stdout)
    if match and {a.strip() for a in match[1].split(",")} <= AXIOMS:
        return {"status": "verified", "errors": ""}
    return {"status": "axioms", "errors": "The proof depends on a non-standard axiom."}


def check_job(items: list[dict[str, str]]) -> dict[str, Any]:
    return {"kind": "grade_track", "track": NAME, "needs": "lean", "mode": "check", "items": items}


# ---------------------------------------------------------------------------------- inference
def run_task(task: dict[str, Any], arm: str, options: dict[str, Any], call: Callable,
             run_checks: Callable[[dict], Any]) -> dict[str, Any]:
    from .providers import ModelFailure

    def attempt(prompt: str) -> tuple[str, str | None]:
        try:
            return json.loads(call(prompt, SCHEMA, PROOF_TOKENS)).get("proof") or "", None
        except ModelFailure as exc:
            return "", exc.kind
        except ValueError:
            return "", "invalid_response"

    def check(body: str) -> dict[str, str]:
        return run_checks(check_job([{"statement": task["statement"], "name": task["name"], "body": body}]))[0]

    prompt = PROMPT + task["statement"]
    if arm == BASELINE_ARM:
        proof, error = attempt(prompt)
        return {"proof": proof, "error_note": error, "log": [{"source": "model", "error": error}]}
    log = []
    if options.get("portfolio"):
        verdict = check(PORTFOLIO)
        log.append({"source": "portfolio", "status": verdict["status"]})
        if verdict["status"] == "verified":
            return {"proof": PORTFOLIO, "log": log}
    proof, error = attempt(prompt)
    verdict = check(proof)
    log.append({"source": "model", "error": error, "status": verdict["status"]})
    for _ in range(int(options.get("retries", 0))):
        if verdict["status"] == "verified":
            break
        retry = prompt
        if options.get("feedback"):
            retry += ("\n\nYour previous attempt was:\n" + (proof or "(none)")[:6000] + "\n\nIt failed. "
                      + verdict["errors"][:3000] + "\nReturn a corrected tactic body.")
        proof, error = attempt(retry)
        verdict = check(proof)
        log.append({"source": "model_retry", "error": error, "status": verdict["status"]})
    return {"proof": proof, "log": log}


# ------------------------------------------------------------------------------------- grade
def grade_in_worker(job: dict[str, Any], check: Callable[..., dict[str, str]] | None = None) -> Any:
    check = check or lean_check
    if job.get("mode") == "check":
        return [check(i["statement"], i["name"], i["body"]) for i in job["items"]]
    out = {}
    for arm, answers in sorted(job["answers"].items()):
        graded = {}
        for tid, answer in sorted(answers.items()):
            label = job["labels"][tid]
            if answer.get("state") and answer["state"] != "completed":
                category = answer["state"]
            else:
                category = check(label["statement"], label["name"], answer.get("proof") or "")["status"]
            category = "correct" if category == "verified" else category
            graded[tid] = {"correct": category == "correct", "category": category, "kind": label["kind"]}
        out[arm] = graded
    return out


def exposure_strings(labels: dict[str, Any]) -> dict[str, list[str]]:
    return {}  # the grader holds only the statements the candidate already sees; Lean is the key


def regression_ok(incumbent: dict[str, dict], candidate: dict[str, dict]) -> tuple[bool, str]:
    lost = sorted(t for t in incumbent if incumbent[t]["correct"] and not candidate[t]["correct"])
    before = sum(g["correct"] for g in incumbent.values())
    after = sum(g["correct"] for g in candidate.values())
    if after < before:
        return False, f"verified proofs fell {before}->{after} (lost {', '.join(lost[:5])})"
    return True, "ok"


def options_key(options: dict[str, Any]) -> str:
    on = [f"{k}={v}" for k, v in sorted(options.items()) if INCUMBENT.get(k) != v]
    return "lean[" + ",".join(on) + "]" if on else "lean[incumbent]"

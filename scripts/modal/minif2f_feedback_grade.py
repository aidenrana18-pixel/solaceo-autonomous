"""Lean checker for the miniF2F feedback study: returns a verdict and Lean's error text.

Same pinned image, forbidden-token filter and axiom rule as ``minif2f_grade.py``.
Runs in network-blocked CPU workers.
"""
from pathlib import Path
import json
import re
import subprocess
import sys
import tempfile

import modal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from minif2f_grade import AXIOMS, FORBIDDEN, image as _base  # noqa: E402

# The container needs the sibling module too; adding it last keeps the Lean build layers cached.
image = _base.add_local_python_source("minif2f_grade")

app = modal.App("solaceo-minif2f-feedback")


@app.function(image=image, cpu=2, memory=6144, timeout=300, block_network=True,
              restrict_modal_access=True, max_containers=8)
def check(statement: str, name: str, body: str) -> dict:
    if not body:
        return {"verdict": "empty", "feedback": "No proof was returned."}
    if len(body) > 8192:
        return {"verdict": "rejected", "feedback": "The proof is longer than 8192 characters."}
    bad = FORBIDDEN.search(body)
    if bad:
        return {"verdict": "rejected",
                "feedback": f"The proof uses the forbidden token {bad.group(0)!r}; tactics only."}
    source = (
        "import MiniF2F.ProblemImports\nopen scoped Nat Real\n"
        "set_option autoImplicit false\nset_option maxHeartbeats 350000\n"
        f"{statement.replace(name, 'evaluation_claim', 1)} := by\n"
        + "".join("  " + line + "\n" for line in body.splitlines())
        + "#print axioms evaluation_claim\n"
    )
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "Proof.lean"
        path.write_text(source)
        try:
            run = subprocess.run(["lake", "env", "lean", str(path)], cwd="/opt/minif2f",
                                 capture_output=True, text=True, timeout=190)
        except subprocess.TimeoutExpired:
            return {"verdict": "timeout", "feedback": "Lean did not finish within 190 seconds."}
    text = (run.stdout + run.stderr).replace(str(path), "Proof.lean")
    errors = [block for block in re.split(r"\n(?=Proof\.lean:\d+:\d+: )", text) if ": error" in block[:60]]
    if run.returncode:
        first = 5 + statement.count("\n") + 1  # 4 header lines, then the statement
        return {"verdict": "rejected",
                "feedback": (f"Lean errors (the statement starts at line 5 of Proof.lean; "
                             f"your first tactic line is line {first}):\n"
                             + "\n".join(errors)[:3000]) or text[-3000:]}
    if "evaluation_claim' does not depend on any axioms" in run.stdout:
        return {"verdict": "verified", "feedback": ""}
    match = re.search(r"'evaluation_claim' depends on axioms:\s*\[([^\]]*)\]", run.stdout)
    if match and {a.strip() for a in match[1].split(",")} <= AXIOMS:
        return {"verdict": "verified", "feedback": ""}
    return {"verdict": "axioms", "feedback": "The proof depends on a non-standard axiom."}


@app.local_entrypoint()
def smoke() -> None:
    print(json.dumps(check.remote("theorem smoke_answer : (2 : ℕ) + 2 = 4", "smoke_answer", "norm_num")))
    print(json.dumps(check.remote("theorem smoke_bad : (2 : ℕ) + 2 = 5", "smoke_bad", "norm_num")))

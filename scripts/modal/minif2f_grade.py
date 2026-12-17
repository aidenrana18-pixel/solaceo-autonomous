"""Check miniF2F proof bodies on pinned Lean and Mathlib in network-blocked CPU workers."""
from pathlib import Path
import json
import re
import subprocess
import tempfile

import modal

REV = "f0a20e14c1eeccd859d51bb4c2b3ee487889c303"
app = modal.App("solaceo-minif2f")
image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("curl", "git", "zstd", "ca-certificates")
    .env({"PATH": "/root/.elan/bin:/usr/local/bin:/usr/bin:/bin"})
    .run_commands(
        "curl -fsSL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh | sh -s -- -y --default-toolchain none",
        f"git init /opt/minif2f && git -C /opt/minif2f fetch --depth=1 https://github.com/google-deepmind/miniF2F.git {REV} && git -C /opt/minif2f checkout --detach FETCH_HEAD",
        "cd /opt/minif2f && lake exe cache get && lake build MiniF2F.ProblemImports",
    )
)

FORBIDDEN = re.compile(
    r"\b(?:sorry|admit|sorryAx|run_tac|run_elab|unsafe|axiom|elab|macro|native_decide|"
    r"Lean|IO|import|theorem|def|set_option|include|export|namespace|section|attribute)\b|[#`]|/-|--"
)
AXIOMS = {"propext", "Classical.choice", "Quot.sound"}

PORTFOLIO = """first
    | (norm_num <;> done)
    | (omega <;> done)
    | (ring <;> done)
    | (linarith <;> done)
    | (nlinarith <;> done)
    | (simp_all <;> done)
    | (positivity <;> done)"""


@app.function(image=image, cpu=2, memory=6144, timeout=420, block_network=True,
              restrict_modal_access=True, max_containers=3)
def check_case(task: dict) -> dict:
    def check(body: str) -> str:
        if not body or len(body) > 8192 or FORBIDDEN.search(body):
            return "rejected"
        statement = task["statement"].replace(task["name"], "evaluation_claim", 1)
        source = (
            "import MiniF2F.ProblemImports\nopen scoped Nat Real\n"
            "set_option autoImplicit false\nset_option maxHeartbeats 350000\n"
            f"{statement} := by\n"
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
                return "timeout"
        if task["id"] == "verifier-smoke":
            print(json.dumps({"code": run.returncode, "stdout": run.stdout[-1200:], "stderr": run.stderr[-1000:]}))
        if run.returncode:
            return "rejected"
        if "evaluation_claim' does not depend on any axioms" in run.stdout:
            return "verified"
        match = re.search(r"'evaluation_claim' depends on axioms:\s*\[([^\]]*)\]", run.stdout)
        return "verified" if match and {a.strip() for a in match[1].split(",")} <= AXIOMS else "axioms"

    baseline = check(task.get("proof", ""))
    deterministic = check(PORTFOLIO)
    return {"id": task["id"], "direct": baseline, "portfolio": deterministic,
            "hybrid": "verified" if deterministic == "verified" else baseline}


@app.local_entrypoint()
def main(tasks: str, out: str) -> None:
    data = json.loads(Path(tasks).read_text())
    rows = list(check_case.map(data))
    smoke = next((row for row in rows if row["id"] == "verifier-smoke"), None)
    if not smoke or smoke["direct"] != "verified":
        raise ValueError(f"Lean verifier smoke check failed: {smoke}")
    with Path(out).open("x") as f:
        json.dump([row for row in rows if row["id"] != "verifier-smoke"], f, indent=2)
        f.write("\n")

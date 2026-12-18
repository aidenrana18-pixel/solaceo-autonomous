"""Network-blocked Modal CPU worker for campaign candidate tests and grading.

Used by scripts/campaign.py with ``--backend modal`` from the Mac (modal.com is not reachable from
the cloud container). The function has no network and no Modal access; it receives one job and
returns its result. Candidate programs run in a child process per test case with resource limits.
"""
from pathlib import Path

import modal

app = modal.App("solaceo-campaign-sandbox")
VAL_REVISION = "3c7a1f330bdab0ba28a4762bb45c3f06c27fb6d4"  # the validator pinned in the campaign manifests
image = (modal.Image.debian_slim(python_version="3.12")
         .apt_install("git", "cmake", "g++", "make")
         .run_commands(f"git clone -q https://github.com/KCL-Planning/VAL /opt/VAL && cd /opt/VAL && "
                       f"git checkout -q {VAL_REVISION} && echo {VAL_REVISION} > /opt/VAL/REVISION && "
                       "mkdir build && cd build && cmake .. -DCMAKE_BUILD_TYPE=Release > /dev/null && make -j4 Validate"))
MINIF2F_REVISION = "f0a20e14c1eeccd859d51bb4c2b3ee487889c303"  # pinned in campaign/minif2f.py
lean_image = (modal.Image.debian_slim(python_version="3.12")
              .apt_install("curl", "git", "zstd", "ca-certificates")
              .env({"PATH": "/root/.elan/bin:/usr/local/bin:/usr/bin:/bin"})
              .run_commands(
                  "curl -fsSL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh | sh -s -- -y "
                  "--default-toolchain none",
                  f"git init /opt/minif2f && git -C /opt/minif2f fetch --depth=1 "
                  f"https://github.com/google-deepmind/miniF2F.git {MINIF2F_REVISION} && "
                  "git -C /opt/minif2f checkout --detach FETCH_HEAD",
                  "cd /opt/minif2f && lake exe cache get && lake build MiniF2F.ProblemImports"))
if modal.is_local():
    ROOT = Path(__file__).resolve().parents[2]
    IGNORE = ["**/__pycache__", "datasets", "runs", "planner_proposals", "runtime_state", "**/.env*", "**/*.key",
              "**/*.jsonl"]
    image = image.add_local_dir(ROOT / "src" / "solaceo_autonomous", "/study/src/solaceo_autonomous", ignore=IGNORE)
    image = image.add_local_file(ROOT / "scripts" / "proofwriter_trial.py", "/study/scripts/proofwriter_trial.py")
    lean_image = lean_image.add_local_dir(ROOT / "src" / "solaceo_autonomous", "/study/src/solaceo_autonomous",
                                          ignore=IGNORE)


@app.function(image=image, block_network=True, restrict_modal_access=True, cpu=1, timeout=1800,
              max_containers=4)
def run_job(job: dict):
    import sys
    sys.path.insert(0, "/study/src")
    from solaceo_autonomous.campaign.worker import handle
    return handle(job)


@app.function(image=lean_image, block_network=True, restrict_modal_access=True, cpu=2, memory=6144, timeout=900,
              max_containers=6)
def run_lean_job(job: dict):
    """miniF2F proof checks: the pinned Lean/Mathlib project, no network (CPU only)."""
    import sys
    sys.path.insert(0, "/study/src")
    from solaceo_autonomous.campaign.worker import handle
    return handle(job)

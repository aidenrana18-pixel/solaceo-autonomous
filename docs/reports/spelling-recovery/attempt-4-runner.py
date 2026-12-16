"""Isolated Modal CPU run of the fixed scorer (38a61fc) on a restricted snapshot (no sealed sets, no everyday-v2)."""
import os, subprocess
from pathlib import Path
import modal

HERE = Path(__file__).parent
image = (modal.Image.debian_slim(python_version="3.12").apt_install("git")
         .add_local_dir(HERE / "repo", "/repo").add_local_dir(HERE / "router", "/router"))
app = modal.App("solaceo-spelling-attempt-4", image=image)

@app.function(cpu=2, memory=2048, timeout=1800)
def score() -> tuple[int, str, str]:
    env = {**os.environ, "PYTHONPATH": "/repo/src", "SOLACEO_SOLACEO_AI_DIR": "/router",
           "SOLACEO_KERNEL_DIR": "/tmp/kernel"}
    Path("/tmp/kernel").mkdir(exist_ok=True)
    r = subprocess.run(["python", "scripts/eval_spelling_candidate.py", "--package", "package.json",
                        "--out", "/tmp/out.json"], cwd="/repo", env=env, capture_output=True, text=True)
    out = Path("/tmp/out.json").read_text() if Path("/tmp/out.json").exists() else ""
    return r.returncode, (r.stdout + r.stderr)[-6000:], out

@app.local_entrypoint()
def main():
    code, log, out = score.remote()
    print(log)
    (HERE / "out" / "raw.json").write_text(out)
    print("exit", code)

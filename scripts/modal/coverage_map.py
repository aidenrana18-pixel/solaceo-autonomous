"""Per-file coverage with missing lines, on Modal CPU: find what the test suite never executes.

    ~/.venvs/modal/bin/modal run scripts/modal/coverage_map.py --out /tmp/coverage-map.json
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import modal

HERE = Path(__file__).resolve()
REPO = HERE.parents[2] if modal.is_local() else Path("/src-repo")
ROUTER = Path(os.environ.get("SOLACEO_MODAL_ROUTER_DIR", Path.home() / "solaceo-candidate-eval" / "solaceo-ai"))
IGNORE = [
    ".git", ".venv", "**/__pycache__", "**/*.egg-info", ".pytest_cache", ".coverage*",
    "**/node_modules", "**/.env", "**/.env.*", "**/*.key", "**/solaceo.toml",
    "**/runtime_state", "**/.solaceo-approvals", "assistant/dist", "benchmarks/results",
    "benchmarks/**/*held_back*", "benchmarks/**/*holdout*", "benchmarks/external/*/data",
]
image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git")
    .pip_install("pytest>=8", "pytest-cov>=5", "numpy", "jsonschema", "torch", "sentence-transformers>=3.4",
                 "huggingface_hub", "onnx", "onnxruntime", "tokenizers")
    .env({"HF_HUB_DISABLE_TELEMETRY": "1"})
    .add_local_dir(REPO, "/src-repo", ignore=IGNORE)
    .add_local_dir(ROUTER, "/router", ignore=IGNORE)
)
app = modal.App("solaceo-coverage-map", image=image)


@app.function(cpu=4, memory=8192, timeout=1800)
def run() -> dict:
    work = Path("/work/repo")
    subprocess.run(["rm", "-rf", "/work"], check=True)
    work.parent.mkdir(parents=True)
    subprocess.run(["cp", "-r", "/src-repo", str(work)], check=True)
    Path("/work/kernel").mkdir()
    env = {**os.environ, "PYTHONPATH": str(work / "src"), "SOLACEO_KERNEL_DIR": "/work/kernel",
           "SOLACEO_SOLACEO_AI_DIR": "/router", "SOLACEO_MODELS_DIR": "/work/models"}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line",
                        "--cov=solaceo_autonomous", "--cov-report=json:/work/cov.json"],
                       cwd=work, env=env, text=True, capture_output=True)
    gate = subprocess.run([sys.executable, "scripts/check_coverage.py", "/work/cov.json"],
                          cwd=work, env=env, text=True, capture_output=True)
    data = json.loads(Path("/work/cov.json").read_text())
    files = {}
    for path, f in data["files"].items():
        s = f["summary"]
        files[path.split("src/", 1)[-1]] = {
            "statements": s["num_statements"], "missing": s["missing_lines"],
            "branches": s.get("num_branches", 0), "partial": s.get("num_partial_branches", 0),
            "percent": round(s["percent_covered"], 2), "missing_lines": f["missing_lines"]}
    return {"summary": [l for l in r.stdout.splitlines() if " passed" in l or " failed" in l or l.startswith(("FAILED", "ERROR", "/"))][-12:],
            "pytest_exit": r.returncode, "gate_exit": gate.returncode,
            "gate_output": gate.stdout.splitlines() + gate.stderr.splitlines(),
            "totals": data["totals"], "files": files}


@app.local_entrypoint()
def main(out: str = "/tmp/coverage-map.json") -> None:
    result = run.remote()
    Path(out).write_text(json.dumps(result, indent=1))
    t = result["totals"]
    print(result["summary"], "statement+branch coverage", round(t["percent_covered"], 2),
          "lines", t["covered_lines"], "/", t["num_statements"])
    for line in result["gate_output"]:
        print(line)
    for path, f in sorted(result["files"].items(), key=lambda kv: -kv[1]["missing"])[:60]:
        print(f'{f["percent"]:6.1f}%  miss {f["missing"]:4d}/{f["statements"]:4d}  {path}')

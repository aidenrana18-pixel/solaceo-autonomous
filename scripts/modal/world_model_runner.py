"""Phase 3 ground truth: run the test suite on mutated copies of the repo, on Modal CPU containers.

    ~/.venvs/modal/bin/modal run scripts/modal/world_model_runner.py --n 80 --seed 0

Before anything runs it writes the pre-registration (mutants, train/held-out split, static
predictions and their SHA-256) to docs/reports/phase3/. Then one baseline run plus one run per
mutant, fanned out with .map (CPU only, at most 20 containers). The learned predictor is fit on
training mutants' outcomes only and scored, with the others, on held-out mutants.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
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
    .pip_install("pytest>=8", "pytest-timeout", "pytest-cov>=5", "numpy", "jsonschema", "torch", "sentence-transformers>=3.4",
                 "huggingface_hub", "onnx", "onnxruntime", "tokenizers")
    .env({"HF_HUB_DISABLE_TELEMETRY": "1"})
    .add_local_dir(REPO, "/src-repo", ignore=IGNORE)
    .add_local_dir(ROUTER, "/router", ignore=IGNORE)
)
app = modal.App("solaceo-world-model", image=image)


@app.function(cpu=2, memory=4096, timeout=1200, max_containers=20)
def run_mutant(spec: dict) -> dict:
    work = Path("/work/repo")
    subprocess.run(["rm", "-rf", "/work"], check=True)
    work.parent.mkdir(parents=True)
    subprocess.run(["cp", "-r", "/src-repo", str(work)], check=True)
    if spec.get("path"):
        (work / spec["path"]).write_text(spec["source"], encoding="utf-8")
    Path("/work/kernel").mkdir()
    env = {**os.environ, "PYTHONPATH": str(work / "src"), "SOLACEO_KERNEL_DIR": "/work/kernel",
           "SOLACEO_SOLACEO_AI_DIR": "/router", "SOLACEO_MODELS_DIR": "/work/models"}
    start = time.time()
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no",
                            "-rfE", "--timeout=60", "--continue-on-collection-errors", "-o", "addopts="], cwd=work, env=env, text=True,
                           capture_output=True, timeout=1000)
        out, code = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired as exc:
        out, code = (exc.stdout or "") if isinstance(exc.stdout, str) else "", -9
    sys.path.insert(0, str(work / "src"))
    from solaceo_autonomous.repo_world_model import failing_test_files
    summary = [line for line in out.splitlines() if " passed" in line or " failed" in line][-1:]
    return {"id": spec["id"], "returncode": code, "seconds": round(time.time() - start, 1),
            "failing": sorted(failing_test_files(out)), "summary": summary[0] if summary else out[-300:]}


@app.function(cpu=4, memory=8192, timeout=1800)
def baseline_coverage() -> dict:
    """Unmutated run with per-test coverage contexts: which test files execute each function."""
    work = Path("/work/repo")
    subprocess.run(["rm", "-rf", "/work"], check=True)
    work.parent.mkdir(parents=True)
    subprocess.run(["cp", "-r", "/src-repo", str(work)], check=True)
    Path("/work/kernel").mkdir()
    env = {**os.environ, "PYTHONPATH": str(work / "src"), "SOLACEO_KERNEL_DIR": "/work/kernel",
           "SOLACEO_SOLACEO_AI_DIR": "/router", "SOLACEO_MODELS_DIR": "/work/models"}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE",
                        "--timeout=60", "--cov=solaceo_autonomous", "--cov-context=test", "--cov-report=",
                        "-o", "addopts="], cwd=work, env=env, text=True, capture_output=True)
    subprocess.run([sys.executable, "-m", "coverage", "json", "--show-contexts", "-o", "/work/cov.json"],
                   cwd=work, env=env, check=True, capture_output=True)
    sys.path.insert(0, str(work / "src"))
    from solaceo_autonomous import repo_world_model as w
    graph = w.build_graph(work)
    covered = w.coverage_by_function(json.loads(Path("/work/cov.json").read_text()), graph, str(work) + "/")
    summary = [line for line in r.stdout.splitlines() if " passed" in line][-1:]
    return {"returncode": r.returncode, "summary": summary[0] if summary else r.stdout[-300:],
            "failing": sorted(w.failing_test_files(r.stdout)),
            "covered": {k: sorted(v) for k, v in covered.items()}}


@app.local_entrypoint()
def iteration2(n: int = 120, seed: int = 1, out_dir: str = "docs/reports/phase3",
               exclude_prereg: str = "docs/reports/phase3/world-model-mutants-n80-seed0.prereg.json") -> None:
    """Fresh seed, four mutation kinds, plus an observed coverage feature. See docs/PHASE3_PLAN.md."""
    sys.path.insert(0, str(REPO / "src"))
    from solaceo_autonomous import repo_world_model as w

    graph = w.build_graph(REPO)
    old = json.loads((REPO / exclude_prereg).read_text())
    mutants = w.sample_mutants(graph, n, seed, exclude=old["train"] + old["held_out"], repo=REPO)
    train, held = w.split_mutants(mutants, seed)
    print(f"{len(mutants)} mutants; kinds",
          {k: sum(m.kind == k for m in mutants) for k in w.MUTATION_KINDS})
    cov = baseline_coverage.remote()
    print("coverage baseline:", cov["summary"], "failing:", cov["failing"])
    covered = {k: set(v) for k, v in cov["covered"].items()}
    static = {m.id: {t: w.StaticPredictor().predict(f) for t, f in w.features(graph, m.fn).items()} for m in held}
    commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True,
                            text=True).stdout.strip()
    prereg = {"schema": "solaceo-world-model-prereg-v2", "commit": commit, "seed": seed, "n": len(mutants),
              "excluded_functions_from": exclude_prereg, "static_prior": w.STATIC_PRIOR,
              "train": [m.id for m in train], "held_out": [m.id for m in held],
              "success_rule": "learned Brier < static and < learned_v1 on held-out; learned AUC >= static AUC",
              "static_predictions_held_out": static}
    prereg["sha256"] = hashlib.sha256(w.dumps(prereg).encode()).hexdigest()
    out = REPO / out_dir
    stem = f"world-model-iter2-n{len(mutants)}-seed{seed}"
    (out / f"{stem}.prereg.json").write_text(w.dumps(prereg) + "\n")
    print("pre-registered, sha256", prereg["sha256"])

    specs = [{"id": "baseline"}]
    for m in mutants:
        src = (REPO / m.fn.path).read_text(encoding="utf-8")
        specs.append({"id": m.id, "path": m.fn.path, "source": w.mutate(src, m.fn, m.kind)})
    results = {r["id"]: r for r in run_mutant.map(specs, order_outputs=False)}
    baseline = set(results["baseline"]["failing"])
    print("baseline:", results["baseline"]["summary"], "failing files:", sorted(baseline))
    truth = {fid: set(r["failing"]) for fid, r in results.items()
             if fid != "baseline" and r["returncode"] in (0, 1)}
    broken = sorted(fid for fid, r in results.items() if fid != "baseline" and r["returncode"] not in (0, 1))
    report = w.evaluate_mutants(graph, train, held, truth, baseline, covered)
    tests_n = report["test_files"]
    report["bootstrap_95"] = {
        f"learned_vs_{other}": w.bootstrap_gain(report["per_mutant_brier_sum"], "learned", other, tests_n)
        for other in ("static", "learned_v1", "coverage_rule", "base_rate")}
    report |= {"schema": "solaceo-world-model-result-v2", "prereg_sha256": prereg["sha256"], "commit": commit,
               "mutants_without_clean_run": broken,
               "runs": {fid: {k: r[k] for k in ("returncode", "seconds", "failing", "summary")}
                        for fid, r in sorted(results.items())}}
    (out / f"{stem}.result.json").write_text(w.dumps(report) + "\n")
    print(json.dumps({"scores": report["scores"], "by_kind": report["by_kind"],
                      "bootstrap_95": report["bootstrap_95"], "no_clean_run": broken}, indent=2))


@app.local_entrypoint()
def main(n: int = 80, seed: int = 0, out_dir: str = "docs/reports/phase3") -> None:
    sys.path.insert(0, str(REPO / "src"))
    from solaceo_autonomous import repo_world_model as w

    graph = w.build_graph(REPO)
    fns = w.sample_functions(graph, n, seed)
    train, held = w.split(fns, seed)
    static = w.predictions(graph, held, w.StaticPredictor())
    commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True,
                            text=True).stdout.strip()
    prereg = {"schema": "solaceo-world-model-prereg-v1", "commit": commit, "seed": seed, "n": len(fns),
              "static_prior": w.STATIC_PRIOR, "call_depth": w.CALL_DEPTH,
              "train": [f.id for f in train], "held_out": [f.id for f in held],
              "static_predictions_held_out": static}
    body = w.dumps(prereg)
    prereg["sha256"] = hashlib.sha256(body.encode()).hexdigest()
    out = REPO / out_dir
    out.mkdir(parents=True, exist_ok=True)
    stem = f"world-model-mutants-n{len(fns)}-seed{seed}"
    (out / f"{stem}.prereg.json").write_text(w.dumps(prereg) + "\n")
    print(f"pre-registered {len(fns)} mutants ({len(train)} train / {len(held)} held out), sha256 {prereg['sha256']}")

    specs = [{"id": "baseline"}]
    for fn in fns:
        src = (REPO / fn.path).read_text(encoding="utf-8")
        specs.append({"id": fn.id, "path": fn.path, "source": w.mutate_source(src, fn)})
    results = {r["id"]: r for r in run_mutant.map(specs, order_outputs=False)}
    baseline = set(results["baseline"]["failing"])
    print("baseline:", results["baseline"]["summary"], "failing files:", sorted(baseline))
    truth = {fid: set(r["failing"]) for fid, r in results.items()
             if fid != "baseline" and r["returncode"] in (0, 1)}
    broken = sorted(fid for fid, r in results.items() if fid != "baseline" and r["returncode"] not in (0, 1))
    report = w.evaluate(graph, train, held, truth, baseline)
    report |= {"schema": "solaceo-world-model-result-v1", "prereg_sha256": prereg["sha256"], "commit": commit,
               "mutants_without_clean_run": broken,
               "runs": {fid: {k: r[k] for k in ("returncode", "seconds", "failing", "summary")}
                        for fid, r in sorted(results.items())}}
    (out / f"{stem}.result.json").write_text(w.dumps(report) + "\n")
    print(json.dumps(report["scores"], indent=2))

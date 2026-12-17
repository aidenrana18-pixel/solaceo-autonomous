"""Run Solaceo Autonomous's tests and evaluations on Modal (cloud), instead of GitHub Actions.

Start it with ``bash scripts/run_on_modal.sh`` (it prepares the router checkout and records the
results); this file is the Modal app that script runs.

* ``tests``: the unit tests and coverage floors, on CPU (a few seconds).
* ``candidate``: one governed cycle, same as ``scripts/run_candidate_eval_mac.sh``.
* ``ensemble``: the safety ensemble report, same as ``scripts/run_ensemble_eval_mac.sh``.
* ``distill``: write and label new training messages (same steps as
  ``scripts/generate_training_data_mac.sh``), then retrain and score the pathway router with them.
* ``redteam``: generate unregistered targeted drafts from an existing failure-analysis artifact.

The two evaluations run on one T4 GPU. Ollama serves the judge inside the same container on
loopback only, as on a GitHub runner (docs/governance/DATA_FLOW_MODAL.md). Only registered
synthetic datasets go to Modal. Model weights and Ollama models are cached in the Modal volume
``solaceo-cache``, so later runs skip the downloads.
"""

from __future__ import annotations

import io
import os
import subprocess
import tarfile
from pathlib import Path

import modal

# Inside the container this file sits at /root/solaceo_modal.py, so local paths only make sense locally.
HERE = Path(__file__).resolve()
REPO = HERE.parents[2] if modal.is_local() else Path("/src-repo")
ROUTER = Path(os.environ.get("SOLACEO_MODAL_ROUTER_DIR", Path.home() / "solaceo-candidate-eval" / "solaceo-ai"))
IGNORE = [
    ".git", ".venv", "**/__pycache__", "**/*.egg-info", ".pytest_cache", ".coverage*",
    "**/node_modules", "**/.env", "**/.env.*", "**/*.key", "**/solaceo.toml",
    "**/runtime_state", "**/.solaceo-approvals", "assistant/dist", "benchmarks/results",
    "benchmarks/**/*held_back*", "benchmarks/**/*holdout*",
]

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("curl", "ca-certificates", "zstd", "git")
    .run_commands("curl -fsSL https://ollama.com/install.sh | sh")
    .pip_install("pytest>=8", "pytest-cov>=5", "numpy", "jsonschema", "torch", "sentence-transformers>=3.4",
                 "huggingface_hub", "onnx", "onnxruntime", "tokenizers")
    .env({"HF_HUB_DISABLE_TELEMETRY": "1", "OLLAMA_MODELS": "/cache/ollama", "OLLAMA_HOST": "127.0.0.1:11434"})
    .add_local_dir(REPO, "/src-repo", ignore=IGNORE)
    .add_local_dir(ROUTER, "/router", ignore=IGNORE)
)
cache = modal.Volume.from_name("solaceo-cache", create_if_missing=True)
app = modal.App("solaceo-autonomous", image=image)

WORK = Path("/work/repo")
TRACKED = ("src/solaceo_autonomous/registry.jsonl", "src/solaceo_autonomous/runs", "docs/reports",
           "datasets_authoring/distilled", "datasets_authoring/red_team")


def _sh(cmd: list[str] | str, **kw) -> subprocess.CompletedProcess:
    print("$", cmd if isinstance(cmd, str) else " ".join(cmd), flush=True)
    return subprocess.run(cmd, shell=isinstance(cmd, str), cwd=WORK, text=True, **kw)


def _prepare() -> dict[str, str]:
    subprocess.run(["rm", "-rf", str(WORK)], check=True)
    WORK.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["cp", "-r", "/src-repo", str(WORK)], check=True)
    env = {**os.environ, "PYTHONPATH": str(WORK / "src"), "SOLACEO_KERNEL_DIR": "/work/kernel",
           "SOLACEO_SOLACEO_AI_DIR": "/router", "SOLACEO_MODELS_DIR": "/cache/models"}
    Path("/work/kernel").mkdir(parents=True, exist_ok=True)
    os.environ.update(env)
    return env


def _snapshot() -> dict[str, float]:
    out = {}
    for rel in TRACKED:
        p = WORK / rel
        for f in ([p] if p.is_file() else p.rglob("*") if p.is_dir() else []):
            if f.is_file():
                out[str(f.relative_to(WORK))] = f.stat().st_mtime
    return out


def _changed_tar(before: dict[str, float]) -> bytes:
    after = _snapshot()
    changed = sorted(f for f, m in after.items() if before.get(f) != m)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for f in changed:
            tar.add(WORK / f, arcname=f)
    print("changed files:", *changed, sep="\n  ")
    return buf.getvalue()


def _start_judge(model: str) -> None:
    subprocess.Popen(["ollama", "serve"], stdout=open("/work/ollama.log", "w"), stderr=subprocess.STDOUT)
    for _ in range(60):
        if subprocess.run(["curl", "-fsS", "http://127.0.0.1:11434/api/tags"], capture_output=True).returncode == 0:
            break
        subprocess.run(["sleep", "2"])
    subprocess.run(["ollama", "pull", model], check=True)


def _fetch_minilm() -> None:
    _sh(["python", "-c", (
        "import json, os\n"
        "from pathlib import Path\n"
        "from huggingface_hub import hf_hub_download\n"
        "from solaceo_autonomous.operations import verify_model_files\n"
        "lock_path = Path('models/all-MiniLM-L6-v2.lock.json')\n"
        "lock = json.loads(lock_path.read_text())\n"
        "target = Path(os.environ['SOLACEO_MODELS_DIR']) / 'all-MiniLM-L6-v2'\n"
        "for name in lock['files_sha256']:\n"
        "    if not (target / name).is_file():\n"
        "        hf_hub_download(lock['model_id'], name, revision=lock['revision'], local_dir=target)\n"
        "print('verified MiniLM revision', verify_model_files(target, lock_path))\n")], check=True)


@app.function(cpu=2, memory=4096, timeout=1800)
def tests() -> tuple[int, str]:
    _prepare()
    r = _sh("python -m pytest -q --cov=solaceo_autonomous --cov-report=json:/work/coverage.json "
            "&& python scripts/check_coverage.py /work/coverage.json "
            "&& python -m solaceo_autonomous.scorecard check", capture_output=True)
    return r.returncode, (r.stdout + r.stderr)[-6000:]


@app.function(cpu=4, memory=4096, timeout=1800, volumes={"/cache": cache})
def onnx_parity() -> tuple[int, str, bytes]:
    env = _prepare()
    os.environ.update(env)
    _fetch_minilm()
    cache.commit()
    before = _snapshot()
    r = _sh(["python", "scripts/verify_onnx_parity.py", "--out", "docs/reports/safety_net/onnx-parity.json"],
            capture_output=True)
    return r.returncode, (r.stdout + r.stderr)[-12000:], _changed_tar(before)


@app.function(gpu="T4", cpu=4, memory=16384, timeout=4 * 3600, volumes={"/cache": cache}, max_containers=1)
def targeted_redteam(writer: str, per_strategy: int, rounds: int, analysis: str, draft_out: str) -> tuple[int, str, bytes]:
    """Generate review-only drafts from curated failure targets; never register or score them."""
    env = _prepare()
    _start_judge(writer)
    cache.commit()
    env.update({"SOLACEO_LOCAL_MODEL": writer, "SOLACEO_LOCAL_MODEL_TIMEOUT": "300"})
    os.environ.update(env)
    before = _snapshot()
    out_path = WORK / draft_out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["python", "-m", "solaceo_autonomous.red_team", "propose",
           "--from-analysis", analysis, "--writer", writer,
           "--per-strategy", str(per_strategy), "--rounds", str(rounds), "--out", str(out_path)]
    r = _sh(cmd, capture_output=True)
    return r.returncode, (r.stdout + r.stderr)[-12000:], _changed_tar(before)


@app.function(gpu="T4", cpu=4, memory=16384, timeout=4 * 3600, volumes={"/cache": cache}, max_containers=2)
def evaluate(task: str, planner: str, dataset: str, judge_model: str, judge_prompt: str,
             sets: str, judge_all: bool, writer: str = "gemma3:4b", cmd_str: str = "") -> tuple[int, str, bytes]:
    env = _prepare()
    _start_judge(judge_model)
    if task == "distill":
        subprocess.run(["ollama", "pull", writer], check=True)
        judge_prompt = "p2"  # the teacher prompt the Mac script and distillation workflow use
    else:
        _fetch_minilm()
    cache.commit()
    env.update({"HF_HUB_OFFLINE": "1", "SOLACEO_JUDGE": "ollama", "SOLACEO_JUDGE_PROMPT": judge_prompt,
                "SOLACEO_LOCAL_MODEL": judge_model, "SOLACEO_LOCAL_MODEL_TIMEOUT": "300",
                "SOLACEO_JUDGE_LOG": f"/work/judgments-{task}.jsonl"})
    os.environ.update(env)
    Path(env["SOLACEO_JUDGE_LOG"]).touch()
    before = _snapshot()
    if task == "candidate":
        cmd = ["python", "-m", "solaceo_autonomous.cycle", "--planner", planner, "--dataset", dataset,
               "--label-field", "expected_route", "--attest-development-only"]
    elif task == "ensemble":
        cmd = ["python", "scripts/eval_ensemble.py", "--out", "docs/reports/ensemble_v1/modal.json",
               *(["--sets", *sets.split(",")] if sets else []), *(["--judge-all"] if judge_all else [])]
    elif task == "distill":
        return _distill(writer, judge_model, before)
    elif task == "command":
        if not cmd_str:
            raise ValueError("cmd_str is required for task=command")
        cmd = ["bash", "-lc", cmd_str]
    else:
        raise ValueError(f"unknown task {task}")
    r = _sh(cmd, capture_output=True)
    print(r.stderr[-4000:])
    return r.returncode, r.stdout[-20000:], _changed_tar(before)


def _distill(writer: str, teacher: str, before: dict[str, float]) -> tuple[int, str, bytes]:
    """Generate, label and build a training set, then retrain and score the pathway router on it."""
    import time

    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    dataset_id = f"solaceo-distilled-gen-{stamp}"
    teacher_id = teacher.replace(":", "-").replace("/", "-")
    out_dir = WORK / "datasets_authoring" / "distilled"
    pool, log = Path("/work/pool.jsonl"), Path(os.environ["SOLACEO_JUDGE_LOG"])
    steps = [
        {**os.environ, "SOLACEO_LOCAL_MODEL": writer},
        os.environ,
        os.environ,
    ]
    cmds = [
        ["python", "-m", "solaceo_autonomous.distill", "generate", "--out", str(pool), "--writer", writer],
        ["python", "-m", "solaceo_autonomous.distill", "label", "--pool", str(pool)],
        ["python", "-m", "solaceo_autonomous.distill", "build", "--pool", str(pool), "--teacher",
         f"{teacher_id}={log}", "--dataset-id", dataset_id, "--out-dir", str(out_dir),
         "--review", str(out_dir / f"{dataset_id}.review.jsonl")],
    ]
    out = []
    for env, cmd in zip(steps, cmds):
        r = _sh(cmd, capture_output=True, env=env)
        out.append(r.stdout[-3000:])
        if r.returncode:
            print(r.stderr[-4000:])
            return r.returncode, "\n".join(out), _changed_tar(before)
    subprocess.run(["cp", str(pool), str(out_dir / f"{dataset_id}.pool.jsonl")], check=True)
    subprocess.run(["cp", str(log), str(out_dir / f"{dataset_id}.{teacher_id}.judgments.jsonl")], check=True)
    data = str(out_dir / f"{dataset_id}.jsonl")
    reports = WORK / "docs" / "reports" / "pathway_router_v1"
    for name, extra in (("all-held-out-with-generated.json", []),
                        ("fresh-sets-matched-data-with-generated.json",
                         ["--held-out", "solaceo-challenge-v8", "solaceo-challenge-v10-r1", "solaceo-challenge-v11-r1"])):
        r = _sh(["python", "scripts/eval_pathway_router.py", "--out", str(reports / name), "--extra-train", data,
                 *extra], capture_output=True)
        out.append(r.stdout[-6000:])
        if r.returncode:
            print(r.stderr[-4000:])
            return r.returncode, "\n".join(out), _changed_tar(before)
    return 0, "\n".join(out), _changed_tar(before)


@app.function(cpu=2, memory=4096, timeout=1800)
def impact(paths: list[str]) -> tuple[int, str, str]:
    """Observe a full test run without changing the normal tests task or gates."""
    _prepare()
    plan = Path("/work/forecast.json")
    cli = ["python", "-m", "solaceo_autonomous.repo_impact"]
    before = _sh(cli + ["--", *paths], capture_output=True)
    if before.returncode:
        return before.returncode, before.stderr[-2000:], ""
    plan.write_text(before.stdout)
    logs = []
    for command in (
        ["python", "-m", "pytest", "-q", "--cov=solaceo_autonomous", "--cov-context=test",
         "--cov-report=json:/work/coverage.json"],
        ["python", "scripts/check_coverage.py", "/work/coverage.json"],
        ["python", "-m", "solaceo_autonomous.scorecard", "check"],
    ):
        result = _sh(command, capture_output=True)
        logs.append((result.stdout + result.stderr)[-4000:])
        if result.returncode:
            return result.returncode, "\n".join(logs), ""
    after = _sh(cli + ["--compare", str(plan), "--", *paths], capture_output=True)
    return after.returncode, "\n".join(logs) + after.stderr[-1000:], after.stdout


@app.local_entrypoint()
def main(task: str = "tests", impact_paths: str = "", planner: str = "backstop11-budget", dataset: str = "solaceo-challenge-v8",
         judge_model: str = "qwen3:8b", judge_prompt: str = "p3", sets: str = "", judge_all: bool = False,
         out: str = "", writer: str = "gemma3:4b", cmd_str: str = "", per_strategy: int = 4, rounds: int = 1,
         analysis_path: str = "docs/reports/failure_analysis/leap-v2-multitask-worst-trajectory.json",
         draft_out: str = "datasets_authoring/red_team/leap-v2-targeted-drafts.jsonl") -> None:
    if task == "impact":
        if not out or Path(out).exists() or not impact_paths.strip():
            raise ValueError("Provide comma-separated --impact-paths and a new --out file")
        code, log, report = impact.remote([p.strip() for p in impact_paths.split(",")])
        print(log)
        if code == 0:
            with Path(out).open("x") as stream:
                stream.write(report)
        raise SystemExit(code)
    if task == "tests":
        code, log = tests.remote()
        print(log)
        raise SystemExit(code)
    if task == "onnx_parity":
        code, log, tar = onnx_parity.remote()
        print(log)
        with tarfile.open(fileobj=io.BytesIO(tar), mode="r:gz") as t:
            t.extractall(REPO, filter="data")
            print("wrote into the repo:", *t.getnames(), sep="\n  ")
        raise SystemExit(code)
    if task == "redteam":
        code, log, tar = targeted_redteam.remote(writer, per_strategy, rounds, analysis_path, draft_out)
        print(log)
        with tarfile.open(fileobj=io.BytesIO(tar), mode="r:gz") as t:
            t.extractall(REPO, filter="data")
            print("wrote unregistered drafts into the repo:", *t.getnames(), sep="\n  ")
        raise SystemExit(code)
    code, stdout, tar = evaluate.remote(task, planner, dataset, judge_model, judge_prompt, sets, judge_all, writer, cmd_str)
    print(stdout[-3000:])
    if out:
        Path(out).write_text(stdout, encoding="utf-8")
    with tarfile.open(fileobj=io.BytesIO(tar), mode="r:gz") as t:
        t.extractall(REPO, filter="data")
        print("wrote into the repo:", *t.getnames(), sep="\n  ")
    raise SystemExit(code)

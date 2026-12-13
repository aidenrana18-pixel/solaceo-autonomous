"""Solaceo CI on Modal: tests on every PR commit and on main, and evaluations on request.

Nothing runs on the Mac or on GitHub Actions. This app is deployed once to Modal
(docs/MODAL.md, "Always-on CI") and from then on:

* Every 5 minutes, ``poll`` asks GitHub for the head commit of main and of every open PR.
  Each commit without a ``modal/tests`` status gets one: pending at once, then success or
  failure when ``run_tests`` (2 CPUs) finishes. On a failure the PR also gets the last lines
  of the log as a comment.
* A PR comment from the owner that starts with ``/modal`` starts an evaluation on a T4 GPU:

      /modal ensemble                          (fresh sets v8, v10-r1, v11-r1)
      /modal ensemble sets=solaceo-everyday-v1
      /modal candidate planner=backstop11-budget dataset=solaceo-challenge-v8 prompt=p3
      /modal distill [writer=gemma3:4b] [model=qwen3:8b]  (new training data, then retrain the pathway router)
      /modal run python scripts/eval_ensemble.py --out docs/reports/ensemble_v1/modal.json --judge-all
      /modal run python -m solaceo_autonomous.pathway_router train --out models/pathway

  ``run`` takes any ``python scripts/...`` or ``python -m solaceo_autonomous...`` command, on the
  same GPU setup (router at the pinned commit, verified MiniLM, Ollama judge on loopback).
  ``prompt=`` and ``model=`` before ``python`` pick the judge: ``/modal run prompt=p3 python ...``.

  The results are pushed to a ``solaceo-results/modal-*`` branch and linked in a reply.
  Sealed sets are refused by the evaluation code itself; check docs/TEST_SET_LEDGER.md first.

Secrets (Modal secret ``solaceo-github``): ``GITHUB_TOKEN``, a fine-grained token limited to
solaceo-autonomous (contents, commit statuses, pull requests and issues: read and write) and
solaceo-bedrock-prototype (contents: read). Data flow: docs/governance/DATA_FLOW_MODAL.md.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import modal

OWNER = "aidenrana18-pixel"
REPO = f"{OWNER}/solaceo-autonomous"
ROUTER_REPO = f"{OWNER}/solaceo-bedrock-prototype"
CONTEXT = "modal/tests"
EVAL_TASKS = ("ensemble", "candidate", "distill", "run")
EVAL_KEYS = {"sets", "traffic", "planner", "dataset", "prompt", "model", "judge_all", "writer"}
SAFE_ARG = re.compile(r"[A-Za-z0-9_./=:,+-]+")
MAX_RESULT_BYTES = 20 * 1024 * 1024

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("curl", "ca-certificates", "zstd", "git")
    .run_commands("curl -fsSL https://ollama.com/install.sh | sh")
    .pip_install("pytest>=8", "pytest-cov>=5", "numpy", "jsonschema", "torch", "sentence-transformers>=3.4",
                 "huggingface_hub")
    .env({"HF_HUB_DISABLE_TELEMETRY": "1", "OLLAMA_MODELS": "/cache/ollama", "OLLAMA_HOST": "127.0.0.1:11434"})
)
secret = modal.Secret.from_name("solaceo-github")
cache = modal.Volume.from_name("solaceo-cache", create_if_missing=True)
state = modal.Dict.from_name("solaceo-ci-state", create_if_missing=True)
app = modal.App("solaceo-ci", image=image, secrets=[secret])


# -- GitHub ------------------------------------------------------------------------------

def gh(method: str, path: str, body: dict | None = None) -> dict | list:
    req = urllib.request.Request(
        f"https://api.github.com/{path.lstrip('/')}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "solaceo-ci"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else {}


def set_status(sha: str, status: str, description: str) -> None:
    gh("POST", f"repos/{REPO}/statuses/{sha}", {"state": status, "context": CONTEXT, "description": description[:139]})


def comment(number: int, body: str) -> None:
    gh("POST", f"repos/{REPO}/issues/{number}/comments", {"body": body + "\n\n---\n_Posted by Solaceo CI on Modal_"})


def has_status(sha: str) -> bool:
    statuses = gh("GET", f"repos/{REPO}/commits/{sha}/statuses?per_page=100")
    return any(s.get("context") == CONTEXT for s in statuses)


def scrub(text: str) -> str:
    return text.replace(os.environ.get("GITHUB_TOKEN", "\0"), "***")


# -- Shell -------------------------------------------------------------------------------

def sh(cmd: str, cwd: Path | str | None = None, env: dict | None = None, show: bool = True) -> subprocess.CompletedProcess:
    if show:
        print("$", cmd, flush=True)
    r = subprocess.run(cmd, shell=True, cwd=cwd, env=env, text=True, capture_output=True)
    r.stdout, r.stderr = scrub(r.stdout), scrub(r.stderr)
    return r


def clone(repo: str, dest: Path, ref: str) -> None:
    url = f"https://x-access-token:{os.environ['GITHUB_TOKEN']}@github.com/{repo}.git"
    subprocess.run(["rm", "-rf", str(dest)], check=True)
    r = sh(f"git clone -q {shlex.quote(url)} {dest} && git -C {dest} checkout -q {shlex.quote(ref)}", show=False)
    if r.returncode:
        raise RuntimeError(f"clone of {repo} at {ref} failed: {r.stderr[-500:]}")


def repo_env(repo: Path) -> dict:
    Path("/work/kernel").mkdir(parents=True, exist_ok=True)
    return {**os.environ, "PYTHONPATH": str(repo / "src"), "SOLACEO_KERNEL_DIR": "/work/kernel",
            "SOLACEO_SOLACEO_AI_DIR": "/work/router", "SOLACEO_MODELS_DIR": "/cache/models"}


# -- Tests -------------------------------------------------------------------------------

@app.function(cpu=2, memory=4096, timeout=1800)
def run_tests(sha: str, pr: int | None = None) -> bool:
    repo = Path("/work/repo")
    try:
        clone(REPO, repo, sha)
        floors = (" && python scripts/check_coverage.py /work/coverage.json"
                  if (repo / "scripts/check_coverage.py").is_file() else "")  # branches older than the gate
        r = sh("python -m pytest -q --cov=solaceo_autonomous --cov-report=json:/work/coverage.json" + floors,
               cwd=repo, env=repo_env(repo))
        log = (r.stdout + r.stderr).strip()
    except Exception as exc:  # noqa: BLE001  report any setup failure as a red status
        r, log = None, f"CI setup failed: {scrub(str(exc))}"
    ok = r is not None and r.returncode == 0
    summary = next((line for line in reversed(log.splitlines()) if " passed" in line or " failed" in line), "")
    set_status(sha, "success" if ok else "failure", (summary or log.splitlines()[-1] if log else "no output")[:139])
    if not ok and pr:
        tail = "\n".join(log.splitlines()[-60:])
        comment(pr, f"**Tests failed on Modal** for `{sha[:7]}`.\n\n```\n{tail}\n```")
    print(log[-4000:])
    return ok


# -- Evaluations -------------------------------------------------------------------------

def parse_command(body: str) -> tuple[str, dict] | None:
    first = body.strip().splitlines()[0].strip() if body.strip() else ""
    words = first.split()
    if len(words) < 2 or words[0] != "/modal" or words[1] not in EVAL_TASKS:
        return None
    task, rest = words[1], words[2:]
    args: dict = {}
    while rest and "=" in rest[0] and not rest[0].startswith("-"):
        key, value = rest.pop(0).split("=", 1)
        if key not in EVAL_KEYS or not SAFE_ARG.fullmatch(value):
            return None
        args[key] = value
    if task != "run":
        return (task, args) if not rest else None
    if not rest or rest[0] != "python" or not all(SAFE_ARG.fullmatch(w) for w in rest[1:]):
        return None
    target = rest[1:3]
    if not (target and (re.fullmatch(r"scripts/[\w/.-]+\.py", target[0]) and ".." not in target[0]
                        or target[:1] == ["-m"] and len(target) == 2
                        and re.fullmatch(r"solaceo_autonomous(\.\w+)+", target[1]))):
        return None
    args["command"] = " ".join(rest)
    return task, args


@app.function(gpu="T4", cpu=4, memory=16384, timeout=4 * 3600, volumes={"/cache": cache})
def evaluate(pr: int, branch: str, task: str, args: dict) -> None:
    repo, router = Path("/work/repo"), Path("/work/router")
    try:
        clone(REPO, repo, f"origin/{branch}")
        commit = json.loads((repo / "models/solaceo-ai-router.lock.json").read_text())["commit"]
        clone(ROUTER_REPO, router, commit)
        env = repo_env(repo)
        model, prompt = args.get("model", "qwen3:8b"), args.get("prompt", "p2" if task == "distill" else "p3")
        subprocess.Popen(["ollama", "serve"], stdout=open("/work/ollama.log", "w"), stderr=subprocess.STDOUT)
        for _ in range(60):
            if sh("curl -fsS http://127.0.0.1:11434/api/tags", show=False).returncode == 0:
                break
            time.sleep(2)
        if sh(f"ollama pull {shlex.quote(model)}").returncode:
            raise RuntimeError(f"could not pull judge model {model}")
        if task == "distill" and sh(f"ollama pull {shlex.quote(args.get('writer', 'gemma3:4b'))}").returncode:
            raise RuntimeError("could not pull the writer model")
        fetch = sh("python - <<'PY'\n"
                   "import json, os\nfrom pathlib import Path\nfrom huggingface_hub import hf_hub_download\n"
                   "from solaceo_autonomous.operations import verify_model_files\n"
                   "lock_path = Path('models/all-MiniLM-L6-v2.lock.json'); lock = json.loads(lock_path.read_text())\n"
                   "target = Path(os.environ['SOLACEO_MODELS_DIR']) / 'all-MiniLM-L6-v2'\n"
                   "for name in lock['files_sha256']:\n"
                   "    if not (target / name).is_file():\n"
                   "        hf_hub_download(lock['model_id'], name, revision=lock['revision'], local_dir=target)\n"
                   "print('verified MiniLM', verify_model_files(target, lock_path))\nPY", cwd=repo, env=env)
        if fetch.returncode:
            raise RuntimeError(f"MiniLM download failed: {fetch.stderr[-800:]}")
        cache.commit()
        env.update({"HF_HUB_OFFLINE": "1", "SOLACEO_JUDGE": "ollama", "SOLACEO_JUDGE_PROMPT": prompt,
                    "SOLACEO_LOCAL_MODEL": model, "SOLACEO_LOCAL_MODEL_TIMEOUT": "300",
                    "SOLACEO_JUDGE_LOG": f"/work/judgments-{task}.jsonl"})
        Path(env["SOLACEO_JUDGE_LOG"]).touch()
        if task == "run":
            cmd = args["command"]
        elif task == "distill":
            stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
            ds, teacher_id = f"solaceo-distilled-gen-{stamp}", model.replace(":", "-").replace("/", "-")
            out_dir, pool, judged = "datasets_authoring/distilled", "/work/pool.jsonl", env["SOLACEO_JUDGE_LOG"]
            writer = shlex.quote(args.get("writer", "gemma3:4b"))
            data = f"{out_dir}/{ds}.jsonl"
            reports = "docs/reports/pathway_router_v1"
            cmd = " && ".join([
                f"SOLACEO_LOCAL_MODEL={writer} python -m solaceo_autonomous.distill generate --out {pool} --writer {writer}",
                f"python -m solaceo_autonomous.distill label --pool {pool}",
                f"python -m solaceo_autonomous.distill build --pool {pool} --teacher {teacher_id}={judged}"
                f" --dataset-id {ds} --out-dir {out_dir} --review {out_dir}/{ds}.review.jsonl",
                f"cp {pool} {out_dir}/{ds}.pool.jsonl", f"cp {judged} {out_dir}/{ds}.{teacher_id}.judgments.jsonl",
                f"python scripts/eval_pathway_router.py --out {reports}/all-held-out-with-generated.json --extra-train {data}",
                f"python scripts/eval_pathway_router.py --out {reports}/fresh-sets-matched-data-with-generated.json"
                f" --extra-train {data} --held-out solaceo-challenge-v8 solaceo-challenge-v10-r1 solaceo-challenge-v11-r1",
            ])
        elif task == "candidate":
            cmd = (f"python -m solaceo_autonomous.cycle --planner {shlex.quote(args.get('planner', 'backstop11-budget'))}"
                   f" --dataset {shlex.quote(args.get('dataset', 'solaceo-challenge-v8'))}"
                   " --label-field expected_route --attest-development-only")
        else:
            out = "docs/reports/ensemble_v1/modal-" + time.strftime("%Y%m%dT%H%M%S") + ".json"
            sets = " ".join(shlex.quote(s) for s in args["sets"].split(",")) if args.get("sets") else ""
            traffic = " ".join(shlex.quote(s) for s in args["traffic"].split(",")) if args.get("traffic") else ""
            cmd = (f"python scripts/eval_ensemble.py --out {out}" + (f" --sets {sets}" if sets else "")
                   + (f" --traffic {traffic}" if traffic else "")
                   + (" --judge-all" if args.get("judge_all") in ("1", "true", "yes") else ""))
        started = time.time()
        r = sh(cmd, cwd=repo, env=env)
        minutes = (time.time() - started) / 60
        log = (r.stdout + r.stderr).strip()
        tail = "\n".join(log.splitlines()[-40:])
        if r.returncode:
            comment(pr, f"**`/modal {task}` failed** after {minutes:.0f} min.\n\n```\n{tail}\n```")
            return
        results = f"solaceo-results/modal-{task}-{time.strftime('%Y%m%dT%H%M%S')}"
        sh("git add -A", cwd=repo, env=env)
        staged = sh("git diff --cached --name-only", cwd=repo, env=env).stdout.split()
        big = [f for f in staged if (repo / f).is_file() and (repo / f).stat().st_size > MAX_RESULT_BYTES]
        for f in big:  # model weights and other large outputs stay out of git
            sh(f"git reset -q -- {shlex.quote(f)}", cwd=repo, env=env)
        push = sh("git -c user.name='Solaceo CI' -c user.email='solaceo-ci@users.noreply.github.com'"
                  f" commit -q -m {shlex.quote(f'Record /modal {task} run (PR #{pr})')}"
                  f" && git push -q origin HEAD:refs/heads/{results}", cwd=repo, env=env)
        if big:
            tail += "\n(not committed, over 20 MB: " + ", ".join(big) + ")"
        where = (f"Results: branch [`{results}`](https://github.com/{REPO}/tree/{results})." if push.returncode == 0
                 else f"The run finished but pushing the results failed:\n```\n{push.stderr[-800:]}\n```")
        comment(pr, f"**`/modal {task}` finished** in {minutes:.0f} min on a T4. {where}\n\n```\n{tail}\n```")
    except Exception as exc:  # noqa: BLE001  always tell the PR what happened
        comment(pr, f"**`/modal {task}` could not run:** {scrub(str(exc))[:1500]}")


# -- Poller ------------------------------------------------------------------------------

@app.function(schedule=modal.Cron("*/5 * * * *"), timeout=300)
def poll() -> None:
    heads: dict[str, int | None] = {}
    main = gh("GET", f"repos/{REPO}/commits/main")
    heads[main["sha"]] = None
    pulls = gh("GET", f"repos/{REPO}/pulls?state=open&per_page=100")
    for p in pulls:
        heads[p["head"]["sha"]] = p["number"]
    for sha, pr in heads.items():
        if has_status(sha):
            continue
        set_status(sha, "pending", "Running on Modal")
        run_tests.spawn(sha, pr)
        print("tests started for", sha[:7], f"PR #{pr}" if pr else "main")

    since = state.get("comments_since", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 600)))
    newest = since
    branches = {p["number"]: p["head"]["ref"] for p in pulls}
    for c in gh("GET", f"repos/{REPO}/issues/comments?since={since}&per_page=100"):
        newest = max(newest, c["created_at"])
        if c["user"]["login"] != OWNER or state.get(f"handled:{c['id']}"):
            continue
        number = int(c["issue_url"].rsplit("/", 1)[1])
        parsed = parse_command(c["body"])
        if parsed is None or number not in branches:
            continue
        state[f"handled:{c['id']}"] = True
        task, args = parsed
        try:
            gh("POST", f"repos/{REPO}/issues/comments/{c['id']}/reactions", {"content": "eyes"})
        except urllib.error.HTTPError:
            pass
        evaluate.spawn(number, branches[number], task, args)
        print("evaluation started:", task, args, f"PR #{number}")
    state["comments_since"] = newest


@app.local_entrypoint()
def main(sha: str = "", pr: int = 0) -> None:
    """Test one commit by hand: modal run scripts/modal/solaceo_ci.py --sha <sha> [--pr N]."""
    if not sha:
        poll.remote()
        return
    raise SystemExit(0 if run_tests.remote(sha, pr or None) else 1)

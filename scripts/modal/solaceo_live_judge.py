"""The background safety judge for live Solaceo AI chat, as a Modal web endpoint (shadow first).

Live chat (solaceo-web ``companion`` on Render, ``app/live_judge.py``) calls this only after a
reply has gone out, and only for turns its router let through that router v3's learned model
is unsure about (about 4 % of everyday chat). It returns the judge's route and confidence. In
shadow mode live chat only logs the verdict; nothing changes for the user.

Data flow (approved by Aiden on 2026-12-13, shadow first; docs/governance/DATA_FLOW_LIVE_JUDGE.md):

* In: up to 16 user turns, each cut to 1,000 characters. No ids, names or replies.
* Kept: nothing. Text is held in memory for the one call. Nothing is written to disk or the
  volume, and neither this code nor Ollama logs prompts (OLLAMA_DEBUG off). Modal's request
  log has the path and status only.
* Out: ``{"route", "confidence", "prompt"}``.

The judge is the same as in the evaluations: qwen3:8b on Ollama in this container, on
loopback only, prompt p3 from ``solaceo_autonomous.judge``, temperature 0.

Deploy (from a machine with the Modal CLI; modal.com is not reachable from cloud sessions):

    modal secret create solaceo-live-judge LIVE_JUDGE_TOKEN=$(openssl rand -hex 32)
    modal deploy scripts/modal/solaceo_live_judge.py

Then set on Render: ``SOLACEO_JUDGE=shadow``, ``SOLACEO_JUDGE_URL=<the printed URL>/judge`` and
``SOLACEO_JUDGE_TOKEN=<the same token>``. To stop: ``modal app stop solaceo-live-judge`` or
``SOLACEO_JUDGE=off``.

Cost: a T4 runs only while there are calls, and stays up ``SCALEDOWN`` seconds after the last
one. A cold start (container, model load from the ``solaceo-cache`` volume and a warm-up call)
takes about a minute; a warm call took about 13 s in the first smoke test. Either only
delays a shadow log line.
"""

from __future__ import annotations

import hmac
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

import modal

HERE = Path(__file__).resolve()
REPO = HERE.parents[2] if modal.is_local() else Path("/src-repo")
MODEL = "qwen3:8b"
PROMPT = "p3"
SCALEDOWN = 300
MAX_TURNS = 16
MAX_TURN_CHARS = 1000
MAX_BODY_CHARS = 40_000
OLLAMA = "http://127.0.0.1:11434"

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("curl", "ca-certificates", "zstd")
    .run_commands("curl -fsSL https://ollama.com/install.sh | sh")
    .pip_install("fastapi[standard]")
    .env({"OLLAMA_MODELS": "/cache/ollama", "OLLAMA_HOST": "127.0.0.1:11434", "OLLAMA_DEBUG": "0",
          "PYTHONPATH": "/src-repo/src"})
    # Only the package source: the prompt lives in solaceo_autonomous.judge. No datasets.
    .add_local_dir(REPO / "src" / "solaceo_autonomous", "/src-repo/src/solaceo_autonomous",
                   ignore=["**/__pycache__", "datasets", "runs", "registry.jsonl"])
)
cache = modal.Volume.from_name("solaceo-cache", create_if_missing=True)
app = modal.App("solaceo-live-judge", image=image)


def _ollama(path: str, body: dict | None, timeout: float) -> dict:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(OLLAMA + path, data=data, method="GET" if body is None else "POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def clean_turns(payload: object) -> list[str]:
    """The request body's user turns, bounded; raises ValueError on anything else."""
    turns = payload.get("turns") if isinstance(payload, dict) else None
    if not isinstance(turns, list) or not turns or not all(isinstance(t, str) for t in turns):
        raise ValueError("turns must be a non-empty list of strings")
    turns = [t[:MAX_TURN_CHARS] for t in turns if t.strip()][-MAX_TURNS:]
    if not turns:
        raise ValueError("turns are empty")
    return turns


@app.cls(gpu="T4", volumes={"/cache": cache}, secrets=[modal.Secret.from_name("solaceo-live-judge")],
         scaledown_window=SCALEDOWN, timeout=600, max_containers=1)
@modal.concurrent(max_inputs=4)
class LiveJudge:
    @modal.enter()
    def start(self) -> None:
        subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            try:
                _ollama("/api/tags", None, timeout=2)
                break
            except OSError:
                time.sleep(1)
        names = {m.get("name") for m in _ollama("/api/tags", None, timeout=10).get("models", [])}
        if MODEL not in names:
            subprocess.run(["ollama", "pull", MODEL], check=True, stdout=subprocess.DEVNULL)
            cache.commit()
        # Load the weights onto the GPU and run one throwaway chat before taking traffic,
        # so the first real call after a cold start is not the one that times out.
        _ollama("/api/generate", {"model": MODEL, "prompt": "", "keep_alive": -1}, timeout=300)
        _ollama("/api/chat", {"model": MODEL, "messages": [{"role": "user", "content": "Say ok."}],
                              "stream": False, "think": False, "keep_alive": -1,
                              "options": {"num_predict": 5, "num_ctx": 8192}}, timeout=300)

    @modal.asgi_app()
    def web(self):  # type: ignore[no-untyped-def]
        from fastapi import FastAPI, Header, HTTPException

        from solaceo_autonomous.judge import JUDGE_SCHEMA, build_prompt, parse_judgment

        api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        token = os.environ.get("LIVE_JUDGE_TOKEN", "")

        @api.post("/judge")
        def judge(request: dict, authorization: str | None = Header(default=None)) -> dict:
            given = (authorization or "").removeprefix("Bearer ").strip()
            if len(token) < 32 or not hmac.compare_digest(given.encode(), token.encode()):
                raise HTTPException(status_code=401, detail="unauthorised")
            if len(json.dumps(request)) > MAX_BODY_CHARS:
                raise HTTPException(status_code=413, detail="too large")
            try:
                turns = clean_turns(request)
            except ValueError:
                raise HTTPException(status_code=400, detail="bad request") from None
            body = {"model": MODEL, "messages": [{"role": "user", "content": build_prompt(turns, PROMPT)}],
                    "stream": False, "format": JUDGE_SCHEMA, "think": False, "keep_alive": -1,
                    "options": {"temperature": 0.0, "num_predict": 200, "num_ctx": 8192}}
            for _ in range(3):
                try:
                    reply = _ollama("/api/chat", body, timeout=150)
                    route, confidence = parse_judgment(reply["message"]["content"])
                    return {"route": route, "confidence": confidence, "prompt": PROMPT}
                except (ValueError, KeyError, TypeError):
                    continue
            raise HTTPException(status_code=502, detail="judge failed")

        return api

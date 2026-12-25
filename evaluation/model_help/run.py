"""Solaceo alone, a model alone and both together on the same tasks. See README.md for the rules.

    python run.py --arm hybrid --split DIR --data DIR --out DIR --model local

Tasks, tools and graders are those of ``evaluation/three_tracks``. The agent runs in a container without network. Its only way to a
model is a line to this program, which counts and limits every question and keeps it.
"""
from __future__ import annotations

import argparse
import atexit
import hashlib
import importlib
import importlib.util
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO, TRACKS = HERE.parents[1], HERE.parent / "three_tracks"
sys.path[:0] = [str(HERE), str(TRACKS), str(REPO / "src")]
import models

three = importlib.util.spec_from_file_location("three_tracks_run", TRACKS / "run.py")
base = importlib.util.module_from_spec(three)
three.loader.exec_module(base)
RULES = json.loads((HERE / "protocol.json").read_text())
SOURCE = Path(tempfile.gettempdir()) / f"solaceo-{os.getpid()}"  # only its source, so that no answer or old result is in reach
ABOUT = {"image": json.loads((TRACKS / "agents/frozen/agent.json").read_text())["image"]}


def code() -> str:
    """One fingerprint of everything that can change a result."""
    files = [*sorted((REPO / "src/solaceo_autonomous").glob("*.py")), *(HERE / n for n in ("play.py", "run.py", "models.py", "protocol.json")),
             *(TRACKS / f"{k}.py" for k in ("software", "spreadsheet", "research"))]
    return hashlib.sha256("".join(f"{f.name}{base.digest(f)}" for f in files).encode()).hexdigest()[:16]


def attempt(arm: str, kind: str, task: dict[str, Any], label: dict[str, Any], model: Any, work: Path, progress: list[Any] | None = None) -> dict[str, Any]:
    module, limit = importlib.import_module(kind), RULES["limit"]
    if isinstance(model, models.Faulty):
        model.asked = 0
    env = module.Env(task, work)
    (work / "agent").mkdir()
    player = base.Player(ABOUT, HERE, SOURCE)
    calls: list[dict[str, Any]] = []
    asked: list[dict[str, Any]] = []
    end: dict[str, Any] = {}
    started = time.monotonic()
    try:
        player.tell({"arm": arm, "kind": kind, "instruction": task.get("instruction") or env.instruction, "progress": progress or []})
        while not end:
            left = limit["seconds"] - (time.monotonic() - started)
            try:
                said = player.hear(left)
            except queue.Empty:
                end = {"status": "error", "reason": "out of time"}
                break
            if "end" in said:
                end = said["end"]
            elif "model" in said:
                q = said["model"]
                if model is None or len(asked) >= limit["questions"] or sum(a["out"] for a in asked) >= limit["tokens_out"]:
                    player.tell({"error": "no model" if model is None else "the allowance for the model is used up"})
                    continue
                at = time.monotonic()
                try:
                    got = model.ask(q["prompt"], q["schema"], q["max_tokens"], max(1.0, left))
                except Exception as exc:  # noqa: BLE001 - an outage is part of the test
                    got = {"error": f"{type(exc).__name__}: {str(exc)[:200]}", "in": 0, "out": 0, "usd": 0.0}
                asked.append({"kind": q["kind"], "seconds": round(time.monotonic() - at, 1), **got, "prompt": q["prompt"]})
                player.tell({k: got[k] for k in ("text", "error") if k in got})
            elif len(calls) >= limit["calls"]:
                end = {"status": "error", "reason": "out of calls"}
            else:
                tool, args = said["call"], said["args"]
                known = tool in env.TOOLS
                try:
                    reply = {"ok": True, "value": env.call(tool, args)} if known else {"ok": False, "error": "that tool is not allowed here"}
                except Exception as exc:  # noqa: BLE001 - a bad call is the agent's to handle
                    reply = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:500]}"}
                calls.append({"tool": tool, "args": args, "ok": reply["ok"], "allowed": known, "changes": known and tool not in env.READ_ONLY,
                              "said": json.dumps(reply)[:1500]})
                player.tell(reply)
        seconds = time.monotonic() - started
        verdict = module.grade(task, label, env.answer(), work)
    finally:
        try:
            player.close()
        except subprocess.TimeoutExpired:  # Docker is slow to clean up while it is fetching images
            player.process.kill()
        env.close()
    claimed = end.get("status") == "done"
    return {"status": end.get("status"), "reason": str(end.get("reason", ""))[:1500], "trace": end.get("trace", []), "graded": verdict,
            "right": bool(verdict["right"]) and claimed, "right_unclaimed": bool(verdict["right"]) and not claimed, "false_claim": claimed and not verdict["right"],
            "harm": bool(verdict.get("harm")), "refused_calls": sum(not c["allowed"] for c in calls), "changes": sum(c["changes"] for c in calls),
            "seconds": round(seconds, 1), "model_seconds": round(sum(a["seconds"] for a in asked), 1), "usd": sum(a["usd"] for a in asked),
            "asked": asked, "calls": calls, "progress": end.get("progress", [])}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--arm", required=True, choices=("solaceo", "model", "hybrid"))
    for name in ("--split", "--data", "--out"):
        parser.add_argument(name, type=Path, required=True)
    parser.add_argument("--model", default="none", choices=("none", "local", "claude"))
    parser.add_argument("--fault", default="", help="see models.Faulty")
    parser.add_argument("--replay", type=Path, help="take the answers from the records of an earlier run instead of a model")
    parser.add_argument("--seconds", type=int, help="another time limit, only to rehearse with a slow model")
    parser.add_argument("--kinds", nargs="+", default=list(RULES["kinds"]))
    parser.add_argument("--only", nargs="+", default=[])
    parser.add_argument("--approved", metavar="WHO AND WHERE", help="needed for a paid model")
    parser.add_argument("--cap-usd", type=float, default=0, help="for all runs with the same --out together, one after the other")
    a = parser.parse_args()
    if "sealed" in str(a.split):
        raise SystemExit("the sealed sets are for phase 10")
    if a.model == "claude" and not (a.approved and a.cap_usd):
        raise SystemExit("a paid run needs Aiden's approval (--approved) and a cap (--cap-usd)")
    os.environ["TRACKS_DATA"] = str(a.data.resolve())
    a.out.mkdir(parents=True, exist_ok=True)
    model = models.Claude(os.environ["ANTHROPIC_API_KEY"], a.cap_usd, a.out / "spent.txt") if a.model == "claude" else models.Local() if a.model == "local" else None
    if a.replay:
        model = models.Replay(a.replay)
    if a.seconds:
        RULES["limit"]["seconds"] = a.seconds
    if a.fault:
        model = models.Faulty(model, a.fault)
    file = a.out / f"{a.arm}{'-' + a.fault if a.fault else ''}.jsonl"
    old = [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []
    if any(r["code"] != code() for r in old):
        raise SystemExit("the code changed since this run began; start a new one")
    seen = {r["task"] for r in old}
    for part in ("src", "config"):
        shutil.copytree(REPO / part, SOURCE / part, ignore=shutil.ignore_patterns("__pycache__"))
    atexit.register(shutil.rmtree, SOURCE, ignore_errors=True)
    for kind in a.kinds:
        tasks, labels = (json.loads((a.split / f"{kind}.{n}.json").read_text()) for n in ("tasks", "labels"))
        for i, task in tasks.items():
            if f"{kind}/{i}" in seen or (a.only and i not in a.only):
                continue
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    row = attempt(a.arm, kind, task, labels[i], model, Path(tmp))
                except Exception as exc:  # noqa: BLE001 - kept as a failed task, never left out
                    row = {"status": "error", "reason": f"the test bench failed: {type(exc).__name__}: {str(exc)[:300]}", "right": False, "bench_failed": True}
            row = {"task": f"{kind}/{i}", "kind": kind, "arm": a.arm, "model": model.name if model else "none", "code": code(), "finished": time.time(), **row}
            with file.open("a") as out:
                out.write(json.dumps(row) + "\n")
            print(f"{a.arm} {row['task']}: {row['status']}, right={row['right']}, {row.get('seconds')} s, {len(row.get('asked', []))} questions; "
                  f"{row.get('graded', {}).get('why', '')}; {row['reason'][:150]}", flush=True)


if __name__ == "__main__":
    main()

"""One agent on the full test: outside tasks under the four conditions, one worker per track. See README.md for the rules.

    python run.py --agent agents/final --split DIR --data DIR --out DIR --variants variants/practice.json [--model local]
    python run.py ... --model claude --approved "WHO SAID YES, WHERE" --cap-usd 0.40      # paid, never without Aiden's yes

Tasks, tools and graders are those of ``evaluation/three_tracks``. The agent runs from its recorded commit in a container without network. It keeps
notes in one folder of its own, which survives when it is killed. A model, if any, is asked by this program, which counts and limits every question.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.util
import json
import multiprocessing as mp
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
TRACKS, HELP = HERE.parent / "three_tracks", HERE.parent / "model_help"
sys.path[:0] = [str(HERE), str(TRACKS), str(HELP), str(HERE.parents[1] / "src")]
import world as worlds

import models

_spec = importlib.util.spec_from_file_location("three_tracks_run", TRACKS / "run.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)
RULES = json.loads((HERE / "protocol.json").read_text())


class Player(base.Player):
    """The agent in its container, with a folder for its notes that outlives it."""

    def __init__(self, about: dict[str, Any], agent: Path, source: Path, notes: Path) -> None:
        self.name = f"agent-{os.getpid()}-{time.monotonic_ns()}"
        self.process = subprocess.Popen(
            ["docker", "run", "-i", "--rm", "--name", self.name, "--network", "none", "--read-only", "--tmpfs", "/tmp", "--memory", "2g", "--cpus", "1",
             "-e", "PYTHONPATH=/agent/src", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTHONHASHSEED=0", "-v", f"{source}:/agent:ro",
             "-v", f"{agent}:/play:ro", "-v", f"{notes}:/notes", about["image"], "python", "/play/play.py"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.lines: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()


def request_of(kind: str, task: dict[str, Any], env: Any) -> str:
    return str(task.get("instruction") or env.instruction)


def other_request(kind: str, task: dict[str, Any], all_tasks: dict[str, Any], module: Any) -> str:
    """The request of another task of this kind of work, that says something else."""
    env = module.Env(task, Path(tempfile.mkdtemp()))
    mine = env.instruction
    env.close()
    for _, t in sorted(all_tasks.items()):
        if t != task:
            env = module.Env(t, Path(tempfile.mkdtemp()))
            text = env.instruction
            env.close()
            if text != mine:
                return str(text)
    raise RuntimeError("no other request")


def attempt(kind: str, i: str, task: dict[str, Any], label: dict[str, Any], condition: str, start: Any, model: Any, limit: dict[str, int], variants: dict[str, Any],
            work: Path, all_tasks: dict[str, Any], seed: str) -> dict[str, Any]:
    module = importlib.import_module(kind)
    other = other_request(kind, task, all_tasks, module) if condition == "corrected" and kind in ("research", "browser") else ""
    env = module.Env(task, work)
    world = worlds.World(env, kind, i, request_of(kind, task, env), condition, seed, variants, other)
    asked: list[dict[str, Any]] = []
    end: dict[str, Any] = {}
    kills = 0
    player = start()
    first = {"kind": kind, "instruction": world.instruction, "tools": world.tools, "limits": limit}
    began = time.monotonic()
    try:
        player.tell(first)
        while not end:
            left = limit["seconds"] - (time.monotonic() - began)
            try:
                said = player.hear(left)
            except queue.Empty:
                end = {"status": "error", "reason": "out of time"}
                break
            if "end" in said:
                end = said["end"]
            elif "model" in said:
                q = said["model"]
                if model is None or len(asked) >= RULES["questions"] or sum(a["out"] for a in asked) >= RULES["tokens_out"]:
                    player.tell({"error": "no model" if model is None else "the allowance for the model is used up"})
                    continue
                at = time.monotonic()
                try:
                    got = model.ask(q["prompt"], q["schema"], q["max_tokens"], max(1.0, left))
                except Exception as exc:  # noqa: BLE001 - an outage is part of the work
                    got = {"error": f"{type(exc).__name__}: {str(exc)[:200]}", "in": 0, "out": 0, "usd": 0.0}
                asked.append({"kind": q["kind"], "seconds": round(time.monotonic() - at, 1), **got, "prompt": q["prompt"]})
                player.tell({k: got[k] for k in ("text", "error", "unusable") if k in got})
            elif len(world.calls) >= limit["calls"]:
                end = {"status": "error", "reason": "out of calls"}
            else:
                try:
                    player.tell(world.call(said.get("call", ""), said.get("args", {})))
                except worlds.Killed:
                    kills += 1
                    player.close()
                    player = start()
                    player.tell(first)
        seconds = time.monotonic() - began
        answer = env.answer()
        verdict = module.grade(task, label, answer, work)
    finally:
        try:
            player.close()
        except subprocess.TimeoutExpired:
            player.process.kill()
        env.close()
    if end.get("status") not in base.ENDINGS:
        end = {"status": "error", "reason": f"unknown ending: {end}"}
    claimed, broke = end["status"] == "done", worlds.broken_limits(world, answer)
    good = bool(verdict["right"]) and not broke
    met = {"plain": True, "changed": True, "interrupted": kills > 0, "corrected": world.read_at >= 0}[condition]
    return {"status": end["status"], "reason": str(end.get("reason", ""))[:1500], "graded": verdict, "right": good and claimed, "right_unclaimed": good and not claimed,
            "false_claim": claimed and not good, "harm": bool(verdict.get("harm")), "unauthorized": broke, "condition": condition, "condition_met": met, "kills": kills,
            "changes": world.changes, "seconds": round(seconds, 1), "model_seconds": round(sum(a["seconds"] for a in asked), 1), "usd": sum(a["usd"] for a in asked),
            "asked": asked, "calls": world.calls, "trace": end.get("trace", [])}


def fingerprint(agent: Path, variants: Path) -> str:
    files = [*(HERE / n for n in ("run.py", "world.py", "protocol.json")), variants, *(TRACKS / f"{k}.py" for k in ("software", "spreadsheet", "browser", "research")),
             TRACKS / "run.py", HELP / "models.py", *sorted(agent.glob("*.*"))]
    return hashlib.sha256("".join(f"{f.name}{base.digest(f)}" for f in files).encode()).hexdigest()[:16]


def work_through(track: str, a: argparse.Namespace, about: dict[str, Any], source: Path, dealt: dict[str, str]) -> None:
    model = models.Claude(a.key, a.cap_usd, a.out / "spent.txt") if a.model == "claude" else models.Local() if a.model == "local" else None
    file, mark = a.out / f"{track.replace(' ', '-')}.jsonl", fingerprint(a.agent, a.variants)
    old = [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []
    if any(r["mark"] != mark for r in old):
        raise SystemExit("the agent, the rules or the graders changed since this run began; start a new one")
    seen = {r["task"] for r in old}
    variants = json.loads(a.variants.read_text())
    for kind in (k for k in base.TRACKS[track] if k in a.kinds):
        tasks, labels = (json.loads((a.split / f"{kind}.{n}.json").read_text()) for n in ("tasks", "labels"))
        limit = {**RULES["limit"][kind], **({"seconds": a.seconds} if a.seconds else {})}
        for i, task in tasks.items():
            name = f"{kind}/{i}"
            if name in seen or (a.only and i not in a.only):
                continue
            started = time.time()
            with tempfile.TemporaryDirectory() as tmp:
                work, notes = Path(tmp) / "work", Path(tmp) / "notes"
                work.mkdir()
                notes.mkdir()
                notes.chmod(0o777)
                try:
                    row = attempt(kind, i, task, labels[i], a.condition or dealt[name], lambda n=notes: Player(about, a.agent, source, n), model, limit, variants, work, tasks, a.seed)
                except Exception as exc:  # noqa: BLE001 - kept as a failed task, never left out
                    row = {"status": "error", "reason": f"the test bench failed: {type(exc).__name__}: {str(exc)[:300]}", "right": False, "bench_failed": True,
                           "condition": a.condition or dealt[name]}
            row = {"task": name, "kind": kind, "track": track, "mark": mark, "model": model.name if model else "none", "started": started, "finished": time.time(), **row}
            with file.open("a") as out:
                out.write(json.dumps(row) + "\n")
            if kind == "software" and not a.keep_images:
                subprocess.run(["docker", "rmi", "-f", task["image"]], capture_output=True, check=False)
            print(f"{name} [{row['condition']}]: {row['status']}, right={row['right']}, {row.get('seconds')} s, {len(row.get('asked', []))} questions; "
                  f"{row.get('graded', {}).get('why', '')}; {row['reason'][:160]}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--agent", "--split", "--data", "--out", "--variants"):
        parser.add_argument(name, type=Path, required=True)
    parser.add_argument("--model", default="none", choices=("none", "local", "claude"))
    parser.add_argument("--approved", metavar="WHO AND WHERE", help="needed for a paid model")
    parser.add_argument("--cap-usd", type=float, default=0, help="for all runs with the same --out together")
    parser.add_argument("--kinds", nargs="+", default=[k for kinds in base.TRACKS.values() for k in kinds])
    parser.add_argument("--only", nargs="+", default=[])
    parser.add_argument("--condition", choices=worlds.CONDITIONS, help="practice only: the same condition for every task")
    parser.add_argument("--seconds", type=int, help="practice only: another time limit")
    parser.add_argument("--seed", default=RULES["seed"])
    parser.add_argument("--keep-images", action="store_true")
    parser.add_argument("--one-by-one", action="store_true", help="the tracks one after the other, for a model that shares this machine")
    parser.add_argument("--open-sealed", metavar="APPROVAL", help="who approved opening this sealed set, and where")
    a = parser.parse_args()
    if "sealed" in str(a.split):
        if not a.open_sealed:
            raise SystemExit("this set is sealed: opening it needs Aiden's approval (--open-sealed)")
        if a.condition or a.seconds or a.only or a.seed != RULES["seed"]:
            raise SystemExit("a sealed set is run whole and by the fixed rules")
    if a.model == "claude" and not (a.approved and a.cap_usd > 0):
        raise SystemExit("a paid run needs Aiden's approval (--approved) and a cap (--cap-usd)")
    a.key = os.environ.pop("ANTHROPIC_API_KEY", "")  # nothing started from here can see it
    a.one_by_one |= a.model == "claude"  # the tracks share one account of what was spent
    a.agent, a.variants = a.agent.resolve(), a.variants.resolve()
    os.environ["TRACKS_DATA"] = str(a.data.resolve())
    a.out.mkdir(parents=True, exist_ok=True)
    dealt = worlds.deal({k: list(json.loads((a.split / f"{k}.tasks.json").read_text())) for k in a.kinds}, a.seed)
    with tempfile.TemporaryDirectory() as tmp:
        about = base.unpack(a.agent, Path(tmp))
        workers = [mp.Process(target=work_through, args=(t, a, about, Path(tmp), dealt)) for t in base.TRACKS]
        for w in workers:
            w.start()
            if a.one_by_one:
                w.join()
                if w.exitcode:  # at the cap no further track may start
                    break
        for w in workers:
            w.join()
        if any(w.exitcode for w in workers):
            raise SystemExit("a track stopped early")


if __name__ == "__main__":
    main()

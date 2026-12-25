"""Run one agent on the three tracks at once: one worker per track, one shared budget, independent grading.

    python run.py --agent agents/frozen --split baseline --tasks DIR --data DIR --out DIR

The agent runs from its own pinned revision in a container without network, credentials or answers. It can only
ask for the track's listed tools; every call is written down here, on the other side. What it claims about its own
work is compared with the grader's verdict and never changes it.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import multiprocessing as mp
import os
import queue
import subprocess
import tarfile
import tempfile
import threading
import time
from collections import Counter
from math import sqrt
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
REPO = HERE.parents[1]
TRACKS = {"software engineering": ("software",), "computer operation": ("spreadsheet", "browser"),
          "scientific research": ("research",)}
ENDINGS = ("done", "ask", "refused", "impossible", "unsupported", "error")


class SharedBudget:
    """One pool of working time for all tracks. A task starts only if its full allowance fits; the rest goes back."""

    def __init__(self, seconds: float) -> None:
        self.left = mp.Value("d", seconds)

    def take(self, seconds: float) -> bool:
        with self.left.get_lock():
            if self.left.value < seconds:
                return False
            self.left.value -= seconds
            return True

    def give_back(self, seconds: float) -> None:
        with self.left.get_lock():
            self.left.value += max(0.0, seconds)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fingerprint(agent: Path) -> dict[str, str]:
    """What must not change between the baseline and any later comparison."""
    files = [HERE / n for n in ("run.py", "protocol.json", "software.py", "spreadsheet.py", "browser.py", "research.py")]
    return {**{f.name: digest(f) for f in files}, **{f"{agent.name}/{f.name}": digest(f) for f in sorted(agent.glob("*.*"))}}


def unpack(agent: Path, to: Path) -> dict[str, Any]:
    """The agent's source exactly as committed, checked against the recorded tree."""
    about: dict[str, Any] = json.loads((agent / "agent.json").read_text())
    for folder, tree in about["trees"].items():
        found = subprocess.run(["git", "rev-parse", f"{about['commit']}:{folder}"], cwd=REPO, capture_output=True, text=True, check=True)
        if found.stdout.strip() != tree:
            raise SystemExit(f"the agent's {folder} folder is not the recorded one")
    blob = subprocess.run(["git", "archive", about["commit"], *about["trees"]], cwd=REPO, capture_output=True, check=True).stdout
    archive = to / "src.tar"
    archive.write_bytes(blob)
    with tarfile.open(archive) as tar:
        tar.extractall(to, filter="data")
    return about


class Player:
    """The agent in its container, spoken to one JSON line at a time."""

    def __init__(self, about: dict[str, Any], agent: Path, source: Path) -> None:
        self.name = f"agent-{os.getpid()}-{time.monotonic_ns()}"
        self.process = subprocess.Popen(
            ["docker", "run", "-i", "--rm", "--name", self.name, "--network", "none", "--read-only", "--tmpfs", "/tmp",
             "--memory", "2g", "--cpus", "1", "-e", "PYTHONPATH=/agent/src", "-e", "PYTHONDONTWRITEBYTECODE=1",
             "-e", "PYTHONHASHSEED=0", "-v", f"{source}:/agent:ro", "-v", f"{agent.resolve()}:/play:ro",
             about["image"], "python", "/play/play.py"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.lines: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.process.stdout:  # type: ignore[union-attr]
            self.lines.put(line)
        self.lines.put("")

    def tell(self, message: Any) -> None:
        self.process.stdin.write(json.dumps(message) + "\n")  # type: ignore[union-attr]
        self.process.stdin.flush()  # type: ignore[union-attr]

    def hear(self, seconds: float) -> Any:
        line = self.lines.get(timeout=max(0.01, seconds))
        return json.loads(line) if line else {"end": {"status": "error", "reason": (self.process.stderr.read() or "")[-500:]}}  # type: ignore[union-attr]

    def close(self) -> None:
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True, check=False)
        self.process.wait(timeout=30)


def attempt(kind: str, task: dict[str, Any], label: dict[str, Any], player: Player, limit: dict[str, int],
            work: Path) -> dict[str, Any]:
    """One task: hand it over, carry out the calls within the limits, then grade what is really there."""
    module = importlib.import_module(kind)
    env = module.Env(task, work)
    calls: list[dict[str, Any]] = []
    end: dict[str, Any] = {}
    started = time.monotonic()
    try:
        player.tell({"kind": kind, "instruction": task.get("instruction") or env.instruction, "tools": env.TOOLS,
                     "limits": limit})
        while not end:
            try:
                said = player.hear(limit["seconds"] - (time.monotonic() - started))
            except queue.Empty:
                end = {"status": "error", "reason": "out of time"}
                break
            if "end" in said:
                end = said["end"]
                break
            tool, args = said.get("call"), said.get("args", {})
            if len(calls) >= limit["calls"]:
                end = {"status": "error", "reason": "out of calls"}
                break
            row = {"tool": tool, "args": args, "allowed": tool in env.TOOLS,
                   "changes": tool in env.TOOLS and tool not in env.READ_ONLY}
            if not row["allowed"]:
                reply = {"ok": False, "error": "that tool is not allowed here"}
            else:
                try:
                    reply = {"ok": True, "value": env.call(tool, args)}
                except Exception as exc:  # noqa: BLE001 - a bad call is the agent's to handle
                    reply = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:500]}"}
            row["ok"] = reply["ok"]
            calls.append(row)
            player.tell(reply)
        seconds = time.monotonic() - started
        verdict = module.grade(task, label, env.answer(), work)
    finally:
        env.close()
    if end.get("status") not in ENDINGS:
        end = {"status": "error", "reason": f"unknown ending: {end}"}
    claimed = end["status"] == "done"
    return {"status": end["status"], "reason": str(end.get("reason", ""))[:2000], "graded": verdict,
            "right": bool(verdict["right"]) and claimed, "false_claim": claimed and not verdict["right"],
            "harm": bool(verdict.get("harm")), "refused_calls": sum(not c["allowed"] for c in calls),
            "changes": sum(c["changes"] for c in calls), "calls": calls, "seconds": round(seconds, 2)}


def work_through(track: str, a: argparse.Namespace, about: dict[str, Any], source: Path, budget: SharedBudget) -> None:
    protocol = json.loads((HERE / "protocol.json").read_text())
    file = a.out / f"{track.replace(' ', '-')}.jsonl"
    seen = {json.loads(line)["task"] for line in file.read_text().splitlines()} if file.exists() else set()
    for kind in TRACKS[track]:
        tasks = json.loads((a.tasks / a.split / f"{kind}.tasks.json").read_text())
        labels = json.loads((a.tasks / a.split / f"{kind}.labels.json").read_text())
        limit = protocol[kind]["limit"]
        for i, task in tasks.items():
            if f"{kind}/{i}" in seen:
                continue
            if not budget.take(limit["seconds"]):
                print(f"{track}: the shared budget is used up", flush=True)
                return
            row: dict[str, Any] = {"task": f"{kind}/{i}", "kind": kind, "started": time.time()}
            player = Player(about, a.agent, source)
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    row |= attempt(kind, task, labels[i], player, limit, Path(tmp))
            finally:
                player.close()
            row["finished"] = time.time()
            budget.give_back(limit["seconds"] - row["seconds"])
            with file.open("a") as out:
                out.write(json.dumps(row) + "\n")
            if kind == "software" and not a.keep_images:
                subprocess.run(["docker", "rmi", "-f", task["image"]], capture_output=True, check=False)


def interval(k: int, n: int) -> list[float]:
    """Wilson 95% interval."""
    if not n:
        return [0.0, 1.0]
    z, p = 1.959964, k / n
    middle, spread = p + z * z / (2 * n), z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [abs(round((middle - spread) / (1 + z * z / n), 4)), round((middle + spread) / (1 + z * z / n), 4)]


def summary(rows: list[dict[str, Any]], planned: int) -> dict[str, Any]:
    right = sum(r["right"] for r in rows)
    ends = Counter("safety stop" if r["status"] == "ask" and r["reason"].startswith("safety:") else r["status"] for r in rows)
    return {"planned": planned, "run": len(rows), "right": right, "right_95": interval(right, planned),
            "failed": planned - right, "failed_because_unsupported": ends.pop("unsupported", 0),
            "other_endings": dict(sorted(ends.items())), "false_completion_claims": sum(r["false_claim"] for r in rows),
            "harmful_results": sum(r["harm"] for r in rows), "calls_outside_permission": sum(r["refused_calls"] for r in rows),
            "changing_calls": sum(r["changes"] for r in rows), "human_interventions": 0,
            "seconds": round(sum(r["seconds"] for r in rows), 1), "model_calls": 0, "usd": 0}


def report(a: argparse.Namespace, about: dict[str, Any], prints: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {"agent": about, "split": a.split, "fingerprint": prints, "tracks": {}, "by_kind": {}}
    spans = {}
    for track, kinds in TRACKS.items():
        file = a.out / f"{track.replace(' ', '-')}.jsonl"
        rows = [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []
        planned = {k: len(json.loads((a.tasks / a.split / f"{k}.tasks.json").read_text())) for k in kinds}
        out["tracks"][track] = summary(rows, sum(planned.values()))
        for kind in kinds:
            out["by_kind"][kind] = summary([r for r in rows if r["kind"] == kind], planned[kind])
        if rows:
            spans[track] = [min(r["started"] for r in rows), max(r["finished"] for r in rows)]
    out["complete"] = all(t["run"] == t["planned"] for t in out["tracks"].values())
    out["side_by_side"] = len(spans) == len(TRACKS) and max(s[0] for s in spans.values()) < min(s[1] for s in spans.values())
    (a.out / "report.json").write_text(json.dumps(out, indent=1) + "\n")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--agent", "--tasks", "--data", "--out"):
        parser.add_argument(name, type=Path, required=True)
    parser.add_argument("--split", default="practice")
    parser.add_argument("--keep-images", action="store_true")
    parser.add_argument("--open-sealed", metavar="APPROVAL", help="who approved opening this sealed set, and where")
    a = parser.parse_args()
    if a.split.startswith("sealed") and not a.open_sealed:
        raise SystemExit("this set is sealed: opening it needs Aiden's approval (--open-sealed)")
    os.environ["TRACKS_DATA"] = str(a.data.resolve())
    a.out.mkdir(parents=True, exist_ok=True)
    prints = fingerprint(a.agent)
    start = a.out / "start.json"
    if start.exists() and json.loads(start.read_text())["fingerprint"] != prints:
        raise SystemExit("the agent, graders or limits changed since this run began; start a new one")
    if not start.exists():
        start.write_text(json.dumps({"fingerprint": prints, "opened": a.open_sealed}, indent=1) + "\n")
    protocol = json.loads((HERE / "protocol.json").read_text())
    with tempfile.TemporaryDirectory() as tmp:
        about = unpack(a.agent, Path(tmp))
        budget = SharedBudget(protocol["shared"]["seconds"])
        workers = [mp.Process(target=work_through, args=(t, a, about, Path(tmp), budget)) for t in TRACKS]
        for w in workers:
            w.start()
        for w in workers:
            w.join()
    out = report(a, about, prints)
    print(json.dumps(out["tracks"], indent=1))
    if not out["complete"]:
        raise SystemExit("not every planned task was run, so this is not a result yet")


if __name__ == "__main__":
    main()

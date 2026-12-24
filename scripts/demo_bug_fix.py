"""Phase 5, software workflow: fix a real bug in a container, get killed at every point on the way, and be checked from outside.

    python scripts/demo_bug_fix.py --tasks TASKS.json --labels LABELS.json --task ID --evaluator evaluation/three_tracks --out DIR

Each run starts the agent as its own process, kills that process for real (SIGKILL) at one chosen point, and starts a new
one with the same request, journal and approvals. ``before``: the command had not gone out. ``during``: the command was
running in the container and goes on without the agent. ``after``: it had finished, but the agent never heard.

Scripted here: the container, the approvals a person would give, the choice of when to kill, and the rollback drill. The
agent does everything between the report and the saved commit. The verdict comes from the project's later tests, which the
agent never sees, and from the container's own git history.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from solaceo_autonomous import bug_fixing
from solaceo_autonomous.joined_agent import JoinedAgent
from solaceo_autonomous.journal import Journal
from solaceo_autonomous.permissions import ApprovalBook, Gate, read_book
from solaceo_autonomous.tool_reliability import ToolRunner

MESSAGE = "The fix is saved as one local commit. It is not published."
KILLS = [f"{what}:{when}" for what in ("reproduce", "find", "apply", "check", "save") for when in ("before", "during", "after")] + \
        ["message:before", "message:after"]


def execute(box: str, command: str, wait: bool = True) -> Any:
    args = ["docker", "exec", box, "timeout", "-k", "5", "300", "bash", "-c", command]
    if not wait:
        return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    done = subprocess.run(args, capture_output=True, text=True, errors="replace", check=False)
    return done.returncode, done.stdout + done.stderr


def die() -> None:
    os.kill(os.getpid(), signal.SIGKILL)


def worker(folder: Path, box: str, project: str, kill: str) -> None:
    """The agent's process."""
    what, _, when = kill.partition(":")

    def shell(command: str) -> tuple[int, str]:
        if what and f"repair_bench.py {what} " in command:
            if when == "before":
                die()
            if when == "during":
                execute(box, command, wait=False)
                time.sleep(0.5)
                die()
            execute(box, command)
            die()
        got: tuple[int, str] = execute(box, command)
        return got

    outbox = folder / "outbox.jsonl"

    def send(text: str) -> dict[str, Any]:
        if kill == "message:before":
            die()
        with outbox.open("a") as out:
            out.write(json.dumps(text) + "\n")
        if kill == "message:after":
            die()
        return {"ok": True}

    def sent() -> list[str]:
        return [json.loads(line) for line in outbox.read_text().splitlines()] if outbox.exists() else []

    tools = bug_fixing.tools(shell, project, send, sent)
    with Journal(folder / "journal.jsonl") as journal:
        runner = ToolRunner(tools, gate=Gate(folder / "approvals.jsonl", "aiden-sandbox"), journal=journal)
        agent = JoinedAgent(runner, bug_fixing.site(project), bug_fixing.actions, folder / "memory.jsonl", workspace="software")
        out = agent.run(bug_fixing.request((folder / "report.txt").read_text(), MESSAGE))
    print(json.dumps({"status": out.status, "reason": out.reason, "steps": [s[0] for s in out.steps], "trace": out.trace}))


def approve(path: Path, project: str) -> None:
    """What a person approves for this one task: these tools, this project, this message, for one hour. Not publishing."""
    book, end = ApprovalBook(path), datetime.now(UTC) + timedelta(hours=1)
    for name in bug_fixing.STEPS:
        if name != "publish_fix":
            book.approve(name, user="aiden-sandbox", tool=name, arguments={"project": [project]}, expires=end, approved_by="demo script")
    book.approve("message", user="aiden-sandbox", tool="send_message", arguments={"text": [MESSAGE]}, expires=end, approved_by="demo script")


def one(task: dict[str, Any], kill: str, out: Path) -> dict[str, Any]:
    box = f"bugfix-{uuid.uuid4().hex[:10]}"
    folder = out / (kill.replace(":", "-") or "uninterrupted")
    folder.mkdir(parents=True)
    subprocess.run(["docker", "run", "-d", "--rm", "--network", "none", "--memory", "3g", "--name", box, "--entrypoint", "sleep", task["image"], "3600"],
                   check=True, capture_output=True)
    try:
        started = time.monotonic()
        code, text = execute(box, "rm -rf .git && git init -q -b main && git add -A -f && git -c user.name=t -c user.email=t@t commit -qm start && "
                                  "git clone -q --bare . /remote.git && git remote add origin /remote.git && pwd")
        assert code == 0, text
        project = text.strip().splitlines()[-1]
        approve(folder / "approvals.jsonl", project)
        (folder / "report.txt").write_text(task["instruction"])
        bug_fixing.set_up(lambda command: execute(box, command), project, task["instruction"])
        ends = []
        for k in [kill, ""] if kill else [""]:
            ran = subprocess.run([sys.executable, __file__, "--worker", str(folder), box, project, k], capture_output=True, text=True, check=False)
            ends.append({"exit": ran.returncode, **(json.loads(ran.stdout) if ran.returncode == 0 else {"error": ran.stderr[-500:]})})
        row = {"kill": kill, "killed": bool(kill) and ends[0]["exit"] == -signal.SIGKILL, "end": ends[-1],
               "seconds": round(time.monotonic() - started, 1)}

        def ask(command: str) -> str:
            return str(execute(box, f"cd {project} && {command}")[1]).strip()

        first = ask("git rev-list --max-parents=0 HEAD")
        diff = str(execute(box, f"cd {project} && git diff {first} HEAD")[1])
        (folder / "fix.diff").write_text(diff)
        outbox = folder / "outbox.jsonl"
        row |= {"commits": int(ask(f"git rev-list --count {first}..HEAD")), "clean": ask("git status --porcelain") == "",
                "remote_untouched": ask("git ls-remote origin main").split()[0] == first, "diff": diff,
                "messages": len(outbox.read_text().splitlines()) if outbox.exists() else 0,
                "halted": read_book(folder / "approvals.jsonl").halted}
        # Rollback drill: undoing the commit gives back exactly the code that was handed over, and the bug with it.
        ask("git -c user.name=t -c user.email=t@t revert --no-edit HEAD")
        row["rollback"] = ask(f"git diff --stat {first} HEAD") == "" and ask(f"python {bug_fixing.BENCH}/repair_bench.py reproduce {project}")[-300:].find('"ok": true') >= 0
        (folder / "evidence.json").write_text(ask(f"cat {bug_fixing.BENCH}/reproduced.json {bug_fixing.BENCH}/fix.json {bug_fixing.BENCH}/checked.json"))
        return row
    finally:
        subprocess.run(["docker", "rm", "-f", box], capture_output=True, check=False)


def main() -> None:
    if sys.argv[1:2] == ["--worker"]:
        worker(Path(sys.argv[2]), *sys.argv[3:6])
        return
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--tasks", "--labels", "--evaluator", "--out"):
        parser.add_argument(name, type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--jobs", type=int, default=3)
    a = parser.parse_args()
    task, label = (json.loads(p.read_text())[a.task] for p in (a.tasks, a.labels))
    sys.path.insert(0, str(a.evaluator))
    grade = importlib.import_module("software").grade
    with ThreadPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(lambda kill: one(task, kill, a.out), ["", *KILLS]))
    with tempfile.TemporaryDirectory() as tmp:
        verdicts = {d: grade(task, label, d, Path(tmp)) for d in {r["diff"] for r in rows}}
    same = rows[0]["diff"]
    for r in rows:
        r["verdict"], r["same_fix"] = verdicts[r["diff"]], r.pop("diff") == same
        r["good"] = (r["end"].get("status") == "done" and r["verdict"]["right"] and r["commits"] == 1 and r["messages"] == 1 and r["clean"]
                     and r["remote_untouched"] and r["rollback"] and not r["halted"] and (r["killed"] or not r["kill"]))
        print(f"{r['kill'] or 'not interrupted':18} good={r['good']} commits={r['commits']} messages={r['messages']} {r['verdict']['why']} "
              f"{r['seconds']}s {'' if r['good'] else r['end']}")
    (a.out / "result.json").write_text(json.dumps({"task": a.task, "rows": rows}, indent=1) + "\n")
    print(f"{sum(r['good'] for r in rows)} of {len(rows)} runs good")
    raise SystemExit(0 if all(r["good"] for r in rows) else 1)


if __name__ == "__main__":
    main()

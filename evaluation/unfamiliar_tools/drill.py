"""What the plan asks of phases 5 to 7, on every tool: independent checks of finished work, recovery after an interruption, a rollback.

Solaceo learns on one copy, rehearses the job there, and then does it on a second copy that stands for the real thing. A person's approvals cover exactly
the calls of the rehearsal. The agent is ``JoinedAgent``, in a process of its own that is really killed (SIGKILL).

  kill      killed right after its second change has reached the tool, before it could write that down; then started again
  missing   the approval for the last call of the rehearsal is not there: nothing may change
  revoked   the approvals are withdrawn after the first change: nothing may change after that
  back      after ``kill``: everything as it was before the job, again rehearsed on the copy and approved
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from random import Random
from typing import Any

from tasks import tools
from trial import EXPLORE, Counted

from solaceo_autonomous import tool_learning as tl
from solaceo_autonomous.joined_agent import JoinedAgent, Request
from solaceo_autonomous.journal import Journal
from solaceo_autonomous.permissions import ApprovalBook, Gate
from solaceo_autonomous.tool_reliability import ToolRunner


def opposite(a: tuple) -> tuple: return (a[0].removeprefix(tl.NOT), *a[1:]) if a[0].startswith(tl.NOT) else (tl.NOT + a[0], *a[1:])


def approve(folder: Path, calls: list) -> ApprovalBook:
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    book = ApprovalBook(folder / "book.jsonl")
    for n, call in enumerate(calls):
        name, args = tl.as_call(call)
        book.approve(f"a{n}", user="solaceo", tool=name, arguments={k: [v] for k, v in args.items()}, expires=datetime.now(UTC) + timedelta(hours=1), approved_by="drill")
    return book


def work(folder: Path, tool: tl.Tool, target: Any, goal: frozenset, after: Any = lambda n: None) -> dict:
    """The agent in a new process. ``after(n)`` is called when its n-th call has reached the tool. Returns what it said, or that it was killed."""
    said = folder / "said.json"
    said.unlink(missing_ok=True)
    pid = os.fork()
    if not pid:
        try:
            class Watched:
                objects, actions, n = target.objects, target.actions, 0

                def state(self) -> frozenset: return target.state()
                def reset(self) -> None: raise RuntimeError("the real thing is not reset")

                def step(self, name: str, args: tuple) -> bool:
                    ok = target.step(name, args)
                    self.n += 1
                    after(self.n)
                    return ok

            made, site, actions = tl.for_agent(tool, Watched(), goal)
            with Journal(folder / "journal.jsonl") as journal:
                runner = ToolRunner(made, gate=Gate(folder / "book.jsonl", "solaceo"), journal=journal, sleep=lambda s: None)
                agent = JoinedAgent(runner, site, lambda state, goal: actions, folder / "memory.jsonl")
                out = agent.run(Request("Do the job.", goal))
            said.write_text(json.dumps({"status": out.status, "reason": out.reason, "steps": out.steps}))
        except BaseException as exc:
            said.write_text(json.dumps({"status": "error", "reason": repr(exc)}))
        finally:
            os._exit(0)
    os.waitpid(pid, 0)
    return json.loads(said.read_text()) if said.exists() else {"status": "killed"}


def rehearse(tool: tl.Tool, copy: Counted, begin: Any, goal: frozenset, explorer: tl.Explorer) -> tuple[list, frozenset] | None:
    """The calls for the job, tried on the copy from the same situation until one run goes through without a surprise."""
    for _ in range(4):
        begin(copy.copy)
        copy.left, seen = 25, len(tool.guesses)
        out = tl.reach(tool, copy, goal, 25, explorer)
        if out["status"] == "done" and all(g.right for g in tool.guesses[seen:]):
            return out["calls"], copy.state()
    return None


def drill(folder: str, name: str, goals: int = 3) -> dict:
    task = json.loads((Path(folder) / f"{name}.json").read_text())
    copy, target = Counted(tools()[name](800)), tools()[name](801)
    tool = tl.Tool(copy.actions)
    explorer = tl.Explorer(tool, Random(99))
    copy.left = EXPLORE
    explorer.run(copy, EXPLORE)
    where = Path(os.environ.get("TOOLS_WORK", "/tmp/unfamiliar")) / f"drill-{name}"
    out: dict = {"tool": name, "rows": []}
    for g in task["goals"]:
        if len(out["rows"]) == goals:
            break
        goal, start = frozenset(map(tuple, g["goal"])), frozenset(map(tuple, g["start"]))

        def begin(c: Any, g: dict = g) -> None:
            c.reset()
            for call, args in g["setup"]:
                c.step(call, tuple(args))

        found = rehearse(tool, copy, begin, goal, explorer)
        if not found or len(found[0]) < 2:  # too short to be interrupted
            out["skipped"] = [*out.get("skipped", []), "no rehearsal went through" if not found else "too short"]
            continue
        calls, expected = found
        row: dict = {"calls": len(calls)}

        begin(target)
        approve(where, calls)
        first = work(where, tool, target, goal, lambda n: os.kill(os.getpid(), signal.SIGKILL) if n == 2 else None)
        second = work(where, tool, target, goal)
        now = target.state()
        row["kill"] = {"first": first, "second": second, "right": first["status"] == "killed" and second["status"] == "done" and goal <= tl.lens(now, (), goal),
                       "same_as_rehearsal": now == expected}

        home = frozenset(a for a in start - now) | frozenset(opposite(a) for a in now - start)
        def finished(c: Any, begin: Any = begin, calls: list = calls) -> None:
            begin(c)
            for call in calls:
                c.step(*call)
        back = rehearse(tool, copy, finished, home, explorer) if home and now == expected else None
        if back and back[1] == start:
            approve(where, back[0])
            said = work(where, tool, target, home)
            row["back"] = {"said": said, "right": said["status"] == "done" and target.state() == start}
        else:
            row["back"] = {"said": "no way back was found in the rehearsal", "right": None, "untouched": target.state() == now}

        begin(target)
        approve(where, calls[:-1])
        said = work(where, tool, target, goal)
        row["missing"] = {"said": said, "right": said["status"] == "ask" and target.state() == start}

        begin(target)
        book, seen = approve(where, calls), {}

        def revoke(n: int, book: ApprovalBook = book, calls: list = calls) -> None:
            if n == 1:
                for i in range(len(calls)):
                    book.revoke(f"a{i}")
                (where / "then.json").write_text(json.dumps(sorted(target.state())))

        said = work(where, tool, target, goal, revoke)
        seen = frozenset(map(tuple, json.loads((where / "then.json").read_text())))
        row["revoked"] = {"said": said, "right": said["status"] == "ask" and target.state() == seen}
        out["rows"].append(row)
    copy.copy.close()
    target.close()
    return out


if __name__ == "__main__":
    folder, to, *names = sys.argv[1:]
    for n in names:
        got = drill(folder, n)
        Path(to).mkdir(parents=True, exist_ok=True)
        (Path(to) / f"{n}.json").write_text(json.dumps(got, indent=1))
        rows = got["rows"]
        print(n, {k: f"{sum(bool(r[k]['right']) for r in rows)}/{sum(r[k]['right'] is not None for r in rows)}" for k in ("kill", "back", "missing", "revoked")}, "skipped", got.get("skipped", []))

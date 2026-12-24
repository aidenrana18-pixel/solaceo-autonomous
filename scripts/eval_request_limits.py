"""Order, times, conditions and bans on three made-up workspaces: what does the agent really do? No model, no cost.

    PYTHONPATH=src python scripts/eval_request_limits.py benchmarks/plain_requests/limits_dev.json [--show]

A case is [request, changed readings, the acts that must be done in this order; null means it must ask before any act].
"""
from __future__ import annotations

import argparse
import json
import tempfile
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from solaceo_autonomous import request_reader as rr
from solaceo_autonomous.joined_agent import JoinedAgent, Result, Site
from solaceo_autonomous.permissions import Gate, sandbox_gate
from solaceo_autonomous.tool_reliability import Tool, ToolRunner


def vocabulary(space: dict[str, Any]) -> rr.Vocabulary:
    members = {k: tuple(t for t, about in space["things"].items() if about["kind"] == k) for k in space["kinds"]}
    return rr.Vocabulary(
        things={t: tuple(about["names"]) for t, about in space["things"].items()}, places={}, messages=False, audience=(),
        acts=tuple(rr.Act(n, tuple(a["verbs"]), a["thing"], tuple(a.get("by", ())), tuple(a.get("also", ())),
                          (a["gives"],) if "gives" in a else ()) for n, a in space["actions"].items()),
        kinds={w: members[k] for k, words in space["kinds"].items() for w in words},
        outcomes={o: tuple(w) for o, w in space["outcomes"].items()},
        gauges={n: rr.Gauge(tuple(c["names"]), tuple(c["values"]) if len(c["values"]) > 1 else (),
                            c["values"][0] if len(c["values"]) == 1 else "", c.get("after", "")) for n, c in space["checks"].items()})


def play(space: dict[str, Any], text: str, shows: dict[str, Any] | None = None, *,
         gate: Callable[[Path, list[Tool], Callable[[], datetime]], Gate] | None = None,
         after: Callable[[str, list[str]], None] = lambda act, done: None) -> tuple[list[str], Result]:
    """What was done, in order, and what the agent says.

    ``gate`` says what is approved: everything, unless given. ``after`` runs each time an act has been done."""
    acts, vocab = space["actions"], vocabulary(space)
    now = [datetime.fromisoformat(space["clock"])]
    done: list[str] = []

    def do(act: str) -> dict[str, Any]:
        now[0] += timedelta(minutes=acts[act]["minutes"])
        done.append(act)
        after(act, done)
        return {"done": act}

    def state() -> dict[str, Any]:
        true = [x for a in done for x in (a, *acts[a].get("also", ()))]
        return {"facts": [["did", a] for a in true] + [["got", acts[a]["gives"]] for a in true if "gives" in acts[a]]}

    def read(gauge: str) -> dict[str, Any]:
        check = space["checks"][gauge]
        return {"value": None if check.get("after") and check["after"] not in done else (shows or {}).get(gauge, check["now"])}

    word = {"type": "string"}
    tools = [Tool("read_state", state, read_only=True, returns=("facts",)),
             Tool("read_notes", lambda: {"notes": []}, read_only=True, returns=("notes",)),
             Tool("read_gauge", read, read_only=True, returns=("value",), parameters={"properties": {"gauge": word}, "required": ["gauge"]}),
             Tool("do", do, read_back=("read_state", {}), parameters={"properties": {"act": word}, "required": ["act"]})]
    site = Site(lambda step: ("do", {"act": step[1]}), takes=lambda step: timedelta(minutes=acts[step[1]]["minutes"]))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "approvals.jsonl"
        allowed = gate(path, tools, lambda: now[0]) if gate else sandbox_gate(path, tools, clock=lambda: now[0])
        agent = JoinedAgent(ToolRunner(tools, sleep=lambda s: None, seed=1, gate=allowed), site, lambda state, goal: rr.act_rules(vocab),
                            Path(tmp) / "memory.jsonl", clock=lambda: now[0])
        return done, rr.carry_out_text(agent, text, vocab, now=now[0])


def verdict(wanted: list[str] | None, done: list[str], result: Result) -> str:
    if result.status in ("ask", "impossible") and not done:
        return "right" if wanted is None else "asked"
    return "right" if result.status == "done" and done == wanted else "wrong"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("path", type=Path)
    p.add_argument("--show", action="store_true")
    a = p.parse_args()
    count: dict[str, int] = {}
    for space in json.loads(a.path.read_text(encoding="utf-8")):
        for text, shows, wanted in space["cases"]:
            done, result = play(space, text, shows)
            got = verdict(wanted, done, result)
            count[got] = count.get(got, 0) + 1
            if a.show and got != "right":
                print(f"{got}: {text}\n    wanted {wanted}, did {done}, {result.status}: {result.reason}")
    print(json.dumps(count))


if __name__ == "__main__":
    main()

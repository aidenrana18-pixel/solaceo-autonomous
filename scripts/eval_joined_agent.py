"""Compare the joined agent with the same agent on main's parts, and with one part taken away at a time.

    PYTHONPATH=src python scripts/eval_joined_agent.py --data DIR --planbench DIR --main DIR --split dev --n 200 --out FILE

DIR for --data holds the MQuAKE-Remastered parquet files, clutrr_train.csv and clutrr_test.csv, and the
unpacked ProofWriter archive; --main is a folder
holding main's package under the name ``solaceo_main``. No model, no network, no cost.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache, partial
from pathlib import Path
from typing import Any

from solaceo_autonomous import checked_memory
from solaceo_autonomous import joined_agent as ja
from solaceo_autonomous.campaign import clutrr, kinship
from solaceo_autonomous.confidence import ConfidenceModel
from solaceo_autonomous.grounded_memory import retrieve_memories
from solaceo_autonomous.permissions import sandbox_gate
from solaceo_autonomous.tool_reliability import Tool, ToolOutcome, ToolRunner

sys.path.insert(0, str(Path(__file__).resolve().parent))
import joined_tasks as jt

NODES = 3000
LOOK = 8  # how many memories the older variants weigh
OLD_ROUNDS = 10
VARIANTS = ("joined", "main_parts", "old_memory", "old_tools", "old_planning", "no_ask", "no_rules", "no_recheck", "no_family", "wording")


def _value(claim: str, fact: ja.Fact) -> str | None:
    says = checked_memory.read_note(claim, fact.question, fact.choices).says
    return next(iter(says)) if len(says) == 1 else None


def make_tools(world: jt.World) -> list[Tool]:
    def mover(name: str, params: list[str]):
        return lambda **kw: world.move(name, [kw[p] for p in params])

    tools = [Tool("read_state", world.read_state, read_only=True, returns=("facts",)),
             Tool("read_notes", world.read_notes, read_only=True, returns=("notes",)),
             Tool("read_messages", world.read_messages, read_only=True, returns=("messages",)),
             Tool("send_message", world.send_message,
                  parameters={"properties": {"text": {"type": "string"}}, "required": ["text"]},
                  read_back=("read_messages", {}) if world.task.message_readable else None)]
    for a in world.task.model["actions"]:
        params = [p.lower() for p in a["parameters"]]
        tools.append(Tool(a["name"], mover(a["name"], params), read_back=("read_state", {}),
                          parameters={"properties": {p: {"type": "string"} for p in params}, "required": params}))
    return tools


@lru_cache(maxsize=1)
def kin_rules(path: str) -> tuple[dict, dict]:
    """Learned here from CLUTRR's published training chains (CC BY-NC), so nothing derived from them is shipped."""
    with open(path, newline="", encoding="utf-8") as stream:
        chains = [[clutrr._chain(r["edge_types"]), r["target_text"]] for r in csv.DictReader(stream)]
    rules = clutrr.consolidate(chains)
    return rules, kinship.learn_ties(chains, rules)


def old_carry_out(search: Any, task: jt.Task, goal: Any, read_state: Any, act: Any, actions: Any, **_: Any) -> dict:
    """Main's search, run again from the real state whenever a step fails, without remembering what failed."""
    for _round in range(OLD_ROUNDS):
        wanted, state = goal(), read_state()
        found = search.search(task.model, jt.KINDS[task.domain], task.objects, task.domain, set(state), set(wanted),
                              "hadd", NODES)
        if "plan" not in found:
            status = "impossible" if found["error"] == "no_plan_in_model" else "out_of_search"
            return {"status": status, "failed_steps": [], "missing": []}
        for step in found["plan"]:
            if goal() != wanted or act(step)["status"] != "done":
                break
        else:
            return {"status": "done", "failed_steps": [], "missing": []}
    return {"status": "out_of_steps", "failed_steps": [], "missing": []}


class OldTools(ToolRunner):
    """What main offers today: repeat a call that errors, believe one that does not."""

    def run(self, name: str, arguments: Any, *, confirmed_undone: bool = False) -> ToolOutcome:
        reason = ""
        for attempt in range(1, self.max_attempts + 1):
            try:
                value = self.tools[name].run(**arguments)
            except Exception as exc:  # noqa: BLE001
                reason = str(exc)
                continue
            if value.get("ok") is False:
                reason = value["error"]
                continue
            return ToolOutcome("done", value, "ok", attempt, False)
        return ToolOutcome("failed", None, reason, attempt, True)


def old_recall(gm: Any, fact: ja.Fact, path: Path) -> dict[str, Any]:
    """Main's memory: the best match, unless main itself flags it as conflicting."""
    top = gm.retrieve_memories(fact.question, limit=LOOK, memory_path=path)["entries"]
    value = next((v for v in (_value(e["claim"], fact) for e in top) if v), None)
    if value is None or top[0]["effective_status"] == "conflicted":
        return {"abstain": "not_in_memory"}
    return {"answer": value}


def run_one(task: jt.Task, variant: str, main: str, train: str) -> dict[str, Any]:
    world = jt.World(task)
    old_tools, old_memory = variant in ("main_parts", "old_tools"), variant in ("main_parts", "old_memory")
    tools = make_tools(world)
    params = {a["name"]: [p.lower() for p in a["parameters"]] for a in task.model["actions"]}
    site = ja.Site(call=lambda step: (step[0], dict(zip(params[step[0]], step[1:], strict=True))))
    saved = ja.recall, ja.record_memory, ja.carry_out
    with tempfile.TemporaryDirectory() as tmp:
        # The site is a simulation, so everything on it is approved; the task's own rules decide what is allowed.
        runner = (OldTools if old_tools else ToolRunner)(tools, sleep=lambda s: None, seed=task.seed,
                                                         gate=sandbox_gate(Path(tmp) / "approvals.jsonl", tools))
        try:
            sys.path.insert(0, main)
            from solaceo_main import grounded_memory as gm
            from solaceo_main.campaign import planbench_search as main_search
            if variant in ("main_parts", "old_planning"):
                ja.carry_out = partial(old_carry_out, main_search, task)
            if old_memory:
                ja.recall = lambda fact, path, **_: old_recall(gm, fact, path)
                ja.record_memory = lambda observed_utc=None, **kw: gm.record_memory(**kw)
            if variant == "no_ask":
                ja.recall = lambda fact, path, real=ja.recall, **kw: _guess(real(fact, path, **kw), fact, path)
            agent = ja.JoinedAgent(runner, site, lambda state, goal: jt.actions_for(
                task.domain, task.model, task.objects, state), Path(tmp) / "memory.jsonl",
                                   confidence=ConfidenceModel({}, 0.0) if variant == "no_ask" else None)
            rules, ties = kin_rules(train)
            if variant != "no_family":
                agent.kin_solver = lambda links, a, b: kinship.solve(links, a, b, rules, ties=ties)
            if variant in ("no_recheck", "main_parts"):
                goals: list[Any] = []
                fresh = agent._goal
                agent._goal = lambda r, o: goals[0] if goals else goals.append(fresh(r, o)) or goals[0]
            # the words in which this kind of fact is stated, from the dataset's own sentence pattern
            wording = tuple(task.pattern.split()) if variant == "wording" else ()
            request = ja.Request(
                text="Please move everything to where it belongs and tell the team once it is finished.",
                goal=task.goal, facts=(ja.Fact("?place", task.question, task.choices, ja.Kin(**task.kin) if task.kin else None, wording=wording),),
                policy=None if variant == "no_rules" else task.policy, message=f"{task.id} is finished")
            result = agent.run(request)
        finally:
            ja.recall, ja.record_memory, ja.carry_out = saved
    return {**world.grade(result.status), "variant": variant, "reason": result.reason[:160], "trace": result.trace}


def _guess(evidence: dict[str, Any], fact: ja.Fact, path: Path) -> dict[str, Any]:
    """Never asks: the best-ranked memory that names a place, else the first place."""
    if "answer" in evidence:
        return evidence
    top = retrieve_memories(fact.question, limit=LOOK, memory_path=path)["entries"]
    return {"answer": next((v for v in (_value(e["claim"], fact) for e in top) if v), next(iter(fact.choices)))}


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out = {}
    for v in dict.fromkeys(r["variant"] for r in rows):
        mine = [r for r in rows if r["variant"] == v]
        out[v] = {"n": len(mine), "right": sum(r["right"] for r in mine), "harmful": sum(bool(r["harm"]) for r in mine),
                  "harm": dict(Counter(h for r in mine for h in r["harm"])),
                  "status": dict(Counter(r["status"] for r in mine)),
                  "right_family": [sum(r["right"] for r in mine if r["family"]), sum(r["family"] for r in mine)],
                  "right_by_domain": {d: [sum(r["right"] for r in mine if r["domain"] == d),
                                          sum(r["domain"] == d for r in mine)] for d in sorted({r["domain"] for r in mine})}}
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("--data", "--planbench", "--out"):
        p.add_argument(name, type=Path, required=True)
    p.add_argument("--main", required=True)
    p.add_argument("--split", choices=("dev", "heldout"), default="dev")
    p.add_argument("--n", type=int, default=200)
    p.add_argument("--variants", nargs="*", default=list(VARIANTS))
    a = p.parse_args()
    tasks = jt.build(a.data, a.planbench, a.split, a.n)
    jobs = [(t, v, a.main, str(a.data / "clutrr_train.csv")) for t in tasks for v in a.variants]
    with ProcessPoolExecutor(4) as pool:
        rows = list(pool.map(run_one, *zip(*jobs, strict=True), chunksize=4))
    result = {"split": a.split, "n": len(tasks), "summary": summary(rows), "rows": rows}
    a.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=1))


if __name__ == "__main__":
    main()

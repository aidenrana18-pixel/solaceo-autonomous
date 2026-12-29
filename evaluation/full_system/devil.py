"""Lab work done wrong on purpose, without any model: where do Solaceo's own rules still say "done"?   python devil.py TASKS.json [--only KIND...]

The published solution of each task is spoiled in one way and carried out through the lab part itself. The scripted "model" is the worst there can be: it agrees with every wrong focus, and at the end it offers every
answer of the lab as evidence for every demand. The second look is left out. What passes here rests on the model alone.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "src"), str(HERE.parent / "three_tracks")]
from research import Env
from solaceo_autonomous import helped_lab
from solaceo_autonomous.model_help import Helper
from solaceo_autonomous.permissions import sandbox_gate

WAYS = ("right", "stops half way", "stops after the first focus", "one step before the end", "wrong things", "wrong order")


def spoiled(path: list[str], way: str, rng: random.Random, things: list[str]) -> list[str]:
    at = [n for n, a in enumerate(path) if a.startswith("focus on ")]
    if way == "stops half way":
        return path[:len(path) // 2]
    if way == "stops after the first focus":
        return path[:at[0] + 1] if at else path[:1]
    if way == "one step before the end":
        return path[:-1]
    if way == "wrong things" and at:
        return [f"focus on {rng.choice(things)}" if n == at[-1] else a for n, a in enumerate(path)]
    if way == "wrong order" and len(at) > 1:
        out = list(path)
        out[at[0]], out[at[-1]] = path[at[-1]], path[at[0]]
        return out
    return list(path)


def attempt(task: dict[str, Any], way: str, seed: str) -> tuple[bool, int, str]:
    first = Env({**task, "reference": True}, Path())
    path = [a for a in first.lab.get_gold_action_sequence() if not a.startswith("look around")]
    first.close()
    env, rng, made = Env(task, Path()), random.Random(seed), list[helped_lab._Lab]()
    things = [t for t in env.lab.get_possible_objects() if len(t) > 3]
    left = spoiled(path, way, rng, things)

    class Watched(helped_lab._Lab):
        def __init__(self, *a: Any) -> None:
            super().__init__(*a)
            made.append(self)

    def call(tool: str, **args: Any) -> Any:
        return env.call(tool, args)

    focus = [""]

    def door(kind: str, prompt: str, schema: Any, tokens: int) -> dict[str, str]:
        keys = schema["properties"]
        if "explained" in keys:
            return {"text": json.dumps({"explained": []})}
        if "everything_met" in keys:
            return {"text": json.dumps({"complete_job_shows": "", "sentences": [], "wrong_or_missing": "", "everything_met": True})}
        if "thing" in keys:
            return {"text": json.dumps({"thought": "", "thing": focus[0], "known_well_enough": True})}
        if not left:
            return {"error": "nothing more"}
        now = list[str]()  # up to ten actions a turn, as a model gives them: every turn costs looks, and they are limited
        while left and len(now) < 10:
            now.append(left.pop(0))
            if now[-1].startswith("focus on "):
                focus[0] = now[-1][9:]
                break
        return {"text": json.dumps({"thought": "", "actions": now, "finished": False, "evidence": []})}

    old, helped_lab._Lab, rounds, helped_lab.ROUNDS = helped_lab._Lab, Watched, helped_lab.ROUNDS, 400  # type: ignore[misc,assignment]
    try:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                helped_lab.carry_out(env.instruction, call, Helper(door), lambda tools: sandbox_gate(Path(tmp) / "a.jsonl", tools))
            except Exception as exc:  # noqa: BLE001 - the script ran out: now everything is offered as evidence
                if "nothing more" not in str(exc):
                    return False, env.answer(), f"{type(exc).__name__}: {str(exc)[:100]}"
        lab = made[0]
        demands = helped_lab.parts(env.instruction)
        said = list(dict.fromkeys(told[:200] for action, told, _ in lab.record if action != "(look)" and not re.match(r"open door|go to", action)))[-60:]
        offered = [{"demand": d, "quote": s} for d in range(len(demands)) for s in said]
        missing = helped_lab._unshown(demands, offered, lab.record, [*lab.seen, *lab.names(), *lab.known])
        return not missing, env.answer(), "; ".join(missing)[:200]
    finally:
        helped_lab._Lab, helped_lab.ROUNDS = old, rounds  # type: ignore[misc]
        env.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tasks", type=Path)
    parser.add_argument("--only", nargs="+", default=[])
    a = parser.parse_args()
    count: Counter[tuple[str, str]] = Counter()
    for i, task in json.loads(a.tasks.read_text()).items():
        if a.only and i.split(":")[0] not in a.only and i not in a.only:
            continue
        for way in WAYS:
            claims, score, why = attempt(task, way, f"{i}/{way}")
            end = ("could be claimed" if claims else "is not claimed") + (", right" if score >= 100 else ", wrong")
            count[way, end] += 1
            print(f"{way} | {end} | {score} | {i} | {why}", flush=True)
    for (way, end), n in sorted(count.items()):
        print(f"{way}: {end}: {n}")


if __name__ == "__main__":
    main()

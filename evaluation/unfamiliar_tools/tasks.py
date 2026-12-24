"""Makes the tasks from what the real tools do. No learner and no planner is involved; the tool's own rules only help to pick calls that work.

A task is a situation (the calls that lead to it from an empty copy) and a goal: up to three of the facts that further calls changed.
A question is a situation and one call; the real tool's answer is recorded."""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

from smoke import expect

from solaceo_autonomous.tool_learning import NOT, every_call


def tools() -> dict:
    import held
    import practice
    return {**practice.TOOLS, **held.TOOLS}


def walk(copy, rng: random.Random, n: int) -> list:
    """``n`` calls that change something, each kind of call as likely as the others."""
    done, rules = [], copy.told()
    for _ in range(n * 6):
        if len(done) == n:
            break
        now = copy.state()
        calls = [c for c in every_call(copy.actions, now) if expect(rules[c[0]], c[1], now) not in (None, now)]
        if not calls:
            break
        name = rng.choice(sorted({c[0] for c in calls}))
        call = rng.choice([c for c in calls if c[0] == name])
        copy.step(*call)
        if copy.state() != now:
            done.append(call)
    return done


def make(name: str, seed: int, goals: int = 10, questions: int = 60, long: bool = False) -> dict:
    """``long``: up to 20 calls that change something, and the goal is every fact that they changed."""
    copy, rng = tools()[name](700), random.Random(f"{name}-{seed}")
    out: dict = {"tool": name, "seed": seed, "goals": [], "questions": []}
    while len(out["goals"]) < goals:
        copy.reset()
        setup = walk(copy, rng, rng.randint(0, 5))
        start = copy.state()
        walk(copy, rng, rng.randint(12, 20) if long else rng.randint(4, 9))
        end = copy.state()
        changed = sorted(end - start) + sorted((NOT + a[0], *a[1:]) for a in start - end)
        if len(changed) >= 2:
            out["goals"].append({"setup": setup, "start": sorted(start), "goal": changed if long else rng.sample(changed, min(3, len(changed)))})
    want = {True: questions // 2, False: questions // 2}  # half of them change something
    tries = 0
    while any(want.values()) and tries < 1500:
        if tries % 12 == 0:
            copy.reset()
            walk(copy, rng, rng.randint(2, 9))
        tries += 1
        now = copy.state()
        names = sorted(copy.actions)
        action = rng.choice(names)
        call = rng.choice([c for c in every_call(copy.actions, now) if c[0] == action])
        ok = copy.step(*call)
        after = copy.state()
        if want[after != now]:
            want[after != now] -= 1
            out["questions"].append({"before": sorted(now), "call": call, "accepted": ok, "after": sorted(after)})
    copy.close()
    return out


if __name__ == "__main__":
    folder, seed, *names = sys.argv[1:]
    for n in names:
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / f"{n}.json").write_text(json.dumps(make(n, int(seed.rstrip("L")), long=seed.endswith("L")), indent=0))
        print("made", n)

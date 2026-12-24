"""Do the evaluator's own rules describe the real tool? Random calls, half of them ones that should work; prints every mismatch."""
from __future__ import annotations

import importlib
import random
import sys
import time
from collections import Counter

from solaceo_autonomous.world_learner import Facts, KIND


def holds(cond, args, atoms) -> bool:
    if cond[0] == "!=":
        return args[cond[1]] != args[cond[2]]

    def fits(a):
        return a[0] == cond[0] and len(a) == len(cond) and all(x == (args[c] if isinstance(c, int) else x) for c, x in zip(cond[1:], a[1:]))
    return any(map(fits, atoms))


def expect(rule, args, atoms):
    if not all(holds(c, args, atoms) for c in rule.needs if not str(c[0]).startswith(KIND)) or any(holds(c, args, atoms) for c in rule.forbids):
        return None
    gone = {a for a in atoms for d in rule.deletes if holds(d, args, [a])}
    return (atoms - gone) | {(e[0], *(args[i] for i in e[1:])) for e in rule.adds}


def main(name: str, steps: int = 250, seed: int = 0) -> None:
    tools = importlib.import_module("practice").TOOLS
    try:
        tools = {**tools, **importlib.import_module("held").TOOLS}
    except ModuleNotFoundError:
        pass
    t0 = time.time()
    copy, rng, seen = tools[name](900 + seed), random.Random(seed), Counter()
    begin, rules = time.time() - t0, copy.told()
    by_kind = {k: v.split() for k, v in copy.KINDS.items()}
    for n in range(steps):
        if n % 60 == 59:
            copy.reset()
        before = copy.state()
        calls = [(a, tuple(rng.choice(by_kind[k]) for k in kinds)) for a, kinds in copy.actions.items() for _ in range(3)]
        good = [c for c in calls if expect(rules[c[0]], c[1], before) not in (None, before)]
        act, args = rng.choice(good if good and rng.random() < .6 else calls)
        want = expect(rules[act], args, before)
        ok = copy.step(act, args)
        after = copy.state()
        seen[act, ok] += 1
        if ok != (want is not None) or after != (want if ok and want is not None else before):
            print(f"  {act}{args} expected {'refusal' if want is None else 'ok'}, got {'ok' if ok else 'refusal'};"
                  f" gained {sorted(after - (want or before))} lost {sorted((want or before) - after)}" + (f" with {sorted(a for a in before if set(a[1:]) & set(args) and not a[0].startswith(KIND))}" if ok != (want is not None) else ""))
    print(name, f"start {begin:.1f}s, {(time.time() - t0 - begin) / steps * 1000:.0f} ms a call;", {a: (seen[a, True], seen[a, False]) for a in copy.actions})
    copy.close()


if __name__ == "__main__":
    main(sys.argv[1], *map(int, sys.argv[2:]))

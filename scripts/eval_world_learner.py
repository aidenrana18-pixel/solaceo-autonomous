"""Does the world learner work out unknown rules well enough to plan in new situations?

Public planning-competition worlds (AI-Planning/classical-domains) stand in for unfamiliar
environments. The learner sees objects, facts, action names and the kind of each argument,
never the rules. It explores the two smallest problems of a world, its rules are frozen, and it then plans
for eight other problems. Every plan is checked by VAL (KCL-Planning/VAL) on the published files.

    python scripts/eval_world_learner.py --domains DIR/classical --val VALIDATE --split dev --out FILE

Arms, all with the same planner: active (this module), random (same learner, random actions, same
number of attempts), given (the published rules, the ceiling). Two more act in the new problem, with up to 300
attempts, instead of planning once: adapt (starts from the explored rules, keeps learning) and cold
(starts knowing nothing). No model calls.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import subprocess
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from random import Random

from solaceo_autonomous.world_learner import (ANY, DIFFERENT, KIND, Explorer, Knowledge, Rule, apply, ground_atom,
                                              plan, pursue)

# Families whose published rules are plain STRIPS (optionally with "not" conditions), one rule file,
# no constants inside rules. Drawn into two groups with Random(20261222) before any code was run. Two were
# dropped when the files were read, before any result: termes (goals with "not"), tyreworld (constants).
DEV = ["barman", "ferry", "freecell", "grid", "hanoi", "no-mprime", "pegsol", "sokoban", "tpp",
       "transport", "tsp"]
HELD_OUT = ["blocks", "blocks-3op", "data-network", "depot", "driverlog", "elevators", "floortile", "ged",
            "gripper", "hiking", "logistics", "movie", "no-mystery", "nomystery", "parking", "rovers",
            "satellite", "scanalyzer", "storage", "tetris", "thoughtful", "visitall", "zenotravel"]
FOLDER = {"barman": "barman-sat11-strips", "data-network": "data-network-opt18",
          "elevators": "elevators-opt11-strips", "floortile": "floortile-opt11-strips",
          "ged": "ged-opt14-strips", "hiking": "hiking-opt14-strips", "logistics": "logistics00",
          "nomystery": "nomystery-opt11-strips", "parking": "parking-opt11-strips",
          "pegsol": "pegsol-opt11-strips", "scanalyzer": "scanalyzer-opt11-strips",
          "sokoban": "sokoban-opt11-strips", "tetris": "tetris-opt14-strips",
          "thoughtful": "thoughtful-sat14-strips", "transport": "transport-opt11-strips",
          "visitall": "visitall-opt11-strips"}
TRAIN, TEST = 2, 8


def parse(text: str) -> list:
    tokens = re.findall(r"[()]|[^\s()]+", re.sub(r";[^\n]*", "", text.lower()))
    stack: list[list] = [[]]
    for token in tokens:
        if token == "(":
            stack.append([])
        elif token == ")":
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(token)
    return stack[0][0]


def typed(items: list) -> list[tuple[str, list[str]]]:
    out, names, i = [], [], 0
    while i < len(items):
        if items[i] == "-":
            kind = items[i + 1]
            out += [(n, kind[1:] if isinstance(kind, list) else [kind]) for n in names]
            names, i = [], i + 2
        else:
            names.append(items[i])
            i += 1
    return out + [(n, ["object"]) for n in names]


def section(tree: list, name: str) -> list:
    return next((part[1:] for part in tree if isinstance(part, list) and part and part[0] == name), [])


def conjuncts(tree: list) -> list:
    return [c for part in tree[1:] for c in conjuncts(part)] if tree and tree[0] == "and" else [tree] if tree else []


class Domain:
    def __init__(self, text: str) -> None:
        tree = parse(text)
        self.parents = {name: kinds for name, kinds in typed(section(tree, ":types"))}
        self.constants = typed(section(tree, ":constants"))
        self.actions = {}
        for part in tree:
            if not (isinstance(part, list) and part and part[0] == ":action"):
                continue
            fields = {part[i]: part[i + 1] for i in range(2, len(part) - 1, 2)}
            params = typed(fields.get(":parameters", []))
            where = {n: i for i, (n, _) in enumerate(params)}
            needs, forbids, adds, deletes = set(), set(), set(), set()
            lift = lambda a: (a[0], *(where[x] for x in a[1:]))  # noqa: E731
            for c in conjuncts(fields.get(":precondition", [])):
                if c[0] == "not" and c[1][0] == "=":
                    needs.add((DIFFERENT, *(where[x] for x in c[1][1:])))
                else:
                    (forbids if c[0] == "not" else needs).add(lift(c[1] if c[0] == "not" else c))
            for e in conjuncts(fields[":effect"]):
                if e[0] not in ("increase", "decrease", "assign"):
                    (deletes if e[0] == "not" else adds).add(lift(e[1] if e[0] == "not" else e))
            self.actions[part[1]] = ([k for _, k in params], needs, forbids, adds, deletes)

    def is_a(self, kind: str, wanted: str) -> bool:
        return wanted == "object" or kind == wanted or any(self.is_a(k, wanted) for k in self.parents.get(kind, [])
                                                          if k != kind)


class PddlWorld:
    """The simulator. The learner reads objects, actions, state(), step() and reset() only."""

    def __init__(self, domain: Domain, path: Path) -> None:
        tree = parse(path.read_text(errors="ignore"))
        named = dict(typed(section(tree, ":objects")) + domain.constants)
        self.objects, self._domain = sorted(named), domain
        self.actions = {name: tuple("|".join(kinds) for kinds in rule[0]) for name, rule in domain.actions.items()}
        looks = {(KIND + wanted, o) for wanted in {k for a in self.actions.values() for k in a} - {ANY}
                 for o, kinds in named.items() if any(domain.is_a(kinds[0], w) for w in wanted.split("|"))}
        self._start = frozenset({tuple(a) for a in section(tree, ":init") if a[0] != "="} | looks)
        self.reset()
        self.goal = frozenset(tuple(a) for a in conjuncts(section(tree, ":goal")[0]))
        if any(a[0] in ("not", "or", "forall", "exists", "imply") for a in self.goal):
            raise ValueError("unsupported goal")

    def state(self):
        return self._now

    def reset(self):
        self._now, self.log = self._start, []

    def step(self, action, args):
        _, needs, forbids, adds, deletes = self._domain.actions[action]
        ok = all(k == ANY or (KIND + k, o) in self._now for o, k in zip(args, self.actions[action])) \
            and all(args[c[1]] != args[c[2]] if c[0] == DIFFERENT else ground_atom(c, args) in self._now
                    for c in needs) \
            and not any(ground_atom(c, args) in self._now for c in forbids)
        if ok:
            self.log.append((action, args))
            self._now = apply(Rule(len(args), frozenset(), frozenset(), frozenset(adds), frozenset(deletes)),
                              args, self._now)
        return ok

    def published_rules(self):
        """The ceiling: what a planner told the rules would use."""
        return {name: Rule(len(self.actions[name]),
                           frozenset(needs | {(KIND + k, i) for i, k in enumerate(self.actions[name]) if k != ANY}),
                           frozenset(forbids), frozenset(adds), frozenset(deletes))
                for name, (_, needs, forbids, adds, deletes) in self._domain.actions.items()}


def problems(folder: Path) -> tuple[Path, list[Path]]:
    files = sorted(folder.glob("*.pddl"))
    rule_file = next(p for p in files if "domain" in p.name)
    rest = [p for p in files if "domain" not in p.name]
    return rule_file, sorted(rest, key=lambda p: (len(p.read_text(errors="ignore").split()), p.name))


def val_accepts(val: str, domain: Path, problem: Path, steps: list) -> bool:
    with tempfile.NamedTemporaryFile("w", suffix=".plan") as handle:
        handle.write("".join(f"({name} {' '.join(args)})\n" for name, args in steps))
        handle.flush()
        out = subprocess.run([val, str(domain), str(problem), handle.name], capture_output=True, text=True).stdout
    return "Plan valid" in out


def run_one(job: dict) -> dict:
    folder = Path(job["domains"]) / FOLDER.get(job["world"], job["world"])
    rule_file, files = problems(folder)
    domain = Domain(rule_file.read_text(errors="ignore"))
    row = {k: job[k] for k in ("world", "arm", "seed", "budget")}
    began = time.monotonic()
    tests = files[TRAIN:TRAIN + TEST]
    knowledge = Knowledge(PddlWorld(domain, files[0]).actions)
    if job["arm"] in ("active", "adapt", "random"):
        explorer = Explorer(knowledge, Random(job["seed"]), active=job["arm"] != "random")
        used = 0
        for i, path in enumerate(files[:TRAIN]):
            share = (job["budget"] - used) // (TRAIN - i)
            used += explorer.run(PddlWorld(domain, path), share, patience=120 if explorer.active else 10**9)
        row |= {"attempts": used, "actions": len(knowledge.actions), "never_worked": len(knowledge.unknown),
                "unsupported": knowledge.unsupported, "explore_seconds": round(time.monotonic() - began, 1)}
        rules = knowledge.rules()
        truth = PddlWorld(domain, files[0]).published_rules()
        row["effects_right"] = sum(rules[n].adds - rules[n].needs == truth[n].adds - rules[n].needs
                                   and rules[n].deletes - rules[n].adds == truth[n].deletes - truth[n].adds
                                   for n in rules)
    row["results"] = {}
    for path in tests:
        world = PddlWorld(domain, path)
        if job["arm"] in ("adapt", "cold"):
            out = pursue(world, world.goal, copy.deepcopy(knowledge), Random(f"{job['seed']}{path.name}"),
                         budget=300, max_seconds=job["seconds"], total_seconds=4 * job["seconds"])
            out["valid"] = out["status"] == "done" and val_accepts(job["val"], rule_file, path, world.log)
            row["results"][path.name] = out
            continue
        out = plan(world.published_rules() if job["arm"] == "given" else rules, world.objects, world.state(),
                   world.goal, max_seconds=job["seconds"], max_nodes=10**9)
        steps = out.pop("steps", None)
        out["valid"] = steps is not None and val_accepts(job["val"], rule_file, path, steps)
        out["length"] = len(steps) if steps is not None else None
        row["results"][path.name] = out
    return {**row, "seconds": round(time.monotonic() - began, 1)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--domains", required=True)
    parser.add_argument("--val", required=True)
    parser.add_argument("--split", choices=("dev", "held-out"), default="dev")
    parser.add_argument("--worlds", nargs="*")
    parser.add_argument("--arms", nargs="*", default=["given", "active", "random"])
    parser.add_argument("--budget", type=int, default=1000)
    parser.add_argument("--seeds", type=int, default=1)
    parser.add_argument("--seconds", type=float, default=10.0, help="planning time per problem")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    worlds = args.worlds or (DEV if args.split == "dev" else HELD_OUT)
    jobs = [{"domains": args.domains, "val": args.val, "world": w, "arm": arm, "seed": seed,
             "budget": args.budget, "seconds": args.seconds}
            for w in worlds for arm in args.arms for seed in range(1 if arm == "given" else args.seeds)]
    with ProcessPoolExecutor(args.workers) as pool:
        rows = []
        for row in pool.map(run_one, jobs):
            rows.append(row)
            solved = sum(r["valid"] for r in row["results"].values())
            wrong = sum(r["status"] in ("found", "done") and not r["valid"] for r in row["results"].values())
            print(f"{row['world']:13} {row['arm']:7} s{row['seed']} solved {solved}/{len(row['results'])} "
                  f"wrong plans {wrong} attempts {row.get('attempts', '-')} never worked "
                  f"{row.get('never_worked', '-')}/{row.get('actions', '-')} {row.get('unsupported') or ''} "
                  f"{row['seconds']}s", flush=True)
    for arm in args.arms:
        for seed in sorted({r["seed"] for r in rows if r["arm"] == arm}):
            chosen = [r for r in rows if r["arm"] == arm and r["seed"] == seed]
            print(arm, seed, sum(p["valid"] for r in chosen for p in r["results"].values()), "of",
                  sum(len(r["results"]) for r in chosen))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"split": args.split, "budget": args.budget, "seconds": args.seconds,
                                        "rows": rows}, indent=1) + "\n")


if __name__ == "__main__":
    main()

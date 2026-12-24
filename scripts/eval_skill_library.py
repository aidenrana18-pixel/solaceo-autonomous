"""Measure whether skills learned on some list problems help on others, for free and offline.

Data: the 250 functions of BIG-bench ``list_functions`` (Rule, 2020; Apache-2.0), from the Hugging
Face copy tasksource/bigbench at DATA_REVISION. No model is called and nothing here uses a network.

    python scripts/eval_skill_library.py prepare DIR_WITH_PARQUET tasks.json   # needs pyarrow
    python scripts/eval_skill_library.py practice tasks.json out.json
    python scripts/eval_skill_library.py held-out tasks.json out.json          # read once
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from math import comb
from pathlib import Path
from random import Random
import re
import sys
from tempfile import TemporaryDirectory
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from solaceo_autonomous import skill_library as sl  # noqa: E402
from solaceo_autonomous.skill_language import MAX_LIST, PRIMITIVES, SkillRuntimeError, evaluate, size  # noqa: E402

DATA_REVISION = "b8ee34693560a13a9feac6aa5540449e18b7eddb"
SPLIT_SEED = 20261222
SEARCH, CHECK = 8, 8  # of 32 examples; the rest score the answer and are never shown
BATCHES = 4
STUDY = 2  # learning problems may take this many times the work of a test problem


def prepare(folder: Path) -> dict:
    """Rebuild the 250 functions. The files list them in order, 26 + 6 examples each."""
    import pyarrow.parquet as parquet

    single = {}
    for name in ("train", "validation"):
        rows = parquet.read_table(folder / f"{name}.parquet").to_pylist()
        rest = rows[11 * {"train": 200, "validation": 50}[name]:]
        each = len(rest) // 250
        single[name] = [rest[i * each:(i + 1) * each] for i in range(250)]
    tasks = {}
    for i in range(250):
        examples = {}
        for row in single["train"][i] + single["validation"][i]:
            question = re.fullmatch(r".*\nQ: (\[.*\])\nA:", row["inputs"], re.S)
            examples[tuple(json.loads(question.group(1)))] = json.loads(row["targets"][0])
        pairs = [[list(x), y] for x, y in examples.items()]
        Random(f"{SPLIT_SEED}/{i}").shuffle(pairs)
        tasks[f"c{i + 1:03d}"] = pairs
    names = sorted(tasks)
    Random(SPLIT_SEED).shuffle(names)
    return {"revision": DATA_REVISION, "seed": SPLIT_SEED, "tasks": tasks,
            "split": {"practice": names[:30], "learn": names[30:150], "held_out": names[150:]}}


def parts(pairs):
    rows = [(tuple(x), tuple(y)) for x, y in pairs]
    return rows[:SEARCH], rows[SEARCH:SEARCH + CHECK], rows[SEARCH + CHECK:]


def attempt(job):
    name, pairs, library, options = job
    search, check, final = parts(pairs)
    start = time.process_time()
    result = sl.solve(search, check, library, **options)
    right = result.program is not None and all(result.answer(x) == list(y) for x, y in final)
    return name, {"right": right, "answered": result.program is not None, "source": result.source,
                  "tried": result.tried, "seconds": round(time.process_time() - start, 3),
                  "program": result.program, "found_with": result.found_with}


def run(pool, tasks, names, library, **options):
    return dict(pool.map(attempt, [(n, tasks[n], library, options) for n in names]))


def tally(rows):
    return {"n": len(rows), "right": sum(r["right"] for r in rows.values()),
            "wrong": sum(r["answered"] and not r["right"] for r in rows.values()),
            "no_answer": sum(not r["answered"] for r in rows.values()),
            "recall": sum(r["source"] == "recall" and r["right"] for r in rows.values()),
            "mean_tried": round(sum(r["tried"] for r in rows.values()) / len(rows)),
            "cpu_seconds": round(sum(r["seconds"] for r in rows.values()))}


def paired(a, b):
    """Exact two-sided McNemar test for a against b."""
    wins = sum(a[n]["right"] and not b[n]["right"] for n in a)
    losses = sum(b[n]["right"] and not a[n]["right"] for n in a)
    total = wins + losses
    tail = sum(comb(total, i) for i in range(min(wins, losses) + 1)) / 2 ** total if total else 1
    return {"gained": wins, "lost": losses, "p": min(1.0, 2 * tail)}


def learn_all(pool, tasks, names, budget, rounds=1):
    """Learn in batches; after each batch retry every problem solved so far with the bigger library."""
    library, history, solved_before = sl.Library(), [], []
    step = -(-len(names) // BATCHES)
    for start in range(0, len(names), step):
        batch, solved = names[start:start + step], {}
        for _ in range(rounds):
            todo = [n for n in batch if n not in solved]
            found = run(pool, tasks, todo, library, budget=STUDY * budget)
            fresh = {n: (r["program"], [*parts(tasks[n])[0], *parts(tasks[n])[1]])
                     for n, r in found.items() if r["answered"]}
            sl.learn(library, fresh)
            solved.update(found if not solved else {n: found[n] for n in fresh})
            solved = {n: r for n, r in solved.items() if r["answered"]}
        history.append({"batch": len(history) + 1, "problems": len(batch), "saved": len(solved),
                        "saved_but_wrong": sum(not r["right"] for r in solved.values()),
                        "solutions": len(library.of_kind("solution")), "blocks": len(library.of_kind("block"))})
        solved_before += [n for n, r in solved.items() if r["right"]]
        again = run(pool, tasks, solved_before, library, budget=budget)
        blocks_only = run(pool, tasks, solved_before, library, budget=budget, use_solutions=False)
        history[-1]["old_still_right"] = [sum(r["right"] for r in again.values()), len(solved_before)]
        history[-1]["old_still_right_without_saved_solutions"] = sum(r["right"] for r in blocks_only.values())
    return library, history


def random_blocks(library, seed):
    """Control: as many blocks, of the same types and near the same sizes, made at random, not learned."""
    rng, names = Random(seed), {}
    control = sl.Library()
    by_type = {}
    for op in PRIMITIVES.values():
        by_type.setdefault(op.ret, []).append(op)

    def grow(kind, left, holes):
        choices = [op for op in by_type.get(kind, []) if len(op.args) < left]
        if left <= 1 or not choices or (holes and rng.random() < 0.2):
            if kind == "I" and rng.random() < 0.5:
                return ("int", rng.randint(0, 9))
            holes.append(kind)
            return ("$", len(holes) - 1)
        op = rng.choice(choices)
        room = left - 1 - len(op.args)
        extra = [0] * len(op.args)
        for _ in range(room if op.args else 0):
            extra[rng.randrange(len(extra))] += 1
        return (op.name, *[grow(t, 1 + e, holes) for t, e in zip(op.args, extra)])

    for block in library.of_kind("block"):
        for trial in range(100_000):
            holes = []
            body = grow(block.ret, size(block.body), holes)
            slack = trial // 5_000  # exact match first, then the nearest size and number of holes
            if (abs(size(body) - size(block.body)) + abs(len(holes) - len(block.holes)) <= slack
                    and body[0] not in {"$", "int"}):
                skill = sl._skill("block", body, block.ret, ["random"], ())
                if skill.name not in control.skills and not dead(skill):
                    control.skills[skill.name] = skill
                    names[block.name] = skill.name
                    break
        else:
            raise RuntimeError("could not match a random block")
    # Same search order and habits as the learned blocks, so only the blocks' content differs.
    control.uses = {names.get(name, name): n for name, n in library.uses.items()}
    control.habits = {(names.get(name, name), i): {names.get(c, c) for c in usual}
                      for (name, i), usual in library.habits.items()}
    return control


def chained(tasks, learn, library, length, count, seed):
    """New problems made by applying several learned rules one after another.

    These are written by us in the skills' own language, so they test combining and nothing else.
    """
    rng, made = Random(f"{seed}/{length}"), {}
    known = [n for n in learn if n in library.solved]
    while len(made) < count:
        names = tuple(rng.sample(known, length))
        rows = []
        for x, _ in tasks[names[0]]:
            stages = [tuple(x)]
            try:
                for name in names:
                    stages.append(evaluate(library.solved[name][0], stages[-1]))
            except (SkillRuntimeError, OverflowError):
                continue
            rows.append((x, stages))
        # Every rule must matter, and answers must vary.
        if len(rows) < 24 or len({r[1][-1] for r in rows[:SEARCH]}) < 5:
            continue
        if any(all(r[1][i] == r[1][i + 1] for r in rows[:SEARCH]) for i in range(length)):
            continue
        made["+".join(names)] = [[x, list(stages[-1])] for x, stages in rows]
    return made


def dead(skill):
    """A block that always fails would be an unfairly weak control."""
    samples = {"L": ((3, 1, 4, 1, 5, 9), (2, 7, 7)), "I": (2, 3), "B": (True, False)}
    if set(skill.holes) & sl.FUNCTION_TYPES:
        return False
    for i in range(2):
        try:
            evaluate(skill.body, (), tuple(samples[h][i] for h in skill.holes))
            return False
        except (SkillRuntimeError, OverflowError):
            continue
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "practice", "held-out"))
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--budget", type=int, default=sl.DEFAULT_BUDGET)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--quick", action="store_true", help="only compare with and without skills")
    parser.add_argument("--more-work", type=int, default=1, help="also try no skills with this many times the work")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.mode == "prepare":
        args.output.write_text(json.dumps(prepare(args.source)))
        return
    data = json.loads(args.source.read_text())
    tasks, split, budget = data["tasks"], data["split"], args.budget
    # Practice holds back 40 learning problems as well, because 30 are too few to compare designs.
    learn = split["learn"] if args.mode == "held-out" else split["learn"][:80]
    names = split["held_out"] if args.mode == "held-out" else split["practice"] + split["learn"][80:]
    assert MAX_LIST >= max(len(y) for pairs in tasks.values() for _, y in pairs)
    with ProcessPoolExecutor(args.workers) as pool:
        library, history = learn_all(pool, tasks, learn, budget, args.rounds)
        solved = library
        with TemporaryDirectory() as folder:  # test what a later session would load, not live objects
            store = Path(folder) / "skills.jsonl"
            sl.save(library, store)
            library, refused = sl.load(store)
        if refused:
            raise RuntimeError(f"stored skills were refused: {refused}")
        ways = {"no_skills": (None, {}), "learned_skills": (library, {})}
        if not args.quick:
            ways |= {"blocks_only": (library, {"use_solutions": False}),
                     "solutions_only": (library, {"use_blocks": False}),
                     "habits_only": (library, {"use_solutions": False, "use_blocks": False}),
                     "random_blocks": (random_blocks(library, SPLIT_SEED), {"use_solutions": False})}
        arms = {name: run(pool, tasks, names, lib, budget=budget, **options)
                for name, (lib, options) in ways.items()}
        curve = {}
        for share in (0.1, 0.3):
            pair = [run(pool, tasks, names, lib, budget=int(share * budget)) for lib in (None, library)]
            curve[int(share * budget)] = {"no_skills": tally(pair[0]), "learned_skills": tally(pair[1])}
        chains = {}
        for length, count in ((2, 60), (3, 40)):
            made = chained(tasks, learn, solved, length, count, SPLIT_SEED)
            pair = [run(pool, made, list(made), lib, budget=budget) for lib in (None, library)]
            chains[length] = {"no_skills": tally(pair[0]), "learned_skills": tally(pair[1]),
                              "learned_vs_none": paired(pair[1], pair[0])}
    if args.more_work > 1:
        with ProcessPoolExecutor(args.workers) as pool:
            arms["no_skills_more_work"] = run(pool, tasks, names, None, budget=args.more_work * budget)
    report = {"mode": args.mode, "budget": budget, "study": STUDY, "rounds": args.rounds,
              "more_work": args.more_work, "history": history,
              "arms": {name: tally(rows) for name, rows in arms.items()},
              "learned_vs": {name: paired(arms["learned_skills"], rows)
                             for name, rows in arms.items() if name != "learned_skills"},
              "curve": curve, "chains": chains,
              "blocks": [{"name": s.name, "holes": s.holes, "ret": s.ret, "body": s.body,
                          "learned_from": s.learned_from} for s in library.of_kind("block")],
              "rows": arms}
    args.output.write_text(json.dumps(report, indent=1))
    print(json.dumps({k: report[k] for k in ("history", "arms", "learned_vs", "curve", "chains")}, indent=1))


if __name__ == "__main__":
    main()

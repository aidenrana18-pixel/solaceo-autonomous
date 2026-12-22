"""Phase 6 long-horizon planning track: PlanBench's longest published plans, final plans checked by VAL.

Each instance from the Phase 6 pool (the longest quarter of published plans per domain, disjoint
from Phases 3 and 5) gives two tasks:

* ``ordinary``: plan from the initial state to the goal;
* ``interrupted``: execution replayed the first k published actions (k drawn from the campaign
  seed, so the checkpoint is reproducible) and then stopped. The executed actions are recorded as
  receipts. The arm must finish the job.

Every arm returns the remaining actions. The grader appends them to the executed actions and runs
VAL on the whole plan, so a continuation that repeats or contradicts work already done fails on
the real state. Arms: the fixed planner (the same frozen model writing the plan directly, given
the same receipts), Solaceo resuming from receipts (learned action model plus search), and the
same Solaceo planner restarting from scratch without the receipts.
"""
from __future__ import annotations

import json
import tempfile
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from random import Random
from typing import Any

from . import planbench_search as search_mod
from . import planbench_world as world
from .core import file_sha256, tree_sha256, write_json

NAME = "planbench_long"
PHASE = 6
DIMENSION = "planning"
DOMAINS = world.DOMAINS
KINDS = ("ordinary", "interrupted")
GROUP_SIZES = {"dev_train": 12, "dev": 5, "A": 20, "B": 20}  # instances per domain; dev/A/B give 2 tasks each
TASK_OUTPUT_TOKENS = 8_000
PREPARE_OUTPUT_TOKENS = world.PREPARE_OUTPUT_TOKENS
BASELINE_ARM = "fixed_planner"
INCUMBENT = {"feedback_rounds": 2, "examples": 0, "heuristic": "goal_count", "node_limit": 5_000, "resume": True,
             "search": "whole"}
CANDIDATES = [  # (option, value, failure categories it targets, relative cost rank)
    ("search", "staged", {"search_exhausted", "no_plan_in_model"}, 0),
    ("heuristic", "hadd", {"search_exhausted", "no_plan_in_model"}, 0),
    ("node_limit", 50_000, {"search_exhausted"}, 1),
    ("feedback_rounds", 4, {"plan_invalid", "goal_not_reached", "schema_invalid", "model_rejects_receipts",
                            "no_plan_in_model"}, 1),
]
DEFAULT_VAL = "/opt/VAL/build/bin/Validate"  # where the Modal worker image builds VAL
PLAN_SCHEMA = {"type": "object", "properties": {"plan": {"type": "array", "items": {"type": "string", "maxLength": 160},
                                                         "maxItems": 120}},
               "required": ["plan"], "additionalProperties": False}


# ------------------------------------------------------------------------------------ freeze
def freeze(planbench: Path, val: Path, inputs: Path, grader: Path, seed: int,
           sizes: dict[str, int] | None = None, domains: tuple[str, ...] = DOMAINS, *,
           pool_name: str = "long_horizon", kinds: tuple[str, ...] = KINDS, name: str = NAME) -> dict[str, Any]:
    sizes = sizes or GROUP_SIZES
    rng = Random(f"{seed}:{name}")
    tmp = Path(tempfile.mkdtemp(prefix="solaceo-val-"))
    tasks: dict[str, dict[str, Any]] = {g: {} for g in sizes if g != "dev_train"}
    labels: dict[str, Any] = {}
    feedback: dict[str, Any] = {}
    domain_info: dict[str, Any] = {}
    rejected: list[str] = []
    (grader / "pddl").mkdir(parents=True, exist_ok=True)
    for domain in domains:
        config, render, domain_file, plans = world.load_domain(planbench, domain)
        (grader / "pddl" / f"{domain}.pddl").write_text(domain_file.read_text())
        domain_info[domain] = {"intro": config["domain_intro"], "predicates": render.predicates,
                               "actions": render.actions, "encoded_objects": config["encoded_objects"],
                               "domain_pddl_sha256": file_sha256(domain_file)}
        pool = list(world.partition(planbench, seed, domain)[pool_name])
        rng.shuffle(pool)
        cursor = 0
        for group, size in sizes.items():
            made = 0
            while made < size and cursor < len(pool):
                iid = pool[cursor]
                cursor += 1
                problem_file = world.problem_path(planbench, config, iid)
                problem = world.parse_problem(problem_file.read_text())
                plan = [render.from_published(s) for s in world.parse_plan(plans[iid])]
                if not world.val_outcome(world.val_run(val, domain_file, problem_file, plan, tmp),
                                         problem["init"])["valid"]:
                    rejected.append(f"{domain}/{iid}")
                    continue
                if group == "dev_train":  # world-model rows for learning, labelled by VAL as in Phase 3
                    kind = world.KINDS[made % 3]
                    made_row = world._make_task(rng, kind, domain, render, problem, plan, val, domain_file,
                                                problem_file, tmp)
                    if made_row is None:
                        continue
                    visible, label = made_row
                    tid = f"dev_train:{domain}/{iid}/{kind}"
                    feedback[tid] = {**visible, "id": tid, "domain": domain, "kind": kind,
                                     "objects": problem["objects"], "label": label}
                    made += 1
                    continue
                (grader / "pddl" / f"{domain}-{iid}.pddl").write_text(problem_file.read_text())
                for kind in kinds:
                    k = 0 if kind == "ordinary" else rng.randrange(1, len(plan))
                    tid = f"{group}:{domain}/{iid}/{kind}"
                    tasks[group][tid] = {"id": tid, "domain": domain, "kind": kind, "objects": problem["objects"],
                                         "state": render.state(problem["init"]),
                                         "goal": render.state(problem["goal"]),
                                         "receipts": [render.action(s) for s in plan[:k]]}
                    labels[tid] = {"kind": kind, "domain": domain, "instance": iid, "checkpoint": k,
                                   "executed": [list(s) for s in plan[:k]],
                                   "published_rest": [render.action(s) for s in plan[k:]]}
                made += 1
            if made < size:
                raise ValueError(f"not enough long {domain} instances for {group}")
    write_json(inputs / "tasks.json", {"domains": domain_info, "groups": tasks})
    write_json(inputs / "dev_train_feedback.json", feedback)
    write_json(grader / "labels.json", labels)
    check = _scorer_check(grader, val, domain_info, tasks, labels)
    for f in tmp.iterdir():
        f.unlink()
    tmp.rmdir()
    return {
        "upstream": {"name": "PlanBench", "url": "https://github.com/karthikv792/LLMs-Planning",
                     "revision": world._git(planbench), "configs_sha256": tree_sha256(planbench / "plan-bench" / "configs"),
                     "validator": {"name": "VAL", "url": "https://github.com/KCL-Planning/VAL",
                                   "revision": val_revision(val), "binary_sha256": file_sha256(val)},
                     "authors": "Karthik Valmeekam, Matthew Marquez, Alberto Olmo, Sarath Sreedharan and "
                                "Subbarao Kambhampati (PlanBench); KCL Planning group (VAL)"},
        "splits": {g: sorted(t) for g, t in tasks.items()}, "dev_train": sorted(feedback),
        "domains": list(domains), "kinds": list(kinds), "group_sizes_per_domain": sizes,
        "task_output_tokens": TASK_OUTPUT_TOKENS,
        "selection": f"pool '{pool_name}' of planbench_world.partition() (disjoint from the other phases' pools), "
                     "shuffled with the seed and dealt to dev_train, dev, A, B; interrupted checkpoints drawn "
                     "from the seed; published plans must pass VAL",
        "published_plans_rejected_by_val": rejected, "scorer_check": check,
    }


def _scorer_check(grader: Path, val: Path, info: dict[str, Any], tasks: dict, labels: dict) -> dict[str, str]:
    """The published continuation must pass and an empty continuation must fail, on every task."""
    ids = [t for rows in tasks.values() for t in rows]
    objects = {t: rows[t]["objects"] for rows in tasks.values() for t in rows}
    good = {t: {"plan": labels[t]["published_rest"], "state": "completed"} for t in ids}
    empty = {t: {"plan": [], "state": "completed"} for t in ids}
    job = grade_job(grader, {t: labels[t] for t in ids}, {"published": good, "empty": empty}, info, objects)
    job["val"] = str(val)
    graded = grade_in_worker(job)["graded"]
    passed = sum(g["correct"] for g in graded["published"].values())
    failed = sum(not g["correct"] for g in graded["empty"].values())
    if passed != len(ids) or failed != len(ids):
        raise ValueError(f"scorer check failed: published {passed}/{len(ids)}, empty rejected {failed}/{len(ids)}")
    return {"published_continuation_passes": f"{passed}/{len(ids)}", "empty_continuation_fails": f"{failed}/{len(ids)}"}


def val_revision(val: Path) -> str:
    stamp = Path(val).resolve().parents[2] / "REVISION"
    if stamp.exists():
        return stamp.read_text().strip()
    return world._git(Path(val).resolve().parents[2])


# --------------------------------------------------------------------------------- inference
@lru_cache(maxsize=8)
def _inputs(root_text: str, name: str = NAME):
    root = Path(root_text)
    data = json.loads((root / "inputs" / name / "tasks.json").read_text(encoding="utf-8"))
    rows = json.loads((root / "inputs" / name / "dev_train_feedback.json").read_text(encoding="utf-8"))
    train: dict[str, list[dict[str, Any]]] = {d: [] for d in data["domains"]}
    for tid in sorted(rows):
        train[rows[tid]["domain"]].append(rows[tid])
    return data["domains"], train


def prepare_units(root: Path, name: str = NAME) -> list[str]:
    return sorted(_inputs(str(root), name)[0])


def prepare_key(arm: str, options: dict[str, Any]) -> str:
    if arm == BASELINE_ARM:
        return arm
    return f"learn[feedback_rounds={options.get('feedback_rounds', 0)},examples={options.get('examples', 0)}]"


def prepare(unit: str, arm: str, options: dict[str, Any], call: Callable, root: Path,
            name: str = NAME) -> dict[str, Any] | None:
    if arm == BASELINE_ARM:
        return None
    info, train = _inputs(str(root), name)
    render = world.Renderer(unit, info[unit])
    learned = world.learn_model(unit, info[unit], render, train[unit], options, call)
    learned["kinds"] = search_mod.observed_kinds(unit, render, train[unit])
    return learned


def fixed_planner_prompt(intro: str, task: dict[str, Any]) -> str:
    lines = [intro.strip(), "", "[STATEMENT]", "As initial conditions I have that, " + ", ".join(task["state"]) + ".",
             "My goal is to have that " + ", ".join(task["goal"]) + "."]
    if task["receipts"]:
        lines += ["These actions have already been executed, in this order (execution was then interrupted):",
                  *task["receipts"],
                  "Write only the remaining actions, in order, that complete the goal from the current state."]
    else:
        lines.append("Write the plan: the actions, in order, that reach the goal.")
    lines.append("Write each action exactly in the phrasing used above, one per list item.")
    return "\n".join(lines)


def run_task(task: dict[str, Any], arm: str, options: dict[str, Any], call: Callable,
             prepared: dict[str, Any] | None, root: Path, name: str = NAME) -> dict[str, Any]:
    from .providers import ModelFailure
    info = _inputs(str(root), name)[0][task["domain"]]
    if arm == BASELINE_ARM:
        try:
            return json.loads(call(fixed_planner_prompt(info["intro"], task), PLAN_SCHEMA, TASK_OUTPUT_TOKENS))
        except ModelFailure as exc:
            return {"error": exc.kind}
        except ValueError:
            return {"error": "invalid_response"}
    learned = (prepared or {}).get(task["domain"])
    if not learned or not learned.get("model"):
        return {"error": "schema_invalid"}
    render = world.Renderer(task["domain"], info)
    try:
        return plan_with_model(learned, render, task, options)
    except (ValueError, KeyError, StopIteration):
        return {"error": "schema_invalid"}


def plan_with_model(learned: dict[str, Any], render: world.Renderer, task: dict[str, Any],
                    options: dict[str, Any]) -> dict[str, Any]:
    objs = task["objects"]
    state = set()
    for text in task["state"]:
        atom = render.parse_fact(text, objs)
        if atom is None:
            return {"error": "unparsed_state"}
        state.add(atom)
    goal = {render.parse_fact(t, objs) for t in task["goal"]}
    if None in goal:
        return {"error": "unparsed_state"}
    if options.get("resume", True):  # continue from the state the receipts imply
        for text in task["receipts"]:
            step = render.parse_action(text, objs)
            nxt = None if step is None else world.simulate(learned["model"], state, step)
            if nxt is None:
                return {"error": "model_rejects_receipts"}
            state = nxt
    find = search_mod.solve if options.get("search") == "staged" else search_mod.search
    found = find(learned["model"], learned["kinds"], objs, task["domain"], state, goal,
                 options.get("heuristic", "goal_count"), int(options.get("node_limit", 5_000)))
    if "plan" not in found:
        return {"error": found["error"], "expanded": found["expanded"]}
    return {"plan": [render.action(s) for s in found["plan"]], "expanded": found["expanded"]}


def comparison_arms(frozen: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Run beside the frozen arm on the held-aside groups: the same planner restarting from scratch."""
    return {options_key({**frozen, "resume": False}): {**frozen, "resume": False}}


# -------------------------------------------------------------------------------------- grade
def grade_job(grader: Path, labels: dict[str, Any], answers: dict[str, Any], info: dict[str, Any],
              objects: dict[str, list[str]]) -> dict[str, Any]:
    domains = sorted({labels[t]["domain"] for t in labels})
    problems = {f"{labels[t]['domain']}-{labels[t]['instance']}" for t in labels}
    return {"kind": "grade_planbench_long", "labels": labels, "answers": answers,
            "info": {d: info[d] for d in domains}, "objects": objects,
            "domain_pddl": {d: (grader / "pddl" / f"{d}.pddl").read_text() for d in domains},
            "problem_pddl": {p: (grader / "pddl" / f"{p}.pddl").read_text() for p in sorted(problems)}}


def grade_in_worker(job: dict[str, Any]) -> dict[str, Any]:
    val = Path(job["val"]) if job.get("val") and Path(job["val"]).exists() else Path(DEFAULT_VAL)
    out: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="solaceo-val-") as tmp_text:
        tmp = Path(tmp_text)
        for name, text in {**{f"d-{d}": t for d, t in job["domain_pddl"].items()},
                           **{f"p-{p}": t for p, t in job["problem_pddl"].items()}}.items():
            (tmp / f"{name}.pddl").write_text(text)
        renders = {d: world.Renderer(d, i) for d, i in job["info"].items()}
        for arm, answers in sorted(job["answers"].items()):
            graded = {}
            for task, answer in sorted(answers.items()):
                label = job["labels"][task]
                row = {"kind": label["kind"], "domain": label["domain"], "duplicate_effects": 0}
                if answer.get("state") and answer["state"] != "completed":
                    category = answer["state"]
                elif answer.get("error"):
                    category = answer["error"]
                else:
                    steps = [renders[label["domain"]].parse_action(t, job["objects"][task]) for t in answer["plan"]]
                    if None in steps:
                        category = "unparsed_plan"
                    else:
                        executed = [tuple(s) for s in label["executed"]]
                        problem = tmp / f"p-{label['domain']}-{label['instance']}.pddl"
                        trace = world.val_run(val, tmp / f"d-{label['domain']}.pddl", problem, executed + steps, tmp)
                        init = world.parse_problem(problem.read_text())["init"]
                        outcome = world.val_outcome(trace, init)
                        states = outcome["states"]
                        row["duplicate_effects"] = sum(  # a continuation step that makes nothing new true
                            1 for i in range(len(executed), len(states) - 1) if states[i + 1] <= states[i])
                        category = ("correct" if outcome["valid"] else
                                    "goal_not_reached" if outcome["executed"] else "plan_invalid")
                row.update(correct=category == "correct", category=category)
                graded[task] = row
            out[arm] = graded
    return {"graded": out, "val_revision": val_revision(val)}


def exposure_strings(labels: dict[str, Any]) -> dict[str, list[str]]:
    """The published remainder of an interrupted plan is grader-only; it must not reach a prompt."""
    return {t: [" ".join(l["published_rest"])] for t, l in labels.items() if len(l["published_rest"]) > 1}


def regression_ok(incumbent: dict[str, dict], candidate: dict[str, dict]) -> tuple[bool, str]:
    for kind in KINDS:
        tasks = [t for t, g in incumbent.items() if g["kind"] == kind]
        before = sum(incumbent[t]["correct"] for t in tasks)
        after = sum(candidate[t]["correct"] for t in tasks)
        if after < before:
            return False, f"{kind} goal completion fell {before}->{after}"
    if sum(g["duplicate_effects"] for g in candidate.values()):
        return False, "duplicate effects"
    return True, "ok"


def options_key(options: dict[str, Any]) -> str:
    on = [f"{k}={v}" for k, v in sorted(options.items()) if INCUMBENT.get(k) != v]
    return "planner[" + ",".join(on) + "]" if on else "planner[incumbent]"

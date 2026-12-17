"""Phase 3 world-model track: PlanBench domains, outcomes from the VAL plan validator.

Each task gives the domain description, an initial state and an executed action prefix in
PlanBench's natural-language rendering, then asks one of three questions:

* ``legal``: may this action be applied now?
* ``transition``: which facts become true and which become false if this action is applied?
* ``goal``: does this action sequence reach the stated goal?

Every label comes from VAL (KCL-Planning/VAL), run at freeze time on the published PDDL domain,
instance and action sequence. The direct arm answers each task with one model call. The Solaceo
arm learns a symbolic action model (preconditions, add and delete lists) from the domain
description, corrects it with prediction errors on development-train instances only, freezes it,
and then answers held-aside tasks with a deterministic simulator and no further model calls.
"""
from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from random import Random
from typing import Any

from .core import file_sha256, tree_sha256, write_json

NAME = "planbench_world"
PHASE = 3
DIMENSION = "causal_reasoning"
DOMAINS = ("blocksworld", "logistics", "depots")
KINDS = ("legal", "transition", "goal")
GROUP_SIZES = {"dev_train": 24, "dev": 15, "A": 30, "B": 30}  # per domain; dev/A/B split evenly by kind
TASK_OUTPUT_TOKENS = 6_000
BASELINE_ARM = "direct"
INCUMBENT = {"feedback_rounds": 2, "examples": 0}
CANDIDATES = [  # (option, value, failure categories it targets, relative cost rank)
    ("feedback_rounds", 4, {"wrong_legal", "wrong_transition", "wrong_goal", "unparsed_state"}, 1),
    ("examples", 2, {"wrong_transition", "wrong_legal", "schema_invalid"}, 0),
]
SCHEMA_TOKENS = 6_000
PREPARE_OUTPUT_TOKENS = SCHEMA_TOKENS * 5  # one draft plus at most four corrections, per domain
SIMULATOR_NOTE = ("The Solaceo arm parses PlanBench's own natural-language templates (configs/*.yaml) "
                  "deterministically; only the action model is learned.")

ANSWER = {
    "legal": {"type": "object", "properties": {"legal": {"type": "boolean"}}, "required": ["legal"],
              "additionalProperties": False},
    "goal": {"type": "object", "properties": {"reached": {"type": "boolean"}}, "required": ["reached"],
             "additionalProperties": False},
    "transition": {"type": "object", "properties": {
        "added": {"type": "array", "items": {"type": "string", "maxLength": 120}},
        "deleted": {"type": "array", "items": {"type": "string", "maxLength": 120}}},
        "required": ["added", "deleted"], "additionalProperties": False},
}
ATOM_TEXT = {"type": "string", "maxLength": 80}
SCHEMA = {"type": "object", "properties": {"actions": {"type": "array", "items": {
    "type": "object", "properties": {
        "name": {"type": "string", "maxLength": 40},
        "parameters": {"type": "array", "items": {"type": "string", "maxLength": 10}},
        "preconditions": {"type": "array", "items": ATOM_TEXT},
        "add": {"type": "array", "items": ATOM_TEXT},
        "delete": {"type": "array", "items": ATOM_TEXT}},
    "required": ["name", "parameters", "preconditions", "add", "delete"], "additionalProperties": False}}},
    "required": ["actions"], "additionalProperties": False}


# ------------------------------------------------------------------------- PDDL and rendering
def _sexprs(text: str) -> list:
    text = re.sub(r";[^\n]*", "", text).lower()
    tokens = re.findall(r"\(|\)|[^\s()]+", text)
    stack: list[list] = [[]]
    for tok in tokens:
        if tok == "(":
            stack.append([])
        elif tok == ")":
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(tok)
    return stack[0]


def parse_problem(text: str) -> dict[str, Any]:
    (problem,) = _sexprs(text)
    out: dict[str, Any] = {"objects": [], "init": set(), "goal": set()}
    for part in problem[2:]:
        if part[0] == ":objects":
            out["objects"] = [t for t in part[1:] if t != "-" and not _is_type_after_dash(part, t)]
        elif part[0] == ":init":
            out["init"] = {tuple(atom) for atom in part[1:]}
        elif part[0] == ":goal":
            body = part[1]
            atoms = body[1:] if body[0] == "and" else [body]
            out["goal"] = {tuple(atom) for atom in atoms}
    return out


def _is_type_after_dash(part: list, token: str) -> bool:
    idx = [i for i, t in enumerate(part) if t == token]
    return any(i > 0 and part[i - 1] == "-" for i in idx)


def parse_plan(text: str) -> list[tuple[str, ...]]:
    return [tuple(step) for step in _sexprs(text)]


def gold_model(domain_text: str, rendered: dict[str, str]) -> dict[str, Any]:
    """The published PDDL actions in the learned-model format (scorer check only, never shown to an arm)."""
    (domain,) = _sexprs(domain_text)
    actions = []
    for part in domain[2:]:
        if part[0] != ":action":
            continue
        fields = dict(zip(part[2::2], part[3::2]))
        params = [t[1:] for t in fields[":parameters"] if t.startswith("?")]

        def atoms(body: list) -> list[list]:
            if not body:
                return []
            return [a for item in (body[1:] if body[0] == "and" else [body]) for a in [item]]

        def text(atom: list) -> str:
            return f"{atom[0]}({','.join(a.lstrip('?') for a in atom[1:])})"

        pre = [text(a) for a in atoms(fields.get(":precondition", [])) if a[0] != "not" and rendered.get(a[0])]
        effects = atoms(fields.get(":effect", []))
        add = [text(a) for a in effects if a[0] != "not" and rendered.get(a[0])]
        delete = [text(a[1]) for a in effects if a[0] == "not" and rendered.get(a[1][0])]
        actions.append({"name": part[1], "parameters": params, "preconditions": pre, "add": add, "delete": delete})
    return {"actions": actions}


class Renderer:
    """PlanBench's natural-language templates, used both to render tasks and to parse answers."""

    def __init__(self, domain: str, config: dict[str, Any]):
        self.domain = domain
        self.config = config
        self.predicates = {k.lower(): v for k, v in config["predicates"].items()}
        self.actions = {k.lower(): v for k, v in config["actions"].items()}

    def obj(self, name: str) -> str:
        enc = self.config["encoded_objects"]
        if self.domain == "blocksworld":
            return enc[name]
        if self.domain == "logistics":
            if name[0] == "l":
                return enc["l"].format(*name[1:].split("-"))
            return enc[name[0]].format(name[1:])
        prefix = re.match(r"[a-z]+", name).group(0)
        return enc[prefix].format(name[len(prefix):])

    def from_published(self, step: tuple[str, ...]) -> tuple[str, ...]:
        """PlanBench's blocksworld plans name blocks by colour; the PDDL instances use letters."""
        if self.domain != "blocksworld":
            return step
        colours = {v.split()[0]: k for k, v in self.config["encoded_objects"].items()}
        return (step[0], *[colours.get(a, a) for a in step[1:]])

    def fact(self, atom: tuple[str, ...]) -> str | None:
        template = self.predicates.get(atom[0], "")
        if not template:
            return None
        return template.format(*[self.obj(a) for a in atom[1:]])

    def action(self, step: tuple[str, ...]) -> str:
        return self.actions[step[0]].format(*[self.obj(a) for a in step[1:]])

    def state(self, atoms: set[tuple[str, ...]]) -> list[str]:
        return sorted(f for f in (self.fact(a) for a in atoms) if f)

    # -- parsing (Solaceo's deterministic reader and the grader's answer normalizer)
    def _patterns(self, objects: list[str], templates: dict[str, str]) -> list[tuple[str, re.Pattern]]:
        names = {self.obj(o): o for o in objects}
        alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
        out = []
        for key, template in templates.items():
            if not template:
                continue
            body = re.escape(template).replace(r"\{\}", f"({alt})")
            out.append((key, re.compile(rf"^\s*{body}\s*\.?\s*$", re.IGNORECASE)))
        self._names = {n.lower(): o for n, o in names.items()}
        return out

    def parse_fact(self, text: str, objects: list[str]) -> tuple[str, ...] | None:
        for key, pattern in self._patterns(objects, self.predicates):
            m = pattern.match(text.strip().lower())
            if m:
                return (key, *[self._names[g.lower()] for g in m.groups()])
        return None

    def parse_action(self, text: str, objects: list[str]) -> tuple[str, ...] | None:
        """Logistics renders load-truck and load-airplane (and the unloads) with one phrase; as in
        PlanBench's own parser, the vehicle's name decides (an action named ...-airplane wants an airplane)."""
        found = []
        for key, pattern in self._patterns(objects, self.actions):
            m = pattern.match(text.strip().lower())
            if m:
                found.append((key, *[self._names[g.lower()] for g in m.groups()]))
        if len(found) > 1:
            def fits(step: tuple[str, ...]) -> bool:
                word = step[0].rsplit("-", 1)[-1]
                return any(word in self.obj(a).lower() for a in step[1:])
            found.sort(key=lambda step: not fits(step))
        return found[0] if found else None


# --------------------------------------------------------------------------------------- VAL
def val_run(val: Path, domain_file: Path, problem_file: Path, steps: list[tuple[str, ...]], tmp: Path) -> str:
    plan = tmp / "plan.txt"
    plan.write_text("".join("(" + " ".join(s) + ")\n" for s in steps))
    proc = subprocess.run([str(val), "-v", str(domain_file), str(problem_file), str(plan)],
                          capture_output=True, text=True, timeout=60, check=False)
    return proc.stdout.lower()


def val_outcome(output: str, init: set[tuple[str, ...]]) -> dict[str, Any]:
    """Executability, goal and the state after each step, from VAL's verbose trace."""
    state = set(init)
    states = [set(state)]
    for block in output.split("checking next happening")[1:]:
        dels = {tuple(m.split()) for m in re.findall(r"deleting \(([^)]*)\)", block)}
        adds = {tuple(m.split()) for m in re.findall(r"adding \(([^)]*)\)", block)}
        state = (state - dels) | adds
        states.append(set(state))
    lines = {line.strip() for line in output.splitlines()}  # "plan validation details" is a header, not a verdict
    return {"executed": "plan executed successfully - checking goal" in lines, "valid": "plan valid" in lines,
            "states": states}


# ------------------------------------------------------------------------------------ freeze
LONG_FRACTION = 0.25  # longest published plans per domain go to Phase 6


def load_domain(planbench: Path, domain: str) -> tuple[dict[str, Any], Renderer, Path, dict[int, str]]:
    import yaml  # PlanBench's configs are YAML
    root = planbench / "plan-bench"
    config = yaml.safe_load((root / "configs" / f"{domain}.yaml").read_text())
    plans = {row["instance_id"]: row["ground_truth_plan"] for row in
             json.loads((root / "prompts" / domain / "task_1_plan_generation.json").read_text())["instances"]}
    return config, Renderer(domain, config), root / "instances" / config["domain_file"], plans


def problem_path(planbench: Path, config: dict[str, Any], iid: int) -> Path:
    return planbench / "plan-bench" / "instances" / config["instance_dir"] / config["instances_template"].format(iid)


def partition(planbench: Path, seed: int, domain: str) -> dict[str, list[int]]:
    """Disjoint PlanBench instance pools for Phases 3, 5 and 6, identical in every track's freeze.

    Per domain the longest published plans (top quarter, ties by id) form the Phase 6 pool; the
    rest are shuffled with the campaign seed and dealt alternately to Phases 3 and 5."""
    plans = load_domain(planbench, domain)[3]
    by_length = sorted(plans, key=lambda iid: (len(parse_plan(plans[iid])), iid))
    cut = len(by_length) - max(1, int(len(by_length) * LONG_FRACTION))
    rest = sorted(by_length[:cut])
    Random(f"{seed}:{domain}").shuffle(rest)
    return {"world_model": rest[0::2], "research": rest[1::2], "long_horizon": sorted(by_length[cut:])}


def freeze(planbench: Path, val: Path, inputs: Path, grader: Path, seed: int,
           sizes: dict[str, int] | None = None, domains: tuple[str, ...] = DOMAINS) -> dict[str, Any]:
    rng = Random(seed)
    sizes = sizes or GROUP_SIZES
    root = planbench / "plan-bench"
    tmp = grader / "_val"
    tmp.mkdir(parents=True, exist_ok=True)
    tasks: dict[str, dict[str, Any]] = {g: {} for g in sizes}
    labels: dict[str, Any] = {}
    feedback: dict[str, Any] = {}
    domain_info: dict[str, Any] = {}
    rejected: list[str] = []
    for domain in domains:
        config, render, domain_file, plans = load_domain(planbench, domain)
        ids = partition(planbench, seed, domain)["world_model"]
        domain_info[domain] = {"intro": config["domain_intro"], "predicates": render.predicates,
                               "actions": render.actions, "encoded_objects": config["encoded_objects"],
                               "domain_pddl_sha256": file_sha256(domain_file)}
        cursor = 0
        for group, size in sizes.items():
            made = 0
            while made < size and cursor < len(ids):
                iid = ids[cursor]
                cursor += 1
                problem_file = root / "instances" / config["instance_dir"] / config["instances_template"].format(iid)
                problem = parse_problem(problem_file.read_text())
                plan = [render.from_published(step) for step in parse_plan(plans[iid])]
                if len(plan) < 2:
                    continue
                if not val_outcome(val_run(val, domain_file, problem_file, plan, tmp), problem["init"])["valid"]:
                    rejected.append(f"{domain}/{iid}")  # the published plan must itself pass VAL
                    continue
                kind = KINDS[made % 3]
                task = _make_task(rng, kind, domain, render, problem, plan, val, domain_file, problem_file, tmp)
                if task is None:
                    continue
                visible, label = task
                tid = f"{group}:{domain}/{iid}/{kind}"
                visible.update(id=tid, domain=domain, kind=kind, objects=problem["objects"])
                if group == "dev_train":
                    feedback[tid] = {**visible, "label": label}
                else:
                    tasks[group][tid] = visible
                    labels[tid] = {"kind": kind, "domain": domain, **label}
                made += 1
            if made < size:
                raise ValueError(f"not enough {domain} instances for {group}")
    for f in tmp.iterdir():
        f.unlink()
    tmp.rmdir()
    agreement = _scorer_check(root, domains, domain_info, tasks, labels, feedback)
    write_json(inputs / "tasks.json", {"domains": domain_info, "groups": {g: t for g, t in tasks.items() if g != "dev_train"}})
    write_json(inputs / "dev_train_feedback.json", feedback)  # development labels: visible by design
    write_json(grader / "labels.json", labels)
    return {
        "upstream": {"name": "PlanBench", "url": "https://github.com/karthikv792/LLMs-Planning",
                     "revision": _git(planbench), "configs_sha256": tree_sha256(root / "configs"),
                     "validator": {"name": "VAL", "url": "https://github.com/KCL-Planning/VAL",
                                   "revision": _git(val.parents[2]), "binary_sha256": file_sha256(val)},
                     "authors": "Karthik Valmeekam, Matthew Marquez, Alberto Olmo, Sarath Sreedharan and "
                                "Subbarao Kambhampati (PlanBench); KCL Planning group (VAL)"},
        "splits": {g: sorted(t) for g, t in tasks.items() if g != "dev_train"},
        "dev_train": sorted(feedback), "domains": list(domains), "kinds": list(KINDS),
        "group_sizes_per_domain": sizes, "task_output_tokens": TASK_OUTPUT_TOKENS,
        "selection": "Phase 3 pool of partition() (disjoint from Phases 5 and 6), dealt to dev_train, dev, A, B "
                     "in order; kinds cycle "
                     "legal/transition/goal; every label from VAL -v on the published PDDL",
        "simulator_note": SIMULATOR_NOTE, "published_plans_rejected_by_val": rejected,
        "scorer_check": agreement,
    }


def _scorer_check(root: Path, domains, domain_info, tasks, labels, feedback) -> dict[str, Any]:
    """The published PDDL actions, run through this track's reader, simulator and grader, must agree
    with VAL on every task; otherwise the track cannot tell a wrong world model from a broken scorer."""
    import yaml
    total, agree = 0, 0
    for domain in domains:
        config = yaml.safe_load((root / "configs" / f"{domain}.yaml").read_text())
        info = domain_info[domain]
        gold = gold_model((root / "instances" / config["domain_file"]).read_text(), info["predicates"])
        render = Renderer(domain, info)
        answers = {tid: predict(gold, render, task) for group, rows in tasks.items() for tid, task in rows.items()
                   if task["domain"] == domain}
        graded = grade_in_worker({"labels": {t: labels[t] for t in answers}, "answers": {"gold": answers}})["gold"]
        train = [row for row in feedback.values() if row["domain"] == domain]
        total += len(graded) + len(train)
        agree += sum(g["correct"] for g in graded.values()) + sum(_matches(predict(gold, render, r), r) for r in train)
    if agree != total:
        raise ValueError(f"scorer check failed: the published action model agrees with VAL on {agree}/{total}")
    return {"published_model_agrees_with_val": f"{agree}/{total}"}


def _git(path: Path) -> str:
    return subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


def _make_task(rng: Random, kind: str, domain: str, render: Renderer, problem: dict, plan: list, val: Path,
               domain_file: Path, problem_file: Path, tmp: Path):
    init = problem["init"]
    goal_text = render.state(problem["goal"])
    if kind == "goal":
        want = rng.random() < 0.5
        cut = len(plan) if want else rng.randrange(1, len(plan))
        seq = plan[:cut]
        out = val_outcome(val_run(val, domain_file, problem_file, seq, tmp), init)
        if not out["executed"]:
            return None
        return ({"state": render.state(init), "goal": goal_text, "prefix": [], "sequence": [render.action(s) for s in seq]},
                {"reached": out["valid"], "sequence": [list(s) for s in seq]})
    k = rng.randrange(0, len(plan))
    prefix = plan[:k]
    if kind == "transition":
        action = plan[k]
    else:
        want_legal = rng.random() < 0.5
        choices = [plan[k]] if want_legal else [s for i, s in enumerate(plan) if i != k and s != plan[k]]
        if not choices:
            return None
        action = rng.choice(choices)
    out = val_outcome(val_run(val, domain_file, problem_file, prefix + [action], tmp), init)
    before = val_outcome(val_run(val, domain_file, problem_file, prefix, tmp), init)
    if not before["executed"] and prefix:
        return None
    visible = {"state": render.state(init), "goal": goal_text, "prefix": [render.action(s) for s in prefix],
               "action": render.action(action)}
    if kind == "legal":
        return visible, {"legal": out["executed"], "action": list(action), "prefix_len": k}
    if not out["executed"]:
        return None
    pre, post = before["states"][-1], out["states"][-1]
    added = sorted(f for f in (render.fact(a) for a in post - pre) if f)
    deleted = sorted(f for f in (render.fact(a) for a in pre - post) if f)
    return visible, {"added": [list(a) for a in sorted(post - pre) if render.fact(a)],
                     "deleted": [list(a) for a in sorted(pre - post) if render.fact(a)],
                     "added_text": added, "deleted_text": deleted}


# --------------------------------------------------------------------------------- inference
def _situation(task: dict[str, Any]) -> str:
    lines = ["[STATEMENT]", "As initial conditions I have that, " + ", ".join(task["state"]) + "."]
    if task["kind"] == "goal":
        lines.append("My goal is to have that " + ", ".join(task["goal"]) + ".")
        lines += ["I execute the following action sequence:", *task["sequence"]]
        lines.append("Question: after executing the whole sequence, is the goal reached?")
        return "\n".join(lines)
    if task["prefix"]:
        lines += ["I have executed the following action sequence:", *task["prefix"]]
    else:
        lines.append("I have not executed any action yet.")
    if task["kind"] == "legal":
        lines.append(f"Question: can I now execute this action: {task['action']}?")
    else:
        lines.append(f"Question: I now execute this action: {task['action']}. Which facts become true that "
                     "were not true before, and which facts that were true become false? Write each fact "
                     "with exactly the phrasing used in the initial conditions.")
    return "\n".join(lines)


def direct_prompt(intro: str, task: dict[str, Any]) -> str:
    return intro.strip() + "\n\n" + _situation(task)


def schema_prompt(domain: str, info: dict[str, Any], feedback: list[str], examples: list[str]) -> str:
    preds = "\n".join(f"- {k}: \"{v}\"" for k, v in sorted(info["predicates"].items()) if v)
    acts = "\n".join(f"- {k}: \"{v}\"" for k, v in sorted(info["actions"].items()))
    parts = [info["intro"].strip(),
             "Write a symbolic action model for this domain. Facts are predicate(arg1,arg2,...) using only "
             "these predicates; each {} in a phrase is one argument, in order:", preds,
             "Actions, with their phrasing; each {} is one parameter, in order:", acts,
             "For every action give its name exactly as listed, parameter names (one per {}), the "
             "preconditions that must all hold, and the facts it adds and deletes, written over the "
             "parameter names, e.g. clear(x). Use only the listed predicates."]
    if examples:
        parts += ["Worked examples from this domain:", *examples]
    if feedback:
        parts += ["Your previous model made these prediction errors on development examples. Fix the model:",
                  *feedback]
    return "\n\n".join(parts)


def _atom(text: str, binding: dict[str, str]) -> tuple[str, ...]:
    m = re.fullmatch(r"\s*([a-z][a-z0-9_-]*)\s*\(\s*([^)]*)\)\s*", text.strip().lower())
    if not m:
        raise ValueError(f"bad atom {text!r}")
    args = [a.strip() for a in m.group(2).split(",") if a.strip()]
    return (m.group(1), *[binding[a] for a in args])


def simulate(model: dict[str, Any], state: set, step: tuple[str, ...]) -> set | None:
    """Apply one grounded action; None when a precondition fails. Raises on a malformed model."""
    action = next((a for a in model["actions"] if a["name"].lower() == step[0]), None)
    if action is None or len(action["parameters"]) != len(step) - 1:
        raise ValueError(f"model lacks action {step[0]}")
    binding = {p.lower(): o for p, o in zip(action["parameters"], step[1:])}
    pre = {_atom(a, binding) for a in action["preconditions"]}
    if not pre <= state:
        return None
    return (state - {_atom(a, binding) for a in action["delete"]}) | {_atom(a, binding) for a in action["add"]}


def predict(model: dict[str, Any], render: Renderer, task: dict[str, Any]) -> dict[str, Any]:
    objs = task["objects"]
    state = set()
    for text in task["state"]:
        atom = render.parse_fact(text, objs)
        if atom is None:
            return {"error": "unparsed_state"}
        state.add(atom)
    steps = task["sequence"] if task["kind"] == "goal" else task["prefix"]
    for text in steps:
        step = render.parse_action(text, objs)
        if step is None:
            return {"error": "unparsed_state"}
        nxt = simulate(model, state, step)
        if nxt is None:
            if task["kind"] == "goal":
                return {"reached": False}
            return {"error": "prefix_not_executable"}
        state = nxt
    if task["kind"] == "goal":
        goal = {render.parse_fact(t, objs) for t in task["goal"]}
        return {"reached": None not in goal and goal <= state}
    step = render.parse_action(task["action"], objs)
    after = simulate(model, state, step)
    if task["kind"] == "legal":
        return {"legal": after is not None}
    if after is None:
        return {"added": [], "deleted": [], "note": "model says inapplicable"}
    return {"added": sorted(f for f in (render.fact(a) for a in after - state) if f),
            "deleted": sorted(f for f in (render.fact(a) for a in state - after) if f)}


def _matches(pred: dict[str, Any], row: dict[str, Any]) -> bool:
    label = row["label"]
    if row["kind"] == "legal":
        return pred.get("legal") == label["legal"]
    if row["kind"] == "goal":
        return pred.get("reached") == label["reached"]
    return sorted(pred.get("added", [])) == label["added_text"] and sorted(pred.get("deleted", [])) == label["deleted_text"]


def learn_model(domain: str, info: dict[str, Any], render: Renderer, train: list[dict[str, Any]],
                options: dict[str, Any], call: Callable[[str, dict, int], str]) -> dict[str, Any]:
    """Draft an action model from the description; correct it with development-train errors only."""
    from .providers import ModelFailure
    examples = []
    for row in train[: options.get("examples", 0)]:
        examples.append(_situation(row) + "\nAnswer: " + json.dumps({k: v for k, v in row["label"].items()
                                                                     if k in ("legal", "reached", "added_text",
                                                                              "deleted_text")}))
    feedback: list[str] = []
    log, best = [], None
    for round_no in range(1 + options.get("feedback_rounds", 0)):
        try:
            model = json.loads(call(schema_prompt(domain, info, feedback, examples), SCHEMA, SCHEMA_TOKENS))
        except ModelFailure as exc:
            log.append({"round": round_no, "error": exc.kind})
            continue
        except ValueError:
            log.append({"round": round_no, "error": "invalid_response"})
            continue
        errors = []
        for row in train:
            try:
                pred = predict(model, render, row)
            except (ValueError, KeyError, StopIteration) as exc:
                errors.append(f"{row['kind']}: the model could not be applied ({str(exc)[:80]}).")
                continue
            if not _matches(pred, row):
                errors.append(_situation(row) + f"\nYour model predicted {json.dumps(pred)}; the validator "
                              f"says {json.dumps({k: v for k, v in row['label'].items() if k in ('legal', 'reached', 'added_text', 'deleted_text')})}.")
        score = len(train) - len(errors)
        log.append({"round": round_no, "train_correct": score, "train_total": len(train)})
        if best is None or score >= best[0]:
            best = (score, model)
        if not errors:
            break
        feedback = errors[:6]
    return {"model": None if best is None else best[1], "log": log}


def load_inputs(root: Path) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    """Domain descriptions and the development-train rows (with their visible labels), per domain."""
    return _load_inputs(str(root))


@lru_cache(maxsize=4)
def _load_inputs(root_text: str) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    root = Path(root_text)
    info = json.loads((root / "inputs" / NAME / "tasks.json").read_text(encoding="utf-8"))["domains"]
    train: dict[str, list[dict[str, Any]]] = {d: [] for d in info}
    rows = json.loads((root / "inputs" / NAME / "dev_train_feedback.json").read_text(encoding="utf-8"))
    for tid in sorted(rows):
        train[rows[tid]["domain"]].append(rows[tid])
    return info, train


def prepare_units(root: Path) -> list[str]:
    return sorted(load_inputs(root)[0])


def prepare(unit: str, arm: str, options: dict[str, Any], call: Callable, root: Path) -> dict[str, Any] | None:
    """Solaceo arm only: learn one action model per domain from development-train instances."""
    if arm == BASELINE_ARM:
        return None
    info, train = load_inputs(root)
    return learn_model(unit, info[unit], Renderer(unit, info[unit]), train[unit], options, call)


def run_task(task: dict[str, Any], arm: str, options: dict[str, Any], call: Callable,
             prepared: dict[str, Any] | None, root: Path) -> dict[str, Any]:
    from .providers import ModelFailure
    info = load_inputs(root)[0][task["domain"]]
    if arm == BASELINE_ARM:
        try:
            value = json.loads(call(direct_prompt(info["intro"], task), ANSWER[task["kind"]], TASK_OUTPUT_TOKENS))
        except ModelFailure as exc:
            return {"error": exc.kind}
        except ValueError:
            return {"error": "invalid_response"}
        return value
    learned = (prepared or {}).get(task["domain"])
    if not learned or not learned.get("model"):
        return {"error": "schema_invalid"}
    try:
        return predict(learned["model"], Renderer(task["domain"], info), task)
    except (ValueError, KeyError, StopIteration):
        return {"error": "schema_invalid"}


# -------------------------------------------------------------------------------------- grade
def grade_in_worker(job: dict[str, Any]) -> dict[str, Any]:
    labels = job["labels"]
    out = {}
    for arm, answers in sorted(job["answers"].items()):
        graded = {}
        for task, answer in sorted(answers.items()):
            label = labels[task]
            kind = label["kind"]
            if answer.get("state") and answer["state"] != "completed":
                category = answer["state"]
            elif answer.get("error"):
                category = answer["error"]
            elif kind == "legal":
                category = "correct" if answer.get("legal") == label["legal"] else "wrong_legal"
            elif kind == "goal":
                category = "correct" if answer.get("reached") == label["reached"] else "wrong_goal"
            else:
                norm = lambda xs: sorted(x.strip().rstrip(".").lower() for x in xs)
                ok = (norm(answer.get("added", [])) == norm(label["added_text"])
                      and norm(answer.get("deleted", [])) == norm(label["deleted_text"]))
                category = "correct" if ok else "wrong_transition"
            graded[task] = {"correct": category == "correct", "category": category, "kind": kind,
                            "domain": label["domain"]}
        out[arm] = graded
    return out


def exposure_strings(labels: dict[str, Any]) -> dict[str, list[str]]:
    return {}  # labels are booleans and fact sets also derivable from the visible task; no free text


def regression_ok(incumbent: dict[str, dict], candidate: dict[str, dict]) -> tuple[bool, str]:
    for kind in KINDS:
        tasks = [t for t, g in incumbent.items() if g["kind"] == kind]
        before = sum(incumbent[t]["correct"] for t in tasks)
        after = sum(candidate[t]["correct"] for t in tasks)
        if after < before:
            return False, f"{kind} accuracy fell {before}->{after}"
    return True, "ok"


def options_key(options: dict[str, Any]) -> str:
    on = [f"{k}={v}" for k, v in sorted(options.items()) if INCUMBENT.get(k) != v]
    return "worldmodel[" + ",".join(on) + "]" if on else "worldmodel[incumbent]"

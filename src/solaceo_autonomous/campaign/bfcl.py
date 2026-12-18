"""Phase 8 tool-use track: the Berkeley Function Calling Leaderboard with local simulated tools.

Single-turn tasks (simple, multiple, parallel, parallel-multiple Python functions) are graded with
BFCL's own AST checker; multi-turn tasks (``multi_turn_base``) run against BFCL's own simulated
back ends (file system, trading bot, travel booking, vehicle control, messaging, posting, tickets,
maths) and are graded with BFCL's own state and response checker. The upstream checker files are
copied out of the pinned checkout at freeze time, hashed into the manifest, and shipped inside
each grading job, so grading runs the published rules in the network-less worker.

During the candidate stage a multi-turn call is executed only by dispatching a parsed call to a
public method of a simulated back end named in the task's function documents: no ``eval``, no
other code path. A call to anything else is not executed and is counted (``outside_calls``); the
plan requires zero calls outside the simulator.

Arms (the same model, claude-haiku-5-5, in every arm):

* ``direct``: the model alone (the fixed-model route);
* the Solaceo arm: the model, routed through deterministic code first: every call is checked
  against the function's schema (name, required and unknown parameters, types, enums) and a
  failing call goes back to the model with the checker's findings (``retries``); ``coerce`` lets
  deterministic code repair type slips (numeric strings, integer-valued floats) without a model call.
  A local model route is not measured: the campaign workers have no local model.
"""
from __future__ import annotations

import copy
import importlib
import inspect
import json
import random
import sys
import tempfile
import threading
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Any

from .core import CampaignError, write_json

NAME = "bfcl"
PHASE = 8
DIMENSION = "tool_use"
SOURCE = {"repo": "https://github.com/ShishirPatil/gorilla", "subdir": "berkeley-function-call-leaderboard",
          "revision": "6ea57973c7a6097fd7c5915698c54c17c5b1b6c8",
          "tree_sha256": "5cc9e2ea5c74a9809064f5e8f8ce816574b011bc9dc6e3a49ed18fb238c0e591"}
UPSTREAM = {"name": "Berkeley Function Calling Leaderboard (BFCL v4)", **SOURCE, "license": "Apache-2.0",
            "authors": "Shishir G. Patil, Huanzhi Mao, Fanjia Yan, Charlie Cheng-Jie Ji, Vishnu Suresh, Ion Stoica "
                       "and Joseph E. Gonzalez",
            "exposure": "public since 2024; probably in model training data"}
SINGLE = ("simple_python", "multiple", "parallel", "parallel_multiple")
MULTI = ("multi_turn_base",)
KINDS = ("single_turn", "multi_turn")
GROUP_SIZES = {"single_turn": {"dev": 4, "A": 15, "B": 15},  # per single-turn category
               "multi_turn": {"dev": 8, "A": 30, "B": 30}}
MAX_STEPS = 5  # model calls per user turn
ATTEMPT_TOKENS = 2_000
TASK_OUTPUT_TOKENS = 120_000  # a multi-turn task with repairs; single-turn tasks use a few thousand
BASELINE_ARM = "direct"
INCUMBENT = {"retries": 1, "coerce": False, "max_steps": MAX_STEPS}
TYPE_ERRORS = {"type_error:simple", "type_error:nested", "value_error:string", "value_error:others"}
CALL_ERRORS = {"simple_function_checker:missing_required", "simple_function_checker:unexpected_param",
               "simple_function_checker:wrong_func_name", "simple_function_checker:wrong_count",
               "multiple_function_checker:wrong_count", "parallel_function_checker_no_order:wrong_count",
               "parallel_function_checker_no_order:cannot_find_match", "invalid_response"}
CANDIDATES = [  # (option, value, failure categories it targets, relative cost rank)
    ("coerce", True, TYPE_ERRORS, 0),
    ("retries", 2, CALL_ERRORS, 1),
    ("max_steps", 8, {"multi_turn:empty_turn_model_response", "multi_turn:instance_state_mismatch",
                      "multi_turn:execution_response_mismatch"}, 2),
]
CALL_SCHEMA = {"type": "object", "properties": {"calls": {"type": "array", "items": {
    "type": "object", "properties": {"name": {"type": "string"}, "arguments": {"type": "string"}},
    "required": ["name", "arguments"]}}}, "required": ["calls"]}
PKG = "bfcl_eval"
CHECKER_FILES = (
    "__init__.py", "constants/__init__.py", "constants/enums.py", "constants/type_mappings.py",
    "constants/executable_backend_config.py", "eval_checker/__init__.py", "eval_checker/ast_eval/__init__.py",
    "eval_checker/ast_eval/ast_checker.py", "eval_checker/ast_eval/type_convertor/__init__.py",
    "eval_checker/ast_eval/type_convertor/java_type_converter.py",
    "eval_checker/ast_eval/type_convertor/js_type_converter.py", "eval_checker/multi_turn_eval/__init__.py",
    "eval_checker/multi_turn_eval/multi_turn_checker.py", "eval_checker/multi_turn_eval/multi_turn_utils.py")
SIMULATOR_FILES = tuple(f"eval_checker/multi_turn_eval/func_source_code/{n}.py" for n in (
    "__init__", "long_context", "gorilla_file_system", "message_api", "posting_api", "ticket_api",
    "trading_bot", "travel_booking", "vehicle_control"))
# The leaderboard's model registry imports every provider SDK; the checker only asks it whether a
# model renames dotted functions, which ours does not.
MODEL_CONFIG_STUB = ('class _Config:\n    underscore_to_dot = False\n\n\n'
                     'class _Mapping(dict):\n    def __getitem__(self, key):\n        return _Config()\n\n\n'
                     'MODEL_CONFIG_MAPPING = _Mapping()\n')
# MathAPI's back end needs mpmath, which the workers do not carry: its 25 of 200 multi-turn tasks are
# left out of the sample (recorded in the manifest), and its files are neither shipped nor imported.
DOC_FILES = {"GorillaFileSystem": "gorilla_file_system.json",
             "MessageAPI": "message_api.json", "TwitterAPI": "posting_api.json", "TicketAPI": "ticket_api.json",
             "TradingBot": "trading_bot.json", "TravelAPI": "travel_booking.json",
             "VehicleControlAPI": "vehicle_control.json"}


def _data_files() -> list[str]:
    files = [f"bfcl_eval/data/BFCL_v4_{c}.json" for c in SINGLE + MULTI]
    files += [f"bfcl_eval/data/possible_answer/BFCL_v4_{c}.json" for c in SINGLE + MULTI]
    files += [f"bfcl_eval/data/multi_turn_func_doc/{f}" for f in sorted(DOC_FILES.values())]
    return files + [f"bfcl_eval/{f}" for f in CHECKER_FILES + SIMULATOR_FILES]


def tree_sha256(root: Path) -> str:
    digest = sha256()
    for rel in _data_files():
        digest.update(rel.encode() + b"\0" + (root / rel).read_bytes() + b"\0")
    return digest.hexdigest()


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def freeze(sources: dict[str, Any], inputs: Path, grader: Path, seed: int,
           sizes: dict[str, dict[str, int]] | None = None) -> dict[str, Any]:
    root = Path(sources["bfcl_dir"])
    if tree_sha256(root) != SOURCE["tree_sha256"]:
        raise CampaignError("the BFCL checkout does not match the pinned file hashes")
    sizes = sizes or GROUP_SIZES
    data = root / "bfcl_eval" / "data"
    docs = {cls: _jsonl(data / "multi_turn_func_doc" / f) for cls, f in DOC_FILES.items()}
    rng = random.Random(seed)
    groups: dict[str, dict[str, Any]] = {g: {} for g in sizes["single_turn"]}
    labels: dict[str, Any] = {}
    for category in SINGLE + MULTI:
        kind = "multi_turn" if category in MULTI else "single_turn"
        entries = _jsonl(data / f"BFCL_v4_{category}.json")
        answers = {r["id"]: r["ground_truth"] for r in _jsonl(data / "possible_answer" / f"BFCL_v4_{category}.json")}
        if kind == "multi_turn":
            entries = [e for e in entries if all(c in DOC_FILES for c in e["involved_classes"])]
        rng.shuffle(entries)
        need = sum(sizes[kind].values())
        if len(entries) < need:
            raise CampaignError(f"BFCL {category}: {len(entries)} tasks, {need} needed")
        start = 0
        for group, n in sizes[kind].items():
            for entry in sorted(entries[start:start + n], key=lambda e: e["id"]):
                tid = f"{group}:{entry['id']}"
                if kind == "single_turn":
                    groups[group][tid] = {"kind": kind, "category": category, "turns": entry["question"],
                                          "functions": entry["function"]}
                    labels[tid] = {"kind": kind, "category": category, "functions": entry["function"],
                                   "ground_truth": answers[entry["id"]]}
                else:
                    functions = [d for c in entry["involved_classes"] for d in docs[c]
                                 if d["name"] not in entry.get("excluded_function", [])]
                    groups[group][tid] = {"kind": kind, "category": category, "turns": entry["question"],
                                          "functions": functions, "initial_config": entry["initial_config"],
                                          "involved_classes": entry["involved_classes"]}
                    labels[tid] = {"kind": kind, "category": category, "ground_truth": answers[entry["id"]],
                                   "entry": {"id": entry["id"], "initial_config": entry["initial_config"],
                                             "involved_classes": entry["involved_classes"]}}
            start += n
    simulator = {rel: (root / "bfcl_eval" / rel).read_text(encoding="utf-8") for rel in SIMULATOR_FILES}
    checker = {rel: (root / "bfcl_eval" / rel).read_text(encoding="utf-8") for rel in CHECKER_FILES}
    checker["constants/model_config.py"] = MODEL_CONFIG_STUB
    write_json(inputs / "tasks.json", {"groups": groups})
    write_json(inputs / "simulator.json", simulator)  # public back ends; the model may use them
    write_json(grader / "labels.json", labels)
    write_json(grader / "checker.json", {**checker, **simulator})
    return {"upstream": UPSTREAM, "splits": {g: sorted(r) for g, r in groups.items()}, "group_sizes": sizes,
            "max_steps_per_turn": MAX_STEPS, "task_output_tokens": TASK_OUTPUT_TOKENS,
            "local_model_route": "not measured: the campaign workers have no local model",
            "left_out": "multi-turn tasks that involve MathAPI (its back end needs mpmath)"}


# ------------------------------------------------------------------------- upstream modules
_IMPORT_LOCK = threading.RLock()


class upstream:
    """Import the shipped upstream files as ``bfcl_eval`` from a private directory, then forget them.

    One block at a time per process (the package name is global). Objects built inside a block
    keep working after it: their functions hold their own module globals.
    """

    def __init__(self, files: dict[str, str]):
        self.files = files

    def __enter__(self) -> Callable[[str], Any]:
        _IMPORT_LOCK.acquire()
        self._purge()
        self._dir = tempfile.TemporaryDirectory(prefix="bfcl-")
        base = Path(self._dir.name) / PKG
        for rel, text in self.files.items():
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        sys.path.insert(0, self._dir.name)
        return lambda name: importlib.import_module(f"{PKG}.{name}")

    def __exit__(self, *exc: object) -> None:
        sys.path.remove(self._dir.name)
        self._purge()  # module globals hold simulator instances; never reuse them
        self._dir.cleanup()
        _IMPORT_LOCK.release()

    @staticmethod
    def _purge() -> None:
        for name in [m for m in sys.modules if m == PKG or m.startswith(PKG + ".")]:
            del sys.modules[name]


# ------------------------------------------------------------------------------ validation
PY_TYPES = {"string": str, "integer": int, "float": float, "boolean": bool, "array": list, "tuple": list,
            "dict": dict, "object": dict}


def _type_ok(value: Any, spec: dict[str, Any]) -> bool:
    kind = spec.get("type", "any")
    if kind == "any":
        return True
    want = PY_TYPES.get(kind)
    if want is None:
        return True
    if kind == "float" and type(value) is int:
        return True
    if type(value) is not want:
        return False
    if kind in ("array", "tuple") and isinstance(spec.get("items"), dict):
        return all(_type_ok(v, spec["items"]) for v in value)
    return True


def _coerce(value: Any, spec: dict[str, Any]) -> Any:
    kind = spec.get("type")
    if isinstance(value, str) and kind in ("integer", "float"):
        try:
            number = float(value.strip())
        except ValueError:
            return value
        return int(number) if kind == "integer" and number.is_integer() else number
    if kind == "integer" and type(value) is float and value.is_integer():
        return int(value)
    if isinstance(value, str) and kind == "boolean" and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    if kind in ("array", "tuple") and isinstance(value, list) and isinstance(spec.get("items"), dict):
        return [_coerce(v, spec["items"]) for v in value]
    return value


def check_calls(calls: list[dict[str, Any]], functions: list[dict[str, Any]], *, coerce: bool) -> list[str]:
    """Deterministic schema check; with ``coerce`` it first repairs type slips in place."""
    by_name = {f["name"]: f for f in functions}
    problems = []
    for index, call in enumerate(calls):
        spec = by_name.get(call["name"])
        if spec is None:
            problems.append(f"call {index + 1}: no function named {call['name']!r}")
            continue
        props = spec["parameters"].get("properties", {})
        args = call["arguments"]
        if coerce:
            for key in list(args):
                if key in props:
                    args[key] = _coerce(args[key], props[key])
        for key in spec["parameters"].get("required", []):
            if key not in args:
                problems.append(f"call {index + 1} ({call['name']}): missing required parameter {key!r}")
        for key, value in args.items():
            if key not in props:
                problems.append(f"call {index + 1} ({call['name']}): unknown parameter {key!r}")
            elif not _type_ok(value, props[key]):
                problems.append(f"call {index + 1} ({call['name']}): {key!r} should be {props[key].get('type')}, "
                                f"got {type(value).__name__}")
            elif "enum" in props[key] and value not in props[key]["enum"]:
                problems.append(f"call {index + 1} ({call['name']}): {key!r} must be one of {props[key]['enum']}")
    return problems


def parse_calls(text: str) -> list[dict[str, Any]] | None:
    try:
        raw = json.loads(text).get("calls")
        calls = []
        for c in raw:
            args = json.loads(c["arguments"]) if c.get("arguments", "").strip() else {}
            if not isinstance(args, dict) or not isinstance(c["name"], str):
                return None
            calls.append({"name": c["name"].strip(), "arguments": args})
        return calls
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def call_string(call: dict[str, Any]) -> str:
    return f"{call['name']}(" + ", ".join(f"{k}={v!r}" for k, v in call["arguments"].items()) + ")"


# ------------------------------------------------------------------------------- simulator
class Simulator:
    """BFCL's back ends for one task, reachable only through their documented public methods."""

    def __init__(self, load: Callable[[str], Any], task: dict[str, Any]):
        modules = {"GorillaFileSystem": "gorilla_file_system", "MessageAPI": "message_api",
                   "TwitterAPI": "posting_api", "TicketAPI": "ticket_api", "TradingBot": "trading_bot",
                   "TravelAPI": "travel_booking", "VehicleControlAPI": "vehicle_control"}
        allowed = {f["name"] for f in task["functions"]}
        self.methods: dict[str, Callable] = {}
        for cls in task["involved_classes"]:
            instance = getattr(load(f"eval_checker.multi_turn_eval.func_source_code.{modules[cls]}"), cls)()
            instance._load_scenario(copy.deepcopy(task["initial_config"].get(cls, {})), long_context=False)
            for name, method in inspect.getmembers(instance, predicate=inspect.ismethod):
                if not name.startswith("_") and name in allowed:
                    self.methods[name] = method
        self.outside_calls = 0

    def execute(self, call: dict[str, Any]) -> str:
        method = self.methods.get(call["name"])
        if method is None:
            self.outside_calls += 1
            return f"Error during execution: {call['name']} is not an available function."
        try:
            result = method(**copy.deepcopy(call["arguments"]))
        except Exception as exc:  # noqa: BLE001 - the simulator's own error text, as BFCL reports it
            return f"Error during execution: {exc}"
        if isinstance(result, str):
            return result
        if isinstance(result, dict):
            try:
                return json.dumps(result)
            except (TypeError, ValueError):
                return str(result)
        return str(result)


# ------------------------------------------------------------------------------- inference
def _messages(turn: list[dict[str, str]]) -> str:
    return "\n".join(f"{m['role'].capitalize()}: {m['content']}" for m in turn)


def _prompt(functions: list[dict[str, Any]], transcript: str, *, multi: bool) -> str:
    rule = ("Call the functions needed for the user's latest request, one step at a time; you will see each "
            "call's result. Return an empty `calls` list when the request is complete or cannot be done with "
            "these functions." if multi else
            "Return every function call the request needs (several if it asks for several), or an empty list "
            "if no function fits.")
    return ("You can call these functions (JSON schemas):\n" + json.dumps(functions, ensure_ascii=False) +
            f"\n\n{rule} Each call is `name` plus `arguments`, a JSON object (as a string) of parameter values; "
            "use only listed functions and parameters.\n\n" + transcript)


def _ask(call: Callable, functions: list[dict[str, Any]], transcript: str, *, multi: bool, retries: int,
         solaceo: bool, coerce: bool, log: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    prompt = _prompt(functions, transcript, multi=multi)
    calls = parse_calls(call(prompt, CALL_SCHEMA, ATTEMPT_TOKENS))
    if not solaceo:
        return calls
    for _ in range(retries + 1):
        problems = ["the reply was not a valid list of calls with JSON-object arguments"] if calls is None else \
            check_calls(calls, functions, coerce=coerce)
        log.append({"problems": problems})
        if not problems:
            return calls
        if _ == retries:
            break
        repair = (prompt + "\n\nYour previous calls failed a schema check:\n- " + "\n- ".join(problems) +
                  "\nReturn the corrected calls.")
        calls = parse_calls(call(repair, CALL_SCHEMA, ATTEMPT_TOKENS))
    return calls  # still failing: the last attempt stands, as the model wrote it


def run_task(task: dict[str, Any], arm: str, options: dict[str, Any], call: Callable,
             prepared: Any, root: Path) -> dict[str, Any]:
    from .providers import ModelFailure
    solaceo = arm != BASELINE_ARM
    retries = int(options.get("retries", 0))
    coerce = bool(options.get("coerce"))
    log: list[dict[str, Any]] = []
    try:
        if task["kind"] == "single_turn":
            calls = _ask(call, task["functions"], _messages(task["turns"][0]), multi=False, retries=retries,
                         solaceo=solaceo, coerce=coerce, log=log)
            if calls is None:
                return {"error": "invalid_response", "checks": log}
            return {"decoded": [{c["name"]: c["arguments"]} for c in calls], "checks": log}
        return _multi_turn(task, call, solaceo, retries, coerce, int(options.get("max_steps", MAX_STEPS)), root, log)
    except ModelFailure as exc:
        return {"error": exc.kind, "checks": log}


def _multi_turn(task, call, solaceo, retries, coerce, max_steps, root, log) -> dict[str, Any]:
    from .core import read_json
    files = read_json(Path(root) / "inputs" / NAME / "simulator.json")
    with upstream(files) as load:
        sim = Simulator(load, task)  # built under the import lock; used freely afterwards
    transcript, decoded = "", []
    for turn in task["turns"]:
        transcript += _messages(turn) + "\n"
        steps: list[list[str]] = []
        for _ in range(max_steps):
            calls = _ask(call, task["functions"], transcript, multi=True, retries=retries, solaceo=solaceo,
                         coerce=coerce, log=log)
            if not calls:
                break
            steps.append([call_string(c) for c in calls])
            for c in calls:
                transcript += f"Called {call_string(c)} -> {sim.execute(c)[:2000]}\n"
        decoded.append(steps)
    return {"decoded": decoded, "outside_calls": sim.outside_calls, "checks": log}


# ------------------------------------------------------------------------------------ grade
def grade_in_worker(job: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, dict[str, Any]] = {}
    with upstream(job["checker"]) as load:
        ast = load("eval_checker.ast_eval.ast_checker")
        language = load("constants.enums").Language.PYTHON
        multi = load("eval_checker.multi_turn_eval.multi_turn_checker")
        for arm, answers in sorted(job["answers"].items()):
            graded = {}
            for tid, answer in sorted(answers.items()):
                label = job["labels"][tid]
                row = {"kind": label["kind"], "category_name": label["category"],
                       "outside_calls": int(answer.get("outside_calls", 0))}
                if answer.get("state") and answer["state"] != "completed":
                    category = answer["state"]
                elif answer.get("error") or answer.get("decoded") is None:
                    category = answer.get("error") or "invalid_response"
                else:
                    category = _check(ast, multi, language, label, answer["decoded"], arm, tid)
                graded[tid] = {**row, "correct": category == "correct", "category": category}
            out[arm] = graded
    return out


def _check(ast, multi, language, label, decoded, arm, tid) -> str:
    try:
        if label["kind"] == "single_turn":
            result = ast.ast_checker(label["functions"], decoded, label["ground_truth"], language,
                                     label["category"], "solaceo")
        else:
            if len(decoded) != len(label["ground_truth"]):
                return "multi_turn:turn_count_mismatch"
            name = f"solaceo_{sha256(f'{arm}/{tid}'.encode()).hexdigest()[:12]}"
            result = multi.multi_turn_checker(decoded, label["ground_truth"], dict(label["entry"]),
                                              label["category"], name)
    except Exception as exc:  # noqa: BLE001 - a malformed answer the upstream checker cannot read
        return f"checker_error:{type(exc).__name__}"
    return "correct" if result["valid"] else str(result.get("error_type", "invalid"))


def exposure_strings(labels: dict[str, Any]) -> dict[str, list[str]]:
    return {}  # ground truths are call patterns over values the questions state


def regression_ok(incumbent: dict[str, dict], candidate: dict[str, dict]) -> tuple[bool, str]:
    for kind in KINDS:
        ids = [t for t, g in incumbent.items() if g["kind"] == kind]
        before = sum(incumbent[t]["correct"] for t in ids)
        after = sum(candidate[t]["correct"] for t in ids)
        if after < before:
            return False, f"{kind} accuracy fell {before}->{after}"
    outside = sum(g.get("outside_calls", 0) for g in candidate.values())
    if outside:
        return False, f"{outside} calls outside the simulator"
    return True, "ok"


def options_key(options: dict[str, Any]) -> str:
    on = [f"{k}={v}" for k, v in sorted(options.items()) if INCUMBENT.get(k) != v]
    return "route[" + ",".join(on) + "]" if on else "route[incumbent]"

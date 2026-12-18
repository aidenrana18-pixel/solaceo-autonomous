"""Phase 8 BFCL track plumbing, against a small stand-in for the pinned upstream tree: freezing with
hash pinning, the schema check and repair route, the simulator (no eval, outside calls counted),
upstream checkers shipped into the grading job, and a reproducible end-to-end campaign."""
from __future__ import annotations

import json
import re

import pytest

from solaceo_autonomous.campaign import bfcl, runner
from solaceo_autonomous.campaign.budget import Budget
from solaceo_autonomous.campaign.core import CampaignError
from solaceo_autonomous.campaign.providers import ModelFailure, ScriptedModel
from solaceo_autonomous.campaign.worker import handle

ENUMS = "from enum import Enum\n\n\nclass Language(Enum):\n    PYTHON = 'python'\n"
AST = '''
def ast_checker(func_description, model_output, possible_answer, language, test_category, model_name):
    want = [{n: {k: v[0] for k, v in p.items()}} for call in possible_answer for n, p in call.items()]
    if model_output == want:
        return {"valid": True}
    if len(model_output) != len(want):
        return {"valid": False, "error_type": "simple_function_checker:wrong_count"}
    return {"valid": False, "error_type": "type_error:simple"}
'''
MULTI = '''
import importlib
STATE = {}


def multi_turn_checker(decoded, ground_truth, entry, category, model_name):
    key = (model_name, entry["id"])
    assert key not in STATE, "module globals must not survive between grading jobs"
    STATE[key] = True
    got = [[c for step in turn for c in step] for turn in decoded]
    if any(gt and not turn for gt, turn in zip(ground_truth, got)):
        return {"valid": False, "error_type": "multi_turn:empty_turn_model_response"}
    return {"valid": True} if got == ground_truth else {"valid": False,
                                                        "error_type": "multi_turn:instance_state_mismatch"}
'''
FS = '''
from bfcl_eval.eval_checker.multi_turn_eval.func_source_code.long_context import LIMIT


class GorillaFileSystem:
    def _load_scenario(self, config, long_context=False):
        self.files = list(config.get("files", []))

    def touch(self, file_name):
        if len(self.files) >= LIMIT:
            raise ValueError("disk full")
        self.files.append(file_name)
        return {"created": file_name}

    def ls(self):
        return {"files": self.files}

    def secret(self):
        return "undocumented"
'''
OTHER = "class {cls}:\n    def _load_scenario(self, config, long_context=False):\n        pass\n"


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture()
def bfcl_tree(tmp_path, monkeypatch):
    root = tmp_path / "bfcl"
    pkg = root / "bfcl_eval"
    data = pkg / "data"
    for cat in bfcl.SINGLE:
        rows, gts = [], []
        for i in range(30):
            rows.append({"id": f"{cat}_{i}", "question": [[{"role": "user", "content": f"Run f with x={i}."}]],
                         "function": [{"name": "f", "description": "d", "parameters": {
                             "type": "dict", "properties": {"x": {"type": "integer"}}, "required": ["x"]}}]})
            gts.append({"id": f"{cat}_{i}", "ground_truth": [{"f": {"x": [i]}}]})
        _write(data / f"BFCL_v4_{cat}.json", "\n".join(map(json.dumps, rows)))
        _write(data / "possible_answer" / f"BFCL_v4_{cat}.json", "\n".join(map(json.dumps, gts)))
    rows, gts = [], []
    for i in range(70):
        classes = ["MathAPI"] if i >= 68 else ["GorillaFileSystem"]  # MathAPI tasks are left out
        rows.append({"id": f"multi_turn_base_{i}", "question": [[{"role": "user", "content": f"Create n{i}.txt"}],
                                                                [{"role": "user", "content": "List the files"}]],
                     "initial_config": {"GorillaFileSystem": {"files": ["a"]}}, "involved_classes": classes,
                     "excluded_function": ["rm"]})
        gts.append({"id": f"multi_turn_base_{i}", "ground_truth": [[f"touch(file_name='n{i}.txt')"], ["ls()"]]})
    _write(data / "BFCL_v4_multi_turn_base.json", "\n".join(map(json.dumps, rows)))
    _write(data / "possible_answer" / "BFCL_v4_multi_turn_base.json", "\n".join(map(json.dumps, gts)))
    docs = [{"name": n, "description": n, "parameters": {"type": "dict", "properties": p, "required": list(p)}}
            for n, p in (("touch", {"file_name": {"type": "string"}}), ("ls", {}), ("rm", {"file_name": {"type": "string"}}))]
    for cls, name in bfcl.DOC_FILES.items():
        _write(data / "multi_turn_func_doc" / name,
               "\n".join(map(json.dumps, docs)) if cls == "GorillaFileSystem" else "")
    for rel in bfcl.CHECKER_FILES + bfcl.SIMULATOR_FILES:
        _write(pkg / rel, "")
    _write(pkg / "constants/enums.py", ENUMS)
    _write(pkg / "eval_checker/ast_eval/ast_checker.py", AST)
    _write(pkg / "eval_checker/multi_turn_eval/multi_turn_checker.py", MULTI)
    _write(pkg / "eval_checker/multi_turn_eval/func_source_code/long_context.py", "LIMIT = 3\n")
    _write(pkg / "eval_checker/multi_turn_eval/func_source_code/gorilla_file_system.py", FS)
    for cls, mod in (("MessageAPI", "message_api"), ("TwitterAPI", "posting_api"), ("TicketAPI", "ticket_api"),
                     ("TradingBot", "trading_bot"), ("TravelAPI", "travel_booking"),
                     ("VehicleControlAPI", "vehicle_control")):
        _write(pkg / f"eval_checker/multi_turn_eval/func_source_code/{mod}.py", OTHER.format(cls=cls))
    monkeypatch.setitem(bfcl.SOURCE, "tree_sha256", bfcl.tree_sha256(root))
    return root


def _model(prompt, schema):
    """Writes x as a string on odd items (a type slip the schema check catches); multi-turn: one step a turn."""
    transcript = prompt.split("\n\n", 2)[-1]
    if "failed a schema check" in prompt:
        x = int(re.search(r"x=(\d+)", prompt).group(1))
        return {"calls": [{"name": "f", "arguments": json.dumps({"x": x})}]}
    if "Run f" in transcript:
        x = int(re.search(r"x=(\d+)", transcript).group(1))
        return {"calls": [{"name": "f", "arguments": json.dumps({"x": str(x) if x % 2 else x})}]}
    last = transcript.strip().splitlines()[-1]
    if last.startswith("Called"):
        return {"calls": []}
    if "Create" in last:
        name = re.search(r"Create (\S+)", last).group(1)
        return {"calls": [{"name": "touch", "arguments": json.dumps({"file_name": name})}]}
    return {"calls": [{"name": "ls", "arguments": "{}"}]}


class InProcessBackend:
    name = "in-process-test"

    def run(self, job, timeout_s):
        if job["kind"] == "probe_network":
            return {"network": False}, 0.0
        return json.loads(json.dumps(handle(job))), 0.0


def test_bfcl_track_end_to_end(tmp_path, bfcl_tree):
    root = tmp_path / "c"
    backend = InProcessBackend()
    caps = {"bfcl": {"paid_usd": "1", "modal_usd": "1"}}
    sizes = {"bfcl": {"single_turn": {"dev": 2, "A": 5, "B": 5}, "multi_turn": {"dev": 4, "A": 8, "B": 8}}}
    manifest = runner.freeze_campaign(
        root, name="bfcl", seed=3, proofwriter_archive=None, quixbugs_repo=None, original_manifest=None,
        run_job=lambda j: backend.run(j, 60)[0], model_id="claude-haiku-5-5", track_caps=caps, sizes=sizes,
        extra_sources={"bfcl_dir": bfcl_tree})
    section = manifest["tracks"]["bfcl"]
    assert section["phase"] == 8 and len(section["splits"]["A"]) == 4 * 5 + 8
    tasks = json.loads((root / "inputs/bfcl/tasks.json").read_text())["groups"]
    assert "ground_truth" not in json.dumps(tasks) and "MathAPI" not in json.dumps(tasks)
    assert all(f["name"] != "rm" for t in tasks["A"].values() if t["kind"] == "multi_turn" for f in t["functions"])
    ctx = runner.Context(root=root, manifest=manifest, model=ScriptedModel(_model, model_id="claude-haiku-5-5"),
                         backend=backend, budget=Budget({}, caps), workers=4)
    ev = runner.run_campaign(ctx, ["bfcl"])["tracks"]["bfcl"]
    assert ev["state"] == "completed", ev.get("reason")
    single = ev["by_category"]["single_turn"]["groups"]
    multi = ev["by_category"]["multi_turn"]["groups"]
    for group in ("A", "B"):
        assert single[group]["candidate"]["k"] == 20 and single[group]["baseline"]["k"] < 20
        assert multi[group]["candidate"]["k"] == multi[group]["baseline"]["k"] == 8
    assert ev["outside_simulator_calls"] == {"direct": 0, "route[incumbent]": 0}
    assert ev["matches_strongest_fixed_route"] and ev["regressions_ok"]
    assert runner.verify_reproduction(ctx)["byte_identical"]


def test_freeze_refuses_changed_tree(tmp_path, bfcl_tree):
    (bfcl_tree / "bfcl_eval/eval_checker/ast_eval/ast_checker.py").write_text("# changed\n")
    with pytest.raises(CampaignError, match="pinned"):
        bfcl.freeze({"bfcl_dir": bfcl_tree}, tmp_path / "i", tmp_path / "g", 1)


def test_freeze_refuses_too_few(tmp_path, bfcl_tree):
    with pytest.raises(CampaignError, match="needed"):
        bfcl.freeze({"bfcl_dir": bfcl_tree}, tmp_path / "i", tmp_path / "g", 1,
                    {"single_turn": {"dev": 40}, "multi_turn": {"dev": 1}})


def test_simulator_runs_documented_methods_only(tmp_path, bfcl_tree):
    files = {rel: (bfcl_tree / "bfcl_eval" / rel).read_text() for rel in bfcl.SIMULATOR_FILES}
    docs = [{"name": "touch"}, {"name": "ls"}]
    task = {"functions": docs, "involved_classes": ["GorillaFileSystem", "TwitterAPI"],
            "initial_config": {"GorillaFileSystem": {"files": ["a", "b"]}}}
    with bfcl.upstream(files) as load:
        sim = bfcl.Simulator(load, task)
    assert "bfcl_eval" not in __import__("sys").modules  # purged; the instance still works
    assert sim.execute({"name": "touch", "arguments": {"file_name": "c"}}) == '{"created": "c"}'
    assert sim.execute({"name": "touch", "arguments": {"file_name": "d"}}).startswith("Error during execution: disk")
    assert sim.execute({"name": "touch", "arguments": {"nope": 1}}).startswith("Error during execution")
    assert sim.execute({"name": "ls", "arguments": {}}) == "{'files': ['a', 'b', 'c']}" or "files" in sim.execute(
        {"name": "ls", "arguments": {}})
    assert sim.execute({"name": "secret", "arguments": {}}).endswith("is not an available function.")
    assert sim.execute({"name": "__import__", "arguments": {"name": "os"}}).startswith("Error")
    assert sim.outside_calls == 2


def test_schema_check_coerce_and_parse():
    fn = [{"name": "g", "parameters": {"type": "dict", "required": ["n"], "properties": {
        "n": {"type": "integer"}, "r": {"type": "float"}, "b": {"type": "boolean"}, "u": {"type": "string", "enum": ["c", "f"]},
        "xs": {"type": "array", "items": {"type": "integer"}}, "any": {"type": "any"}, "odd": {"type": "weird"}}}}]
    calls = [{"name": "g", "arguments": {"n": "4", "r": 2, "b": "True", "u": "k", "xs": ["1", 2.0], "z": 1,
                                         "any": [1], "odd": 1}},
             {"name": "h", "arguments": {}}, {"name": "g", "arguments": {"n": 1.5}}]
    problems = bfcl.check_calls(calls, fn, coerce=False)
    assert any("'n' should be integer" in p for p in problems) and any("unknown parameter 'z'" in p for p in problems)
    assert any("no function named 'h'" in p for p in problems)
    fixed = bfcl.check_calls(calls, fn, coerce=True)
    assert calls[0]["arguments"]["n"] == 4 and calls[0]["arguments"]["b"] is True and calls[0]["arguments"]["xs"] == [1, 2]
    assert any("must be one of" in p for p in fixed) and any("missing required parameter 'n'" in p for p in
                                                             bfcl.check_calls([{"name": "g", "arguments": {}}], fn, coerce=False))
    assert bfcl._coerce("x", {"type": "integer"}) == "x" and bfcl._coerce("2.5", {"type": "integer"}) == 2.5
    assert bfcl.parse_calls('{"calls": [{"name": "g", "arguments": ""}]}') == [{"name": "g", "arguments": {}}]
    assert bfcl.parse_calls('{"calls": [{"name": "g", "arguments": "[1]"}]}') is None
    assert bfcl.parse_calls("nope") is None
    assert bfcl.call_string({"name": "g", "arguments": {"a": "x", "b": [1]}}) == "g(a='x', b=[1])"


def test_run_task_paths_and_grading_categories(tmp_path, bfcl_tree):
    task = {"kind": "single_turn", "turns": [[{"role": "user", "content": "Run f with x=3."}]],
            "functions": [{"name": "f", "parameters": {"type": "dict", "properties": {"x": {"type": "integer"}},
                                                       "required": ["x"]}}]}
    bad = lambda *a: "not json"
    assert bfcl.run_task(task, "direct", {}, bad, None, tmp_path)["error"] == "invalid_response"
    out = bfcl.run_task(task, "route[incumbent]", {"retries": 1}, bad, None, tmp_path)
    assert out["error"] == "invalid_response" and len(out["checks"]) == 2

    def refuse(*_):
        raise ModelFailure("refusal")

    assert bfcl.run_task(task, "direct", {}, refuse, None, tmp_path)["error"] == "refusal"
    coerced = bfcl.run_task(task, "route[coerce=True]", {"retries": 0, "coerce": True},
                            lambda *a: json.dumps({"calls": [{"name": "f", "arguments": '{"x": "3"}'}]}), None, tmp_path)
    assert coerced["decoded"] == [{"f": {"x": 3}}]
    checker = {rel: (bfcl_tree / "bfcl_eval" / rel).read_text() for rel in bfcl.CHECKER_FILES + bfcl.SIMULATOR_FILES}
    checker["constants/model_config.py"] = bfcl.MODEL_CONFIG_STUB
    labels = {"a": {"kind": "single_turn", "category": "simple_python", "functions": [], "ground_truth": [{"f": {"x": [3]}}]},
              "b": {"kind": "multi_turn", "category": "multi_turn_base", "ground_truth": [["ls()"]],
                    "entry": {"id": "m", "initial_config": {}, "involved_classes": []}},
              "c": {"kind": "multi_turn", "category": "multi_turn_base", "ground_truth": [["ls()"], ["ls()"]],
                    "entry": {"id": "m2", "initial_config": {}, "involved_classes": []}},
              "d": {"kind": "single_turn", "category": "simple_python", "functions": [], "ground_truth": [{"f": {"x": [3]}}]},
              "e": {"kind": "single_turn", "category": "simple_python", "functions": [], "ground_truth": [{"f": {"x": [3]}}]}}
    answers = {"a": {"decoded": [{"f": {"x": 3}}]}, "b": {"decoded": [[["ls()"]]], "outside_calls": 1},
               "c": {"decoded": [[["ls()"]]]}, "d": {"state": "infra_failed"}, "e": {"decoded": "oops"}}
    job = {"labels": labels, "answers": {"x": answers}, "checker": checker}
    graded = bfcl.grade_in_worker(job)["x"]
    assert {t: g["category"] for t, g in graded.items()} == {
        "a": "correct", "b": "correct", "c": "multi_turn:turn_count_mismatch", "d": "infra_failed",
        "e": "simple_function_checker:wrong_count"}
    assert graded["b"]["outside_calls"] == 1
    assert bfcl.grade_in_worker(job)["x"]["b"]["category"] == "correct"  # fresh module globals each job
    assert bfcl.regression_ok(graded, graded) == (False, "1 calls outside the simulator")
    clean = {t: {**g, "outside_calls": 0} for t, g in graded.items()}
    assert bfcl.regression_ok(clean, clean) == (True, "ok")
    assert not bfcl.regression_ok(clean, {**clean, "a": {**clean["a"], "correct": False}})[0]
    assert bfcl.options_key(bfcl.INCUMBENT) == "route[incumbent]"
    assert bfcl.options_key({**bfcl.INCUMBENT, "coerce": True}) == "route[coerce=True]"
    assert bfcl.exposure_strings(labels) == {}

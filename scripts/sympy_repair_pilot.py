"""Paired one-shot versus campaign repair with isolated SWE-bench SymPy grading.

Python 3.12 with swebench==4.1.0 and modal. Get the SWE-bench_Verified SymPy
subset from the Hugging Face datasets server /filter endpoint. Run the three
subcommands in order: prepare (blind inputs), infer (persist final patches),
grade (official checks and controls). The infer command never takes a dataset
path. All checkout and test processes run in disposable network-blocked Modal
sandboxes built from pinned official SWE-bench images.
"""
import argparse
import ast
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
import difflib
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import sys
import tempfile
from urllib.request import urlopen

import modal
from swebench.harness.grading import get_eval_report, get_logs_eval
from swebench.harness.test_spec.test_spec import make_test_spec

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from solaceo_autonomous.campaign import quixbugs, stats
from solaceo_autonomous.campaign.core import InfraError, write_json
from solaceo_autonomous.campaign.providers import ClaudeModel, ModelFailure
from solaceo_autonomous.planner_provider import CHEAPEST_CLAUDE_MODEL
from solaceo_autonomous.self_repair_agent import _extract_relevant_slices


# Fixed before inference. Select readable mathematical reports with a runnable
# reproducer, spanning several subsystems. Use only the public issue to choose
# source files and construct development checks.
CASES = {
    12419: (["concrete/summations.py", "concrete/delta.py", "matrices/expressions/matexpr.py"],
            "from sympy import Identity, Sum, symbols\n"
            "n = symbols('n', positive=True, integer=True)\ni,j = symbols('i j', integer=True)\n"
            "value = Sum(Sum(Identity(n)[i,j], (i,0,n-1)), (j,0,n-1)).doit()\n"
            "assert value == n, repr(value)"),
    13551: (["concrete/products.py"],
            "from sympy import Product, Rational, symbols\nn,k = symbols('n k')\n"
            "value = Product(n+1/2**k, (k,0,n-1)).doit().subs(n,2).doit()\n"
            "assert value == Rational(15,2), repr(value)"),
    13647: (["matrices/common.py", "matrices/matrices.py", "matrices/dense.py"],
            "from sympy import eye, ones\nm = eye(6)\n"
            "expected = m[:,:3].row_join(2*ones(6,2)).row_join(m[:,3:])\n"
            "value = m.col_insert(3, 2*ones(6,2))\nassert value == expected, repr(value)"),
    15349: (["algebras/quaternion.py"],
            "from sympy import Quaternion, cos, sin, symbols, trigsimp\nx = symbols('x')\n"
            "value = trigsimp(Quaternion(cos(x/2),sin(x/2),0,0).to_rotation_matrix())\n"
            "assert trigsimp(value.T*value).equals(value.eye(3)), repr(value)"),
    17630: (["matrices/expressions/blockmatrix.py", "matrices/expressions/matadd.py",
             "matrices/expressions/matmul.py"],
            "from sympy import BlockMatrix, MatrixSymbol, ZeroMatrix, block_collapse\n"
            "a = MatrixSymbol('a',2,2)\nz = ZeroMatrix(2,2)\n"
            "b = BlockMatrix([[a,z],[z,z]])\nvalue = block_collapse(b*b*b)\n"
            "assert value == BlockMatrix([[a**3,z],[z,z]]), repr(value)"),
    18189: (["solvers/diophantine/diophantine.py", "solvers/diophantine.py"],
            "from sympy import symbols\nfrom sympy.solvers.diophantine import diophantine\n"
            "m,n = symbols('m n', integer=True)\neq = n**4+m**4-2**4-3**4\n"
            "value = diophantine(eq, syms=(n,m), permute=True)\n"
            "assert len(value) == 8 and all(x**4+y**4 == 97 for x,y in value), repr(value)"),
    18199: (["ntheory/residue_ntheory.py"],
            "from sympy.ntheory import nthroot_mod\nvalue = nthroot_mod(17*17,5,17,True)\n"
            "assert value == [0], repr(value)"),
    24562: (["core/numbers.py"],
            "from sympy import Rational\nvalue = Rational('0.5','100')\n"
            "assert value == Rational(1,200), repr(value)"),
}
SEED = 723115
DIRECT, LOOP = quixbugs.BASELINE_ARM, "loop"
TASK_CAP = Decimal(".14")
SCHEMA = {
    "type": "object", "required": ["edits"], "additionalProperties": False,
    "properties": {"edits": {"type": "array", "minItems": 1, "maxItems": 5, "items": {
        "type": "object", "required": ["path", "before", "after"], "additionalProperties": False,
        "properties": {key: {"type": "string"} for key in ("path", "before", "after")},
    }}},
}


def load_rows(dataset):
    return {item["row"]["instance_id"]: item["row"] for item in json.loads(dataset.read_bytes())["rows"]}


def image_reference(row):
    spec = make_test_spec(row, namespace="swebench", arch="x86_64")
    repo, tag = spec.instance_image_key.split(":")
    with urlopen(f"https://hub.docker.com/v2/repositories/{repo}/tags/{tag}/", timeout=25) as response:
        tag_data = json.load(response)
    digest, = [entry["digest"] for entry in tag_data["images"]
               if entry["architecture"] == "amd64" and entry["os"] == "linux"]
    return f"docker.io/{repo}@{digest}"


@contextmanager
def checkout(app, task):
    image = modal.Image.from_registry(task["image"], add_python="3.11")
    sb = modal.Sandbox.create("sleep", "420", app=app, image=image,
                              block_network=True, cpu=1, memory=2048, timeout=420,
                              env={"PIP_NO_INDEX": "1", "PYTHONDONTWRITEBYTECODE": "1"})
    try:
        code, output = run(sb, "git", "reset", "--hard", task["base_commit"])
        if code:
            raise RuntimeError(f"{task['id']}: official image lacks the frozen base: {output[-400:]}")
        yield sb
    finally:
        sb.terminate()


def run(sb, *command, timeout=35, stdin=None):
    result = sb.exec("bash", "-c", 'exec "$@" 2>&1', "sh", *command, workdir="/testbed", timeout=timeout)
    if stdin is not None:
        result.stdin.write(stdin)
        result.stdin.write_eof()
        result.stdin.drain()
    output = result.stdout.read()
    return result.wait(), output


def put(sb, path, data):
    code, output = run(sb, "bash", "-c", 'cat > "$1"', "sh", path, stdin=data)
    if code:
        raise RuntimeError(f"could not write sandbox input: {output[-400:]}")


def apply(sb, patch):
    if not patch:
        return 0, ""
    put(sb, "/tmp/candidate.diff", patch)
    return run(sb, "git", "apply", "--", "/tmp/candidate.diff")


def development(sb, source):
    return run(sb, "/opt/miniconda3/envs/testbed/bin/python", "-c", source, timeout=45)


class NonReproducingBug(ValueError):
    """The public check already passes at the frozen buggy commit."""


def prepare_task(app, row, files, dev, order):
    task = {"id": row["instance_id"], "base_commit": row["base_commit"], "image": image_reference(row),
            "issue": row["problem_statement"], "dev": dev, "order": order}
    with checkout(app, task) as sb:
        source = {}
        for filename in files:
            path = f"sympy/{filename}"
            code, output = run(sb, "git", "show", f"HEAD:{path}")
            if code == 0:
                source[path] = output
        if not source:
            raise RuntimeError(f"{task['id']}: no proposed source files exist")
        code, output = development(sb, dev)
        if not code:
            raise NonReproducingBug(task["id"])
        if "Traceback" not in output or "ImportError" in output or "ModuleNotFoundError" in output:
            raise RuntimeError(f"{task['id']}: development check did not reproduce the reported bug: {output[-500:]}")
    return {**task, "source": source}


def prepare(app, dataset, root):
    rows = load_rows(dataset)
    rng = Random(SEED)
    jobs = []
    for n, (files, dev) in CASES.items():
        order = [DIRECT, LOOP]
        rng.shuffle(order)
        jobs.append((rows[f"sympy__sympy-{n}"], files, dev, order))
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(prepare_task, app, *job) for job in jobs]
        tasks, errors, excluded = [], [], []
        for future in futures:
            try:
                tasks.append(future.result())
            except NonReproducingBug as exc:
                excluded.append(str(exc))
            except (RuntimeError, OSError, ValueError, modal.exception.Error) as exc:
                errors.append(str(exc))
    if errors:
        raise RuntimeError("\n".join(errors))
    write_json(root / "blind.json", {"seed": SEED, "dataset_sha256": sha256(dataset.read_bytes()).hexdigest(),
                                   "tasks": tasks, "excluded_public_check_passed": excluded})
    print(f"Prepared {len(tasks)} reproducible bugs. Preflight exclusions: {excluded}", flush=True)


def make_patch(source, value):
    edits = value["edits"]
    if not 1 <= len(edits) <= 5:
        raise ValueError("expected 1 to 5 edits")
    changed = {}
    for edit in edits:
        path, before, after = (edit[k] for k in ("path", "before", "after"))
        if path not in source or not before or before == after:
            raise ValueError("invalid source edit")
        current = changed.get(path, source[path])
        if current.count(before) != 1:
            raise ValueError("source anchor must occur exactly once")
        changed[path] = current.replace(before, after, 1)
    parts = []
    for path, result in changed.items():
        try:
            ast.parse(result)
        except SyntaxError as exc:
            raise ValueError("edited source is not Python") from exc
        before = source[path].splitlines(keepends=True)
        after = (result.rstrip("\n") + "\n").splitlines(keepends=True)
        diff = "".join(difflib.unified_diff(before, after, f"a/{path}", f"b/{path}"))
        if diff:
            parts.append(f"diff --git a/{path} b/{path}\n{diff}")
    if not parts:
        raise ValueError("empty patch")
    return "".join(parts)


def prompt_for(task):
    context = "\n\n".join(_extract_relevant_slices(path, body, task["issue"] + task["dev"], 13500)
                          for path, body in task["source"].items())
    return ("Repair the reported mathematical behavior in the selected SymPy source. "
            "Return only the requested JSON edits. Copy each unique 'before' substring verbatim "
            "from the source, excluding line markers. Include enough surrounding text to locate "
            "it uniquely. Keep the change general and minimal. Modify only the provided production "
            "Python files. Do not change the tests or fetch any external data.\n\n"
            f"PUBLIC ISSUE\n{task['issue']}\n\n"
            f"DEVELOPMENT REPRODUCER\n{task['dev']}\n\nSOURCE\n{context}")


def infer_task(app, task, model, root):
    path = root / f"{task['id']}.json"
    record = json.loads(path.read_text()) if path.exists() else {}
    base = prompt_for(task)
    for arm in task["order"]:
        if arm in record:
            continue
        spent = Decimal(0)
        calls = 0
        calls_path = root / f"{task['id']}-{arm}-calls.json"
        saved = json.loads(calls_path.read_text()) if calls_path.exists() else []

        def call(prompt, schema, limit):
            nonlocal spent, calls
            if spent + model.estimate(prompt, limit) > TASK_CAP:
                raise ModelFailure("task_budget")
            signature = sha256(json.dumps([model.model_id, prompt, schema, limit], sort_keys=True).encode()).hexdigest()
            if calls < len(saved):
                entry = saved[calls]
                if entry["signature"] != signature:
                    raise RuntimeError("saved model call does not match the resumed experiment")
            else:
                entry = {"signature": signature}
                try:
                    answer = model.complete(prompt, schema, limit)
                except (ModelFailure, InfraError) as exc:
                    entry.update(usd=str(getattr(exc, "usd", Decimal(0))),
                                 error=exc.kind if isinstance(exc, ModelFailure) else "provider_transport")
                else:
                    entry.update(usd=str(answer.usd), text=answer.text)
                saved.append(entry)
                write_json(calls_path, saved)
            calls += 1
            spent += Decimal(entry["usd"])
            if "error" in entry:
                raise ModelFailure(entry["error"])
            return entry["text"]

        def test(patch):
            with checkout(app, task) as sb:
                code, output = apply(sb, patch)
                if not code:
                    code, output = development(sb, task["dev"])
            return [{"id": "public_reproducer", "passed": code == 0, "detail": output[-1800:]}]

        def explain(patch, failures):
            return ("\n\nPREVIOUS PATCH\n" + patch + "\n\nDEVELOPMENT FAILURE\n"
                    + failures[0]["detail"] + "\nReturn replacement edits against the original source.")

        result = quixbugs.repair_drafts(arm, 1 if arm == DIRECT else 3, SCHEMA, base, call,
                                        lambda value: make_patch(task["source"], value), test, explain, 1)
        record[arm] = {**result, "calls": calls, "usd": str(spent), "model": model.model_id}
        write_json(path, record)
        print(task["id"], arm, f"{calls} calls", f"${spent}", flush=True)
    return record


def grade_one(app, task, row, patch, log_path, *, test_seed=None):
    if patch is None:
        return {"resolved": False, "state": "no_patch", "regressions": []}
    spec = make_test_spec(row, namespace="swebench", arch="x86_64")
    with checkout(app, task) as sb:
        code, output = apply(sb, patch)
        if code:
            log_path.write_text(output)
            return {"resolved": False, "state": "apply_failed", "regressions": []}
        script = spec.eval_script
        command = ("bash", "/tmp/swebench-eval.sh")
        if test_seed is not None:
            before, start, remainder = script.partition(": '>>>>> Start Test Output'")
            test_commands, end, after = remainder.partition(": '>>>>> End Test Output'")
            marker = "bin/test "
            if not start or not end or marker not in test_commands:
                raise ValueError("expected a SymPy bin/test invocation between the official grading markers")
            script = before + start + test_commands.replace(marker, f"{marker}--seed {test_seed} ") + end + after
            command = ("env", "PYTHONHASHSEED=0", *command)
        put(sb, "/tmp/swebench-eval.sh", script)
        _, output = run(sb, *command, timeout=230)
    log_path.write_text(output)
    parsed, found = get_logs_eval(spec, str(log_path))
    if not found or not parsed:
        return {"resolved": False, "state": "grader_error", "regressions": []}
    pred = {"instance_id": task["id"], "model_patch": patch}
    result = get_eval_report(spec, pred, str(log_path), include_tests_status=True)[task["id"]]
    status = result.get("tests_status")
    if not status:
        return {"resolved": False, "state": "grader_error", "regressions": []}
    regressions = status["PASS_TO_PASS"]["failure"]
    return {"resolved": result["resolved"], "state": "scored", "regressions": regressions,
            "fail_to_pass": status["FAIL_TO_PASS"]}


def grade_task(app, task, row, root):
    identifier = task["id"]
    predictions = json.loads((root / f"{identifier}.json").read_text())
    results = {}
    for arm, patch in [("unmodified", ""), ("reference", row["patch"]),
                       *[(arm, predictions[arm]["program"]) for arm in (DIRECT, LOOP)]]:
        report_path = root / f"{identifier}-{arm}-grade.json"
        if report_path.exists():
            result = json.loads(report_path.read_text())
        else:
            result = grade_one(app, task, row, patch, root / f"{identifier}-{arm}.log")
            write_json(report_path, result)
        results[arm] = result
        print(identifier, arm, result["state"], result["resolved"], flush=True)
    reference, unmodified = results["reference"], results["unmodified"]
    valid = (reference["state"] == "scored" and reference["resolved"] and unmodified["state"] == "scored"
             and not unmodified["resolved"])
    for arm in (DIRECT, LOOP):
        new = set(results[arm]["regressions"]) - set(unmodified["regressions"])
        results[arm]["new_regressions"] = sorted(new)
    return {"id": identifier, "controls_valid": valid, "arms": results,
            "inference": {arm: {k: predictions[arm][k] for k in ("calls", "usd", "model", "error", "dev_all_passed")}
                          for arm in (DIRECT, LOOP)}}


def grade(app, study, dataset, root):
    if study["dataset_sha256"] != sha256(dataset.read_bytes()).hexdigest():
        raise ValueError("official dataset changed since preparation")
    rows = load_rows(dataset)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda task: grade_task(app, task, rows[task["id"]], root), study["tasks"]))
    valid = [row for row in results if row["controls_valid"] and
             all(row["arms"][arm]["state"] != "grader_error" for arm in (DIRECT, LOOP))]
    direct = {r["id"]: r["arms"][DIRECT]["resolved"] for r in valid}
    loop = {r["id"]: r["arms"][LOOP]["resolved"] for r in valid}
    costs = {arm: sum((Decimal(r["inference"][arm]["usd"]) for r in results), Decimal(0)) for arm in (DIRECT, LOOP)}
    report = {"model": CHEAPEST_CLAUDE_MODEL, "selected": len(results), "scorable": len(valid),
              "study_sha256": sha256((root / "blind.json").read_bytes()).hexdigest(),
              "paired": stats.paired_summary(direct, loop, costs[DIRECT], costs[LOOP]),
              "tasks": results}
    write_json(root / "results.json", report)
    print(json.dumps(report["paired"], indent=2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["prepare", "infer", "grade"])
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--env", type=Path)
    args = parser.parse_args()
    args.study.mkdir(mode=0o700, parents=True, exist_ok=True)
    app = modal.App(f"solaceo-sympy-{args.operation}")
    with modal.enable_output(), app.run():
        if args.operation == "prepare":
            prepare(app, args.dataset, args.study)
            return
        study = json.loads((args.study / "blind.json").read_text())
        if args.operation == "infer":
            model = ClaudeModel.from_env_file(args.env)
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(lambda task: infer_task(app, task, model, args.study), study["tasks"]))
        else:
            grade(app, study, args.dataset, args.study)


if __name__ == "__main__":
    main()

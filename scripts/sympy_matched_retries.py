"""Matched-budget SymPy study with a shared first draft and disjoint dev checks.

Run prepare, infer, and grade in the SWE-bench environment documented in
sympy_repair_pilot.py. Only prepare and grade receive the dataset. Preparation
uses the trusted reference patch to validate the new checks before inference.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
from random import Random
import re
from urllib.error import HTTPError

import modal

import sympy_repair_pilot as pilot
from sympy_feedback_cases import CASES
from sympy_contract_cases import DIAGNOSTIC_PROBES, FRESH_CASES
from sympy_numeric_cases import NUMERIC_CASES, NUMERIC_GUARDS, NUMERIC_REPLAY_PROBES
from sympy_shared_draft import WORKERS, model_call
from solaceo_autonomous.campaign import stats
from solaceo_autonomous.campaign.core import write_json
from solaceo_autonomous.campaign.providers import ClaudeModel


ARMS = ("blind", "feedback")
REVISIONS = 2
TOKENS = 4000
SEED = 492171
PYTHON = "/opt/miniconda3/envs/testbed/bin/python"
TEST_FILE = re.compile(r"sympy/[A-Za-z0-9_./-]+/test_[A-Za-z0-9_]+\.py")
TEST_NAME = re.compile(r"\btest_[A-Za-z0-9_]+\b")
PASSED_LINE = re.compile(r"^\s*test_\S+\s+ok\s*$", re.MULTILINE)
MAX_TEST_OUTPUT = 1600
TIMEOUTS = (modal.exception.ExecTimeoutError, modal.exception.SandboxTimeoutError)


def development_script(setup, expectation):
    return f"{setup}\nassert ({expectation}), 'Expected: ' + {expectation!r}"


def safe_run(sb, *command, timeout):
    try:
        return pilot.run(sb, *command, timeout=timeout)
    except modal.exception.ExecTimeoutError:
        return 124, "Development check timed out."


def regression(sb, path):
    return safe_run(sb, "env", "PYTHONHASHSEED=0", PYTHON, "bin/test", "-C", "--verbose", path, timeout=28)


def regression_candidates(sb, row, paths):
    spec = pilot.make_test_spec(row, namespace="swebench", arch="x86_64")
    official_paths = set(TEST_FILE.findall(spec.eval_script))
    official_names = set(TEST_NAME.findall(" ".join([*spec.FAIL_TO_PASS, *spec.PASS_TO_PASS])))
    parents = {PurePosixPath(path).parent for path in paths}
    components = {parent.parts[1] for parent in parents}
    code, output = pilot.run(sb, "git", "ls-files", "sympy/**/tests/test_*.py")
    if code:
        raise RuntimeError("could not enumerate upstream tests")
    candidates = []
    for path in output.splitlines():
        if not TEST_FILE.fullmatch(path) or path in official_paths:
            continue
        parsed = PurePosixPath(path)
        folder = parsed.parent.parent
        if folder.parts[1] in components:
            candidates.append(path)
    if not candidates:
        return
    title = row["problem_statement"].partition("\n")[0]
    symbols = set(re.findall(r"[A-Za-z][A-Za-z0-9_]{3,}", title.casefold()))
    symbols -= {"does", "with", "when", "from", "that", "function", "functions", "issue", "wrong", "incorrect"}
    symbols.update(PurePosixPath(src).stem for src in paths)
    pattern = r"(^|[^[:alnum:]_])(" + "|".join(map(re.escape, sorted(symbols))) + r")([^[:alnum:]_]|$)"
    code, mentions = pilot.run(sb, "git", "grep", "-ilE", pattern, "HEAD", "--", *candidates)
    relevant = {path.removeprefix("HEAD:") for path in mentions.splitlines()} if code == 0 else set()

    def priority(path):
        parsed = PurePosixPath(path)
        matching = any(parsed.stem == f"test_{PurePosixPath(src).stem}" for src in paths)
        return (not matching, path not in relevant, parsed.parent.parent not in parents, len(parsed.parts), path)

    for path in sorted(candidates, key=priority)[:12]:
        code, contents = pilot.run(sb, "git", "show", f"HEAD:{path}")
        if code or set(TEST_NAME.findall(contents)) & official_names:
            continue
        yield path


def run_probes(sb, probes):
    output = {}
    for name, source in probes.items():
        code, text = safe_run(sb, "env", "PYTHONHASHSEED=0", PYTHON, "-c", source, timeout=35)
        output[name] = {"passed": code == 0, "detail": text[-MAX_TEST_OUTPUT:]}
    return output


def checks(sb, task):
    output = run_probes(sb, {"reproducer": task["reproducer"], "edge": task["edge"],
                             **task.get("contracts", {}), **task.get("numeric_guards", {})})
    for name in task.get("preserve_contracts", []):
        output[name]["preserve"] = True
    if task["neighbor"]:
        code, text = regression(sb, task["neighbor"])
        total = len(PASSED_LINE.findall(text))
        output["upstream"] = {"passed": code == 0 and total > 0, "tests_passed": total,
                              "detail": text[-MAX_TEST_OUTPUT:]}
    return output


def build_task(app, row, case, order, contracts, *, numeric=False):
    paths, setup, reproduction, edge = case
    identifier = row["instance_id"]
    try:
        image = pilot.image_reference(row)
    except HTTPError as exc:
        if exc.code == 404:
            return {"id": identifier, "excluded": "published_benchmark_image_unavailable"}
        raise
    task = {"id": identifier, "base_commit": row["base_commit"], "image": image,
            "issue": row["problem_statement"], "order": order,
            "reproducer": development_script(setup, reproduction), "edge": development_script(setup, edge),
            "neighbor": None, "source": {},
            "contracts": {name: development_script(setup, expectation) for name, expectation in contracts.items()}}
    task["dev"] = task["reproducer"]
    stable_numeric = {}
    with pilot.checkout(app, task) as sb:
        for filename in paths.split():
            path = f"sympy/{filename}"
            code, contents = pilot.run(sb, "git", "show", f"HEAD:{path}")
            if code == 0:
                task["source"][path] = contents
        code, detail = safe_run(sb, "env", "PYTHONHASHSEED=0", PYTHON, "-c", task["reproducer"], timeout=35)
        if code == 0:
            return {"id": identifier, "excluded": "base_reproducer_already_passes"}
        if code == 124 or "Traceback" not in detail or not task["source"]:
            return {"id": identifier, "excluded": "base_reproducer_unavailable"}
        for index, candidate in enumerate(regression_candidates(sb, row, task["source"])):
            if index >= 3:
                break
            code, stdout = regression(sb, candidate)
            matching = PASSED_LINE.findall(stdout)
            if code == 0 and matching:
                task["neighbor"] = candidate
                task["base_upstream_passed"] = len(matching)
                break
        if task["neighbor"] is None and task["contracts"]:
            baseline = run_probes(sb, task["contracts"])
            task["preserve_contracts"] = [name for name, verdict in baseline.items() if verdict["passed"]]
        if numeric:
            numeric_baseline = run_probes(sb, NUMERIC_GUARDS)
            stable_numeric = {name: NUMERIC_GUARDS[name] for name, result in numeric_baseline.items() if result["passed"]}
    with pilot.checkout(app, task) as sb:
        code, _ = pilot.apply(sb, row["patch"])
        if code:
            return {"id": identifier, "excluded": "reference_patch_did_not_apply"}
        reference = checks(sb, task)
        if numeric:
            numeric_reference = run_probes(sb, stable_numeric)
            task["numeric_guards"] = {name: stable_numeric[name] for name, result in numeric_reference.items()
                                      if result["passed"]}
            task.setdefault("preserve_contracts", []).extend(task["numeric_guards"])
    incompatible = [key for key, result in reference.items() if not result["passed"]]
    if incompatible:
        return {"id": identifier, "excluded": "reference_fails_development", "checks": incompatible}
    if numeric and not task["numeric_guards"]:
        return {"id": identifier, "excluded": "no_stable_numeric_guard"}
    if task["neighbor"] is None and not task.get("preserve_contracts"):
        return {"id": identifier, "excluded": "no_passing_development_regression_control"}
    return task


def prepare(app, dataset, root, cohort):
    rows = pilot.load_rows(dataset)
    rng = Random(SEED)
    cases = {"matched": {number: (case, {}) for number, case in CASES.items()},
             "contracts": FRESH_CASES, "numeric": NUMERIC_CASES}[cohort]

    def prepare_case(number):
        identifier = f"sympy__sympy-{number}"
        path = root / f"{identifier}-prepared.json"
        if path.exists():
            return json.loads(path.read_text())
        case, contracts = cases[number]
        record = build_task(app, rows[identifier], case, orders[number], contracts, numeric=cohort == "numeric")
        write_json(path, record)
        print(identifier, record.get("excluded") or record.get("neighbor") or record["preserve_contracts"], flush=True)
        return record

    orders = {}
    for number in cases:
        order = list(ARMS)
        rng.shuffle(order)
        orders[number] = order
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        records = list(pool.map(prepare_case, cases))
    tasks = [item for item in records if "excluded" not in item]
    excluded = [item for item in records if "excluded" in item]
    write_json(root / "blind.json", {"dataset_sha256": sha256(dataset.read_bytes()).hexdigest(),
                                    "seed": SEED, "cohort": cohort, "tasks": tasks, "excluded": excluded})
    print(f"Prepared {len(tasks)} matched cases from {len(records)} candidates", flush=True)


def decode_draft(text, source):
    """Allow only bounded formatting normalization before exact patch compilation."""
    stripped = text.strip().removeprefix("\ufeff").strip()
    fenced = re.fullmatch(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", stripped, flags=re.DOTALL)
    if fenced:
        stripped = fenced[1]
    try:
        value = json.loads(stripped)
    except ValueError as exc:
        raise ValueError("Response must contain one JSON edit object.") from exc
    if not isinstance(value, dict) or set(value) != {"edits"} or not isinstance(value["edits"], list):
        raise ValueError("Expected a JSON object with an edits array.")
    for edit in value["edits"]:
        if not isinstance(edit, dict) or set(edit) != {"path", "before", "after"}:
            raise ValueError("Each edit needs exactly path, before, and after.")
        if not all(isinstance(value, str) for value in edit.values()):
            raise ValueError("Each edit field must be a string.")
        for field in ("before", "after"):
            edit[field] = edit[field].replace("\r\n", "\n")
    patch = pilot.make_patch(source, value)
    return patch, fenced is not None or stripped != text or json.loads(stripped) != value


def validate_draft(app, task, patch):
    try:
        with pilot.checkout(app, task) as sb:
            code, detail = pilot.apply(sb, patch)
            if code:
                return None, f"Patch does not apply to the original checkout. {detail[-600:]}"
            return checks(sb, task), None
    except TIMEOUTS:
        return {name: {"passed": False, "detail": "Development checks timed out.",
                       "preserve": name in task.get("preserve_contracts", [])}
                for name in ("reproducer", "edge", "upstream", *task.get("contracts", {}), *task.get("numeric_guards", {}))
                if task.get("neighbor") or name != "upstream"}, None


def materialize(app, task, row, cache):
    if "error" in row:
        return {"patch": None, "tests": None, "error": row["error"], "normalized": False}
    try:
        patch, normalized = decode_draft(row["text"], task["source"])
    except ValueError as exc:
        return {"patch": None, "tests": None, "error": str(exc), "normalized": False}
    if patch not in cache:
        cache[patch] = validate_draft(app, task, patch)
    tested, error = cache[patch]
    return {"patch": patch if error is None else None, "tests": tested, "error": error,
            "normalized": normalized}


def rank(draft):
    tests = draft["tests"]
    if not tests:
        return -1, -1
    # Protect passing upstream behavior before favoring a narrow fix.
    preserves = (tests.get("upstream", {"passed": True})["passed"]
                 and all(check["passed"] for check in tests.values() if check.get("preserve")))
    return int(preserves), sum(t["passed"] for t in tests.values())


def result_for(root, task_id, slot, model, prompt):
    return model_call(root, task_id, slot, model, prompt, pilot.SCHEMA, TOKENS)


def infer_task(app, task, model, root):
    identifier = task["id"]
    path = root / f"{identifier}-predictions.json"
    if path.exists():
        return
    base = pilot.prompt_for(task) + "\n\nNEIGHBORING BEHAVIOR CHECK\n" + task["edge"]
    if task["neighbor"]:
        base += f"\n\nThe unchanged upstream regression file is {task['neighbor']}."
    if task.get("preserve_contracts"):
        base += "\n\nPreserve these currently passing contracts: " + ", ".join(task["preserve_contracts"])
    for name, source in {**task.get("contracts", {}), **task.get("numeric_guards", {})}.items():
        base += f"\n\nDEVELOPMENT CONTRACT ({name})\n" + source
    cache = {}
    first = result_for(root, identifier, "initial", model, base)
    initial = materialize(app, task, first, cache)
    shared = initial
    recovery = None
    if shared["patch"] is None and first.get("error") not in {"provider_transport", "refusal"}:
        recovery = result_for(
            root, identifier, "recovery", model,
            base + "\n\nThe shared draft was unusable. Produce one corrected edit object against the original source. "
            + "Validation error: " + initial["error"]
            + "\nPrevious response (if available): " + first.get("text", "")[:3500],
        )
        shared = materialize(app, task, recovery, cache)

    arms = {}
    triggered = shared["tests"] is not None and any(not x["passed"] for x in shared["tests"].values())
    for arm in task["order"]:
        attempts, spent = [], Decimal(0)
        previous = shared
        if triggered:
            for revision in range(REVISIONS):
                prompt = (base + "\n\nReview the previous patch and return a complete replacement edit object "
                          "against the original source. If the patch is already sound, you may return equivalent edits."
                          + "\n\nPREVIOUS PATCH\n" + (previous["patch"] or shared["patch"]))
                if previous["error"]:
                    prompt += "\nPatch-format or application error: " + previous["error"]
                if arm == "feedback" and previous["tests"]:
                    for name, check in previous["tests"].items():
                        if not check["passed"]:
                            prompt += "\nDevelopment check failed (" + name + "):\n" + check["detail"]
                    prompt += "\nPassing development checks: " + ", ".join(
                        name for name, check in previous["tests"].items() if check["passed"]
                    )
                response = result_for(root, identifier, f"{arm}-{revision}", model, prompt)
                spent += Decimal(response["usd"])
                previous = materialize(app, task, response, cache)
                attempts.append(previous)
        choice = max([shared, *attempts], key=rank)
        arms[arm] = {"patch": choice["patch"], "checks": choice["tests"],
                     "selected_attempt": next(index for index, draft in enumerate([shared, *attempts]) if draft is choice),
                     "attempts": [{"tests": draft["tests"], "error": draft["error"]} for draft in attempts],
                     "calls": len(attempts), "usd": str(spent)}
    if arms["blind"]["calls"] != arms["feedback"]["calls"]:
        raise RuntimeError("unbalanced retries")
    first_sha = sha256(shared["patch"].encode()).hexdigest() if shared["patch"] is not None else None
    write_json(path, {"id": identifier, "model": model.model_id, "triggered": triggered,
                      "first_usable_before_recovery": initial["patch"] is not None,
                      "normalization_applied": initial["normalized"],
                      "initial_error": initial["error"], "shared": shared, "shared_sha256": first_sha,
                      "initial_usd": first["usd"], "recovery_called": recovery is not None,
                      "recovery_usd": "0" if recovery is None else recovery["usd"], "arms": arms})
    print(identifier, f"triggered={triggered}", f"recovery={recovery is not None}",
          f"retries={arms['blind']['calls']}/{arms['feedback']['calls']}", flush=True)


def grade_task(app, task, row, root, test_seed):
    identifier = task["id"]
    receipts = json.loads((root / f"{identifier}-predictions.json").read_text())
    outcomes, seen = {}, {}
    for arm, patch in [("unmodified", ""), ("reference", row["patch"]), ("shared", receipts["shared"]["patch"]),
                       *[(arm, receipts["arms"][arm]["patch"]) for arm in ARMS]]:
        if patch not in seen:
            path = root / f"{identifier}-{arm}-official.json"
            if path.exists():
                result = json.loads(path.read_text())
            else:
                try:
                    result = pilot.grade_one(app, task, row, patch, root / f"{identifier}-{arm}-official.log",
                                             test_seed=test_seed)
                except TIMEOUTS:
                    result = {"resolved": False, "state": "timeout", "regressions": []}
                write_json(path, result)
            seen[patch] = result
            print(identifier, arm, result["state"], result["resolved"], flush=True)
        outcomes[arm] = seen[patch]
    reference, base = outcomes["reference"], outcomes["unmodified"]
    valid = (reference["state"] == base["state"] == "scored" and reference["resolved"] and not base["resolved"])
    return {"id": identifier, "checks": task["neighbor"], "preserve_contracts": task.get("preserve_contracts", []),
            "controls_valid": valid, "outcomes": outcomes,
            "triggered": receipts["triggered"], "shared_sha256": receipts["shared_sha256"],
            "recovery_called": receipts["recovery_called"], "initial_error": receipts["initial_error"],
            "recovery_produced_patch": receipts["recovery_called"] and receipts["shared"]["patch"] is not None,
            "shared_dev": {name: result["passed"] for name, result in (receipts["shared"]["tests"] or {}).items()},
            "normalization_applied": receipts["normalization_applied"],
            "arms": {arm: {key: receipts["arms"][arm][key] for key in ("selected_attempt", "calls", "usd")}
                     for arm in ARMS},
            "shared_usd": str(Decimal(receipts["initial_usd"]) + Decimal(receipts["recovery_usd"])),
            "new_regressions": {arm: sorted(set(outcomes[arm]["regressions"]) - set(outcomes["shared"]["regressions"]))
                                for arm in ARMS}}


def grade(app, study, dataset, root):
    if study["dataset_sha256"] != sha256(dataset.read_bytes()).hexdigest():
        raise ValueError("dataset differs from frozen study")
    rows = pilot.load_rows(dataset)
    test_seed = SEED if study.get("cohort") == "numeric" else None
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(lambda task: grade_task(app, task, rows[task["id"]], root, test_seed), study["tasks"]))
    valid = [row for row in results if row["controls_valid"]]
    triggered = [row for row in valid if row["triggered"]]

    def pairs(cohort):
        resolved = {arm: {r["id"]: r["outcomes"][arm]["resolved"] for r in cohort} for arm in ARMS}
        totals = {arm: sum((Decimal(r["arms"][arm]["usd"]) for r in cohort), Decimal(0)) for arm in ARMS}
        return stats.paired_summary(resolved["blind"], resolved["feedback"], totals["blind"], totals["feedback"])

    report = {"cohort": study.get("cohort", "matched"), "selected": len(study["tasks"]) + len(study["excluded"]),
              "scored": len(valid), "official_test_seed": test_seed,
              "preflight_excluded": study["excluded"], "dataset_sha256": study["dataset_sha256"],
              "blind_sha256": sha256((root / "blind.json").read_bytes()).hexdigest(),
              "shared_resolved": sum(row["outcomes"]["shared"]["resolved"] for row in valid),
              "shared_usd": str(sum((Decimal(row["shared_usd"]) for row in results), Decimal(0))),
              "paired": pairs(valid), "triggered_paired": pairs(triggered), "tasks": results}
    write_json(root / "results.json", report)
    print(json.dumps({key: report[key] for key in ("paired", "triggered_paired", "shared_resolved", "shared_usd")},
                     indent=2), flush=True)


def diagnose(app, dataset, prior, root, cohort):
    probes = {13091: NUMERIC_REPLAY_PROBES} if cohort == "numeric" else DIAGNOSTIC_PROBES
    previous = json.loads((prior / "blind.json").read_text())
    if previous["dataset_sha256"] != sha256(dataset.read_bytes()).hexdigest():
        raise ValueError("diagnostic dataset differs from the frozen study")
    tasks = {task["id"]: task for task in previous["tasks"]}
    rows = pilot.load_rows(dataset)

    def replay(number):
        identifier = f"sympy__sympy-{number}"
        task = tasks[identifier]
        receipt = json.loads((prior / f"{identifier}-predictions.json").read_text())
        saved = receipt["shared"]["patch"]
        if sha256(saved.encode()).hexdigest() != receipt["shared_sha256"]:
            raise ValueError(f"{identifier}: saved patch digest mismatch")
        cases = {}
        official = {}
        for name, patch in (("saved", saved), ("reference", rows[identifier]["patch"])):
            with pilot.checkout(app, task) as sb:
                code, detail = pilot.apply(sb, patch)
                if code:
                    raise RuntimeError(f"{identifier}: {name} patch could not apply: {detail[-250:]}")
                cases[name] = run_probes(sb, probes[number])
            if cohort == "numeric":
                official[name] = pilot.grade_one(app, task, rows[identifier], patch,
                                                root / f"{identifier}-{name}-replay.log", test_seed=7974119)
        row = {"id": identifier, "saved_sha256": receipt["shared_sha256"], "official": official, **cases}
        print(identifier, {arm: {key: result["passed"] for key, result in checks.items()}
                           for arm, checks in cases.items()}, flush=True)
        return row

    with ThreadPoolExecutor(max_workers=len(probes)) as pool:
        replays = list(pool.map(replay, probes))
    valid = [row["id"] for row in replays if all(x["passed"] for x in row["reference"].values())
             and any(not x["passed"] for x in row["saved"].values())]
    write_json(root / "diagnosis.json", {"detected": valid, "cases": replays})
    if len(valid) != len(probes):
        raise RuntimeError(f"Diagnostic probes distinguished {len(valid)} of {len(probes)} fixtures")



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["diagnose", "prepare", "infer", "grade"])
    parser.add_argument("--cohort", choices=["matched", "contracts", "numeric"], default="matched")
    parser.add_argument("--prior", type=Path)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--env", type=Path)
    args = parser.parse_args()
    args.study.mkdir(mode=0o700, parents=True, exist_ok=True)
    app = modal.App(f"solaceo-sympy-matched-{args.operation}")
    with modal.enable_output(), app.run():
        if args.operation == "diagnose":
            diagnose(app, args.dataset, args.prior, args.study, args.cohort)
        elif args.operation == "prepare":
            prepare(app, args.dataset, args.study, args.cohort)
        else:
            study = json.loads((args.study / "blind.json").read_text())
            if args.operation == "grade":
                grade(app, study, args.dataset, args.study)
            else:
                model = ClaudeModel.from_env_file(args.env)
                with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                    list(pool.map(lambda task: infer_task(app, task, model, args.study), study["tasks"]))


if __name__ == "__main__":
    main()

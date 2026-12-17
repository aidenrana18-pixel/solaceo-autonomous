"""Measure test-guided repair against the exact same first draft on new SymPy issues.

Use the same Python and SWE-bench environment as sympy_repair_pilot.py. Each
entry gives a public reproducer and source paths selected from public reports.
Run prepare, infer and grade. Only prepare and grade take the dataset path.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

import modal

import sympy_repair_pilot as pilot
from solaceo_autonomous.campaign import quixbugs, stats
from solaceo_autonomous.campaign.core import InfraError, write_json
from solaceo_autonomous.campaign.providers import ClaudeModel, ModelFailure


CASES = {
    11618: ("geometry/point.py",
            "from sympy import Point, sqrt\nassert Point(2,0).distance(Point(1,0,2)) == sqrt(5)"),
    12096: ("core/function.py core/evalf.py",
            "from sympy.utilities.lambdify import implemented_function\n"
            "square = implemented_function('square', lambda x: x**2)\n"
            "double = implemented_function('double', lambda x: 2*x)\n"
            "assert square(double(2)).evalf() == 16.0"),
    12481: ("combinatorics/permutations.py",
            "from sympy.combinatorics import Permutation\n"
            "assert Permutation([[0,1],[0,1]]) == Permutation([0,1])"),
    13031: ("matrices/common.py matrices/matrices.py matrices/dense.py",
            "from sympy import Matrix\nassert Matrix.hstack(*(Matrix.zeros(0,n) for n in range(4))).shape == (0,6)"),
    13372: ("core/evalf.py",
            "from sympy import Max, Mul, symbols\nx,y = symbols('x y')\n"
            "assert Mul(Max(0,y),x,evaluate=False).evalf() == x*Max(0,y)"),
    13480: ("functions/elementary/hyperbolic.py",
            "from sympy import Symbol, coth, log, tan\nx = Symbol('x')\n"
            "assert coth(log(tan(x))).subs(x,2).is_number"),
    13615: ("sets/sets.py sets/handlers/intersection.py",
            "from sympy import Complement, FiniteSet, Interval, symbols\nx,y = symbols('x y')\n"
            "result = Complement(FiniteSet(x,y,2),Interval(-10,10))\n"
            "assert isinstance(result, Complement), repr(result)"),
    13757: ("polys/polytools.py core/expr.py core/decorators.py",
            "from sympy import Poly, Symbol\nx = Symbol('x')\nassert x*Poly(x) == Poly(x**2,x)"),
    13877: ("matrices/matrices.py matrices/determinant.py",
            "from sympy import Matrix, Symbol\na = Symbol('a')\n"
            "assert Matrix([[i+a*j for i in range(5)] for j in range(5)]).det() == 0"),
    13974: ("physics/quantum/tensorproduct.py",
            "from sympy.physics.quantum import TensorProduct, tensor_product_simp\n"
            "t = TensorProduct(1,1)\nassert tensor_product_simp(t*t) == t"),
    14711: ("physics/vector/vector.py",
            "from sympy.physics.vector import ReferenceFrame\nn = ReferenceFrame('N')\n"
            "assert sum([n.x,0*n.x]) == n.x"),
    15017: ("tensor/array/ndim_array.py tensor/array/dense_ndim_array.py",
            "from sympy import Array\na = Array(3)\nassert len(a) == len(list(a)) == 1"),
    16450: ("simplify/simplify.py core/symbol.py",
            "from sympy import Symbol, posify\nx = Symbol('x',finite=True)\n"
            "assert posify(x)[0].is_finite is True"),
    16597: ("core/assumptions.py",
            "from sympy import Symbol\nassert Symbol('m',even=True).is_finite is True"),
    17139: ("simplify/fu.py simplify/trigsimp.py",
            "from sympy import I, Symbol, cos, simplify\nx = Symbol('x')\n"
            "assert simplify(cos(x)**I) == cos(x)**I"),
    17318: ("simplify/sqrtdenest.py simplify/radsimp.py",
            "from sympy import I,sqrt,sqrtdenest\nx = (3-sqrt(2)*sqrt(4+3*I)+3*I)/2\n"
            "assert abs(complex((sqrtdenest(x)-x).evalf())) < 1e-9"),
    17655: ("geometry/point.py core/expr.py",
            "from sympy import Point, sympify\np,q = Point(0,0),Point(1,1)\n"
            "assert p + sympify(2.0)*q == p + q*sympify(2.0)"),
    18211: ("solvers/solveset.py core/relational.py",
            "from sympy import ConditionSet, Eq, Symbol, cos, sin\nn = Symbol('n')\n"
            "assert isinstance(Eq(n*cos(n)-3*sin(n),0).as_set(), ConditionSet)"),
    18698: ("polys/polytools.py polys/sqfreetools.py",
            "from sympy import Symbol, sqf_list\nx = Symbol('x')\n"
            "factors = sqf_list((x*x+1)*(x-1)**2*(x-2)**3*(x-3)**3)[1]\n"
            "assert [f.expand() for f,n in factors if n == 3] == [x*x-5*x+6]"),
    19040: ("polys/polytools.py polys/factortools.py",
            "from sympy import I, expand, factor, symbols\nx,y = symbols('x y')\n"
            "p = expand((x-1)*(y-1))\nassert expand(factor(p,extension=[I])) == p"),
    19783: ("physics/quantum/dagger.py physics/quantum/operator.py",
            "from sympy.physics.quantum import Dagger, IdentityOperator, Operator\n"
            "a = Dagger(Operator('A'))\nassert a*IdentityOperator() == a"),
    19954: ("combinatorics/perm_groups.py",
            "from sympy.combinatorics import DihedralGroup\nassert DihedralGroup(18).sylow_subgroup(p=2).order() == 4"),
    21596: ("sets/sets.py sets/fancysets.py sets/handlers/intersection.py",
            "from sympy import I, Lambda, S, Symbol, imageset\nn = Symbol('n')\n"
            "generates = imageset(Lambda(n,n+(n-1)*(n+1)*I),S.Integers)\n"
            "assert 2 not in generates.intersect(S.Reals)"),
    21847: ("polys/monomials.py",
            "from sympy import itermonomials, symbols\na,b,c = symbols('a b c')\n"
            "assert a*b**2 in set(itermonomials([a,b,c],3,min_degrees=3))"),
    23413: ("matrices/normalforms.py polys/matrices/normalforms.py",
            "from sympy import Matrix\nfrom sympy.matrices.normalforms import hermite_normal_form\n"
            "flipped_transpose = Matrix([[1,12],[0,8],[0,5]])\n"
            "assert hermite_normal_form(flipped_transpose)[::-1,::-1].T == Matrix([[5,8,0],[0,0,1]])"),
    23824: ("physics/hep/gamma_matrices.py",
            "from sympy.physics.hep.gamma_matrices import GammaMatrix as G, LorentzIndex, kahane_simplify\n"
            "from sympy.tensor.tensor import tensor_indices\n"
            "mu,rho,sigma = tensor_indices('mu rho sigma',LorentzIndex)\n"
            "assert kahane_simplify(G(rho)*G(sigma)*G(mu)*G(-mu)).equals(4*G(rho)*G(sigma))"),
    24066: ("physics/units/unitsystem.py physics/units/systems/si.py",
            "from sympy import exp\nfrom sympy.physics import units\nfrom sympy.physics.units.systems.si import SI\n"
            "result = SI._collect_factor_and_dimension(100+exp(units.second/(units.ohm*units.farad)))\n"
            "assert SI.get_dimension_system().is_dimensionless(result[1])"),
    24443: ("combinatorics/homomorphisms.py",
            "from sympy.combinatorics import DihedralGroup\nfrom sympy.combinatorics.homomorphisms import homomorphism\n"
            "g = DihedralGroup(3)\nf = homomorphism(g,g,g.generators,g.generators)\n"
            "assert all(f(x) == x for x in g.generators)"),
    24539: ("polys/rings.py",
            "from sympy import ZZ, ring, symbols\n_,x,y,z = ring('x,y,z',ZZ)\nu,v,w = symbols('u v w')\n"
            "assert (3*x*x*y-x*y*z+7*z**3+1).as_expr(u,v,w) == 3*u*u*v-u*v*w+7*w**3+1"),
    24661: ("parsing/sympy_parser.py",
            "from sympy import Lt\nfrom sympy.parsing.sympy_parser import parse_expr\n"
            "assert parse_expr('1 < 2',evaluate=False) == Lt(1,2,evaluate=False)"),
}
WORKERS = 7
DIRECT, LOOP = pilot.DIRECT, pilot.LOOP


def prepare_task(app, row, files, development):
    try:
        return pilot.prepare_task(app, row, files.split(), development, [DIRECT, LOOP])
    except pilot.NonReproducingBug:
        return {"id": row["instance_id"], "excluded": "public_reproducer_already_passed"}
    except RuntimeError as exc:
        if "development check did not reproduce" not in str(exc):
            raise
        return {"id": row["instance_id"], "excluded": "public_reproducer_unusable"}


def prepare(app, dataset, root):
    rows = pilot.load_rows(dataset)
    jobs = [(rows[f"sympy__sympy-{n}"], *case) for n, case in CASES.items()]
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        outcomes = list(pool.map(lambda args: prepare_task(app, *args), jobs))
    tasks = [row for row in outcomes if "excluded" not in row]
    excluded = [row for row in outcomes if "excluded" in row]
    write_json(root / "blind.json", {"dataset_sha256": sha256(dataset.read_bytes()).hexdigest(),
                                    "protocol": "shared-first-draft", "tasks": tasks, "excluded": excluded})
    print(f"Prepared {len(tasks)} tasks; exclusions: {excluded}", flush=True)


def model_call(root, task_id, iteration, model, prompt, schema, limit):
    path = root / f"{task_id}-call-{iteration}.json"
    signature = sha256(json.dumps([model.model_id, prompt, schema, limit], sort_keys=True).encode()).hexdigest()
    if path.exists():
        row = json.loads(path.read_text())
        if row["signature"] != signature:
            raise RuntimeError(f"{task_id}: changed prompt at call {iteration}")
        return row
    row = {"signature": signature}
    try:
        reply = model.complete(prompt, schema, limit)
    except (ModelFailure, InfraError) as exc:
        row.update(usd=str(getattr(exc, "usd", Decimal(0))),
                   error=exc.kind if isinstance(exc, ModelFailure) else "provider_transport")
    else:
        row.update(usd=str(reply.usd), text=reply.text)
    write_json(path, row)
    return row


def infer_one(app, task, model, root):
    path = root / f"{task['id']}.json"
    if path.exists():
        return
    prompt = pilot.prompt_for(task)
    first = model_call(root, task["id"], 0, model, prompt, pilot.SCHEMA, 4000)
    try:
        patch = None if "error" in first else pilot.make_patch(task["source"], json.loads(first["text"]))
    except (KeyError, ValueError, TypeError):
        patch = None
    first_sha = None if patch is None else sha256(patch.encode()).hexdigest()
    calls = 0
    cost = Decimal(0)

    def call(text, schema, limit):
        nonlocal calls, cost
        step = calls
        calls += 1
        if step == 0:
            # The first loop invocation must replay the exact bytes given to the baseline.
            if text != prompt or schema != pilot.SCHEMA or limit != 4000:
                raise RuntimeError("initial loop invocation diverged from the shared draft")
            return first["text"]
        if Decimal(first["usd"]) + cost + model.estimate(text, limit) > pilot.TASK_CAP:
            raise ModelFailure("task_budget")
        row = model_call(root, task["id"], step, model, text, schema, limit)
        cost += Decimal(row["usd"])
        if "error" in row:
            raise ModelFailure(row["error"])
        return row["text"]

    def test(candidate):
        with pilot.checkout(app, task) as sb:
            code, output = pilot.apply(sb, candidate)
            if not code:
                code, output = pilot.development(sb, task["dev"])
        return [{"id": "public_reproducer", "passed": code == 0, "detail": output[-1800:]}]

    def explain(candidate, failures):
        return ("\n\nPREVIOUS PATCH\n" + candidate + "\n\nDEVELOPMENT FAILURE\n"
                + failures[0]["detail"] + "\nReturn replacement edits against the original source.")

    # No patch means there is no patch to test and no execution feedback to send.
    if patch is None:
        result = {"program": None, "log": [], "error": first.get("error", "invalid_response"),
                  "dev_all_passed": None}
    else:
        result = quixbugs.repair_drafts(LOOP, 3, pilot.SCHEMA, prompt, call,
                                       lambda value: pilot.make_patch(task["source"], value),
                                       test, explain, 1)
        if result["log"][0]["draft_sha256"] != quixbugs.digest(patch):
            raise RuntimeError("baseline patch and first loop draft differ")
    write_json(path, {
        DIRECT: {"program": patch, "calls": 1, "usd": first["usd"],
                 "error": first.get("error", None if patch else "invalid_response"),
                 "model": model.model_id, "dev_all_passed": None},
        LOOP: {**result, "calls": max(0, calls - 1), "usd": str(cost), "model": model.model_id},
        "shared_sha256": first_sha,
    })
    print(task["id"], f"feedback calls={max(0, calls-1)}", f"changed={patch != result['program']}", flush=True)


def grade_one_task(app, task, row, root):
    identifier = task["id"]
    predictions = json.loads((root / f"{identifier}.json").read_text())
    shared, final = (predictions[arm]["program"] for arm in (DIRECT, LOOP))
    results = {}
    for arm, patch in [("unmodified", ""), ("reference", row["patch"]), (DIRECT, shared), (LOOP, final)]:
        if arm == LOOP and final == shared:
            results[arm] = results[DIRECT]
            continue
        report = root / f"{identifier}-{arm}-grade.json"
        if report.exists():
            result = json.loads(report.read_text())
        else:
            result = pilot.grade_one(app, task, row, patch, root / f"{identifier}-{arm}.log")
            if arm == "reference" and result["resolved"]:
                with pilot.checkout(app, task) as sb:
                    code, output = pilot.apply(sb, patch)
                    if code == 0:
                        code, output = pilot.development(sb, task["dev"])
                result["reference_passed_dev"] = code == 0
            write_json(report, result)
        results[arm] = result
        print(identifier, arm, result["state"], result["resolved"], flush=True)
    base, reference = results["unmodified"], results["reference"]
    controls_valid = (base["state"] == "scored" and not base["resolved"]
                      and reference["state"] == "scored" and reference["resolved"]
                      and reference.get("reference_passed_dev", False))
    # Keep candidate crashes in the denominator. Control failures are separately reported.
    initial_log = predictions[LOOP]["log"]
    return {"id": identifier, "controls_valid": controls_valid, "arms": results,
            "valid_first_patch": shared is not None, "changed": shared != final,
            "initial_dev_passed": bool(initial_log[0]["dev_passed"]) if initial_log else None,
            "final_dev_passed": predictions[LOOP]["dev_all_passed"],
            "initial_digest": predictions["shared_sha256"],
            "initial_usd": predictions[DIRECT]["usd"], "feedback_usd": predictions[LOOP]["usd"],
            "feedback_calls": predictions[LOOP]["calls"],
            "new_regressions_vs_shared": sorted(set(results[LOOP]["regressions"])
                                                - set(results[DIRECT]["regressions"]))}


def grade(app, study, dataset, root):
    if study["dataset_sha256"] != sha256(dataset.read_bytes()).hexdigest():
        raise ValueError("dataset differs from frozen study")
    rows = pilot.load_rows(dataset)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(lambda task: grade_one_task(app, task, rows[task["id"]], root), study["tasks"]))
    valid = [row for row in results if row["controls_valid"]]
    initial = {row["id"]: row["arms"][DIRECT]["resolved"] for row in valid}
    final = {row["id"]: row["arms"][LOOP]["resolved"] for row in valid}
    first_cost = sum((Decimal(row["initial_usd"]) for row in results), Decimal(0))
    feedback_cost = sum((Decimal(row["feedback_usd"]) for row in results), Decimal(0))
    report = {"scored": len(valid), "preflight_excluded": study["excluded"],
              "dataset_sha256": study["dataset_sha256"],
              "blind_sha256": sha256((root / "blind.json").read_bytes()).hexdigest(),
              "paired": stats.paired_summary(initial, final, first_cost, first_cost + feedback_cost),
              "first_cost_usd": str(first_cost), "feedback_cost_usd": str(feedback_cost),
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
    app = modal.App(f"solaceo-sympy-shared-{args.operation}")
    with modal.enable_output(), app.run():
        if args.operation == "prepare":
            prepare(app, args.dataset, args.study)
        else:
            study = json.loads((args.study / "blind.json").read_text())
            if args.operation == "grade":
                grade(app, study, args.dataset, args.study)
            else:
                model = ClaudeModel.from_env_file(args.env)
                with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                    list(pool.map(lambda task: infer_one(app, task, model, args.study), study["tasks"]))


if __name__ == "__main__":
    main()

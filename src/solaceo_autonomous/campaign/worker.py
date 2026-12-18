"""Isolated worker: reads one job as JSON on stdin, writes the result as JSON on stdout.

It runs inside the network-less sandbox (Linux ``unshare -rn`` locally, or a Modal function with
``block_network=True``). Candidate programs run in a further child process per test case with CPU,
memory and file-size limits, so one hanging or crashing case cannot take the job down.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

CASE_RUNNER = r'''
import copy, importlib, json, sys
data = json.loads(sys.stdin.read())
sys.stdin.close()
sys.setrecursionlimit(20000)
case = data["case"]
def approx(got, expected, tol):
    return abs(got - expected) <= max(1e-6 * abs(expected), tol)
try:
    module = importlib.import_module(data["module"])
    fn = getattr(module, data["module"])
    if case["kind"] == "call":
        got = fn(*copy.deepcopy(case["args"]))
        if case.get("wrap") == "list":
            got = list(got)
        ok = approx(got, case["expected"], case["args"][-1]) if case.get("approx") else got == case["expected"]
        out = {"passed": bool(ok), "got": repr(got)[:300]}
        if case.get("return_value"):  # a value the caller needs whole (an ARC output grid)
            try:
                out["value"] = json.loads(json.dumps(got))
            except (TypeError, ValueError):
                out["value"] = None
    else:
        ns = {"__name__": "quixbugs_case", data["module"]: fn}
        exec(compile(case["setup"], "setup.py", "exec"), ns)
        exec(compile(case["source"], "case.py", "exec"), ns)
        ns[case["name"]]()
        out = {"passed": True, "got": None}
except AssertionError as exc:
    out = {"passed": False, "got": "AssertionError " + str(exc)[:200]}
except BaseException as exc:
    out = {"passed": False, "got": type(exc).__name__ + ": " + str(exc)[:200]}
sys.stdout.write("\n@@CASE@@" + json.dumps(out) + "\n")
'''


def _limits(cpu_seconds: int):
    def apply() -> None:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
        resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))
        try:
            resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
        except (ValueError, OSError):
            pass  # macOS does not support RLIMIT_AS; the wall-clock timeout still applies.
        os.setsid()
    return apply


def run_cases(job: dict[str, Any]) -> list[dict[str, Any]]:
    module = job["module"]
    timeout = float(job.get("timeout_s", 5))
    results = []
    with tempfile.TemporaryDirectory(prefix="solaceo-case-") as tmp:
        root = Path(tmp)
        (root / f"{module}.py").write_text(job["program"], encoding="utf-8")
        (root / "node.py").write_text(job.get("node_source", ""), encoding="utf-8")
        (root / "_runner.py").write_text(CASE_RUNNER, encoding="utf-8")
        for case in job["cases"]:
            payload = json.dumps({"module": module, "case": case})
            try:
                proc = subprocess.run(
                    [sys.executable, "-S", "_runner.py"], input=payload, capture_output=True, text=True,
                    cwd=root, timeout=timeout, env={"PYTHONHASHSEED": "0", "PATH": "/usr/bin:/bin"},
                    preexec_fn=_limits(int(timeout) + 1), check=False,
                )
                marker = proc.stdout.rfind("\n@@CASE@@")
                if marker < 0:
                    outcome = {"passed": False, "got": f"crashed (exit {proc.returncode})"}
                else:
                    outcome = json.loads(proc.stdout[marker + 9:].strip())
            except subprocess.TimeoutExpired:
                outcome = {"passed": False, "got": "timeout"}
            results.append({"id": case["id"], **outcome})
    return results


def handle(job: dict[str, Any]) -> Any:
    kind = job.get("kind")
    if kind == "run_cases":
        return run_cases(job)
    if kind == "grade_proofwriter":
        from .proofwriter import grade_in_worker
        return grade_in_worker(job)
    if kind == "grade_planbench_world":
        from .planbench_world import grade_in_worker as grade_world
        return grade_world(job)
    if kind == "grade_clutrr":
        from .clutrr import grade_in_worker as grade_clutrr
        return grade_clutrr(job)
    if kind == "grade_planbench_long":
        from .planbench_long import grade_in_worker as grade_long
        return grade_long(job)
    if kind == "grade_track":  # any registered track whose module has grade_in_worker(job)
        from .tracks import TRACKS
        return TRACKS[job["track"]].module.grade_in_worker(job)
    if kind == "probe_network":
        import socket
        try:
            socket.create_connection(("1.1.1.1", 53), timeout=2).close()
            return {"network": True}
        except OSError:
            return {"network": False}
    raise ValueError(f"unknown job kind {kind!r}")


def main() -> None:
    job = json.loads(sys.stdin.read())
    sys.stdout.write(json.dumps({"ok": True, "result": handle(job)}))


if __name__ == "__main__":
    main()

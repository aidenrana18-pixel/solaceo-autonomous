"""Run probe programs and existing tests against one source tree.

Standalone on purpose: it runs inside the sandbox, on the target project's Python (3.9 or later),
with no import from this package. Reads one JSON job on stdin and writes one JSON result on stdout.
The code it runs is untrusted, so the caller must give it no network and no secrets.
"""

import ast
import builtins
import importlib
import inspect
import io
import json
import os
import re
import signal
import sys
import time
import warnings
from contextlib import redirect_stderr, redirect_stdout


class ProbeTimeout(BaseException):
    """Not an Exception, so code under test cannot swallow it with ``except Exception``."""


def _alarm(_signum, _frame):
    raise ProbeTimeout


def _show(value):
    """Return stable text for a value: no addresses, no counters of generated names."""
    text = re.sub(r"0x[0-9a-fA-F]+", "0x", f"{type(value).__name__}:{value}")
    return re.sub(r"_\d{2,}", "_N", text)[:2000]


def _run_statement(node, space):
    """Execute one statement; return what a person at the prompt would have seen."""
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(io.StringIO()):
        if isinstance(node, ast.Expr):
            value = eval(compile(ast.Expression(node.value), "<probe>", "eval"), space)
            if value is not None:
                space["_"] = value
                return _show(value)
            return "out:" + _show(out.getvalue()) if out.getvalue() else None
        exec(compile(ast.Module([node], []), "<probe>", "exec"), space)  # noqa: S102
    return "out:" + _show(out.getvalue()) if out.getvalue() else None


def find_name(name, modules):
    """Find a name the example forgot to import: first in the changed modules, then any loaded one."""
    loaded = [m for n, m in sorted(sys.modules.items()) if n.split(".")[0] in {x.split(".")[0] for x in modules}]
    for module in [sys.modules[m] for m in modules if m in sys.modules] + loaded:
        if hasattr(module, name):
            return getattr(module, name)
    return None


def run_program(program, setup, make_symbol, seconds, modules=()):
    """Return one observation per statement: shown text, ``raise:<type>`` or None for no output."""
    space = {"__name__": "__probe__"}
    exec(setup, space)  # noqa: S102
    seen = []
    try:
        statements = ast.parse(program).body
    except SyntaxError:  # the project's Python can be older than the one that wrote the program
        return ["raise:SyntaxError"]
    for node in statements:
        for _attempt in range(6):
            try:
                signal.setitimer(signal.ITIMER_REAL, seconds)
                got = _run_statement(node, space)
            except ProbeTimeout:
                got = "timeout"
            except NameError as error:
                signal.setitimer(signal.ITIMER_REAL, 0)
                name = re.search(r"name '(\w+)' is not defined", str(error))
                name = name.group(1) if name else ""
                if make_symbol and re.fullmatch(r"[a-z]\w?|alpha|beta|theta", name):
                    space[name] = make_symbol(name)
                    continue
                value = find_name(name, modules) if name else None
                if value is not None:
                    space[name] = value
                    continue
                got = "raise:NameError"
            except BaseException as error:  # noqa: BLE001
                got = "raise:" + type(error).__name__
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
            break
        seen.append(got)
        if got == "timeout":
            break
    return seen


def siblings(names, setup):
    """Map each name to the public names of the same kind defined in the same module."""
    space = {}
    exec(setup, space)  # noqa: S102
    found = {}
    for name in names:
        value = space.get(name)
        module = getattr(value, "__module__", None)
        if hasattr(builtins, name) or not callable(value) or module not in sys.modules:
            continue
        kind = inspect.isclass(value)
        same = []
        for other, item in sorted(vars(sys.modules[module]).items()):
            if (other != name and not other.startswith("_") and callable(item)
                    and getattr(item, "__module__", None) == module
                    and inspect.isclass(item) == kind and space.get(other) is item):
                same.append(other)
        found[name] = same
    return found


def run_tests(files, seconds, deadline):
    """Run test functions directly; statuses are pass, skip, timeout or fail:<type>."""
    results = {}
    for path in files:
        try:
            signal.setitimer(signal.ITIMER_REAL, 60)
            module = importlib.import_module(path[:-3].replace("/", "."))
        except BaseException as error:  # noqa: BLE001
            results[path + "::import"] = "fail:" + type(error).__name__
            continue
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        for name, test in list(vars(module).items()):
            if not name.startswith("test_") or not callable(test):
                continue
            if time.time() > deadline:
                return results
            try:
                signal.setitimer(signal.ITIMER_REAL, seconds)
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    test()
                status = "pass"
            except ProbeTimeout:
                status = "timeout"
            except BaseException as error:  # noqa: BLE001
                kind = type(error).__name__
                status = "skip" if kind in ("Skipped", "XFail") else "fail:" + kind
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
            results[path + "::" + name] = status
    return results


def trace(programs, tree, setup, make_symbol, seconds, modules=()):
    """Return, per program, the ``file:function`` names inside the tree that it called."""
    calls = []
    for program in programs:
        hit = set()

        def note(frame, event, _arg, hit=hit):
            if event == "call" and frame.f_code.co_filename.startswith(tree):
                hit.add(frame.f_code)

        sys.setprofile(note)
        try:
            run_program(program, setup, make_symbol, seconds, modules)
        finally:
            sys.setprofile(None)
        calls.append(sorted({f"{os.path.relpath(c.co_filename, tree)}:{c.co_name}" for c in hit}))
    return calls


def work(job):
    """Do one job in this process and return its result."""
    tree = os.path.realpath(job["tree"])
    for folder in ("lib", "src", ""):
        if os.path.isdir(os.path.join(tree, folder)):
            sys.path.insert(0, os.path.join(tree, folder))
    warnings.simplefilter("ignore")
    signal.signal(signal.SIGALRM, _alarm)
    result = {}
    setup = job.get("setup", "")
    seconds = job.get("seconds", 3)
    try:
        space = {}
        exec(setup, space)  # noqa: S102
        make_symbol = space.get("Symbol")
        modules = job.get("modules", [])
        for module in modules:
            importlib.import_module(module)
        clear = getattr(sys.modules.get("sympy.core.cache"), "clear_cache", None)
        if job.get("names"):
            result["siblings"] = siblings(job["names"], setup)
        if job.get("trace"):
            result["trace"] = trace(job["trace"], tree, setup, make_symbol, seconds, modules)
        deadline = time.time() + job.get("probe_budget", 60)
        result["probes"] = []
        for program in job.get("probes", []):
            if time.time() > deadline:
                result["probes"].append(None)
                continue
            if clear:
                clear()
            result["probes"].append(run_program(program, setup, make_symbol, seconds, modules))
        result["tests"] = run_tests(job.get("tests", []), job.get("test_seconds", 5),
                                    time.time() + job.get("test_budget", 60))
    except BaseException as error:  # noqa: BLE001
        result["broken"] = type(error).__name__
    return result


def main():
    """Keep the real stdout for the result, so nothing the untrusted code prints can reach it."""
    job = json.load(sys.stdin)
    real = os.dup(1)
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    os.dup2(null, 2)
    os.write(real, json.dumps(work(job)).encode())
    os._exit(0)


if __name__ == "__main__":
    main()

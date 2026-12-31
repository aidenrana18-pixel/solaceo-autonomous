"""The bench for one bug, inside the project's own isolated environment. ``bug_fixing`` copies it there and calls it.

    python repair_bench.py state|reproduce|find|apply|check|check_part0...|save|publish PROJECT
    python repair_bench.py context|try_program|try_edits|second PROJECT      (a model's proposals, see helped_fixing)

Trying things happens in throwaway copies of the project. Only ``apply`` and ``save`` change the project itself, and
``publish`` its remote. What was found is kept beside the project, each file written in one go, so that a killed run
leaves either all of it or nothing. Every change waits for the lock and then looks again whether it is still needed, and
``state`` waits for it too, so a command that a killed agent left running is finished before anyone looks.

Only the standard library, and no import from the rest of Solaceo but ``repair_ideas``.
"""
from __future__ import annotations

import ast
import base64
import contextlib
import difflib
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
FIND_S, EXAMPLE_S, TESTS_S, ALL_TESTS_S = 100.0, 15.0, 45.0, 85.0
MAX_TEST_FILES = 3
MOST_PARTS = 12  # a test suite that is too long for one command goes on in the next one, in at most so many
MIN_RETURNS = 3  # fewer say little about what a function usually gives back
OWN_CLASS = "  # a class of this project\n"
SKIP = {".git", "node_modules", "build", "dist", "docs", "doc", "examples", "benchmarks", ".tox", ".venv", "venv"}
PYTHON = os.environ.get("REPAIR_PYTHON") or sys.executable  # the project's own. It may be too old for this file, see bug_fixing.LAUNCHER
_MEASURED = bool(importlib.util.find_spec("pytest_cov")) if PYTHON == sys.executable else not subprocess.run([PYTHON, "-c", "import pytest_cov"], capture_output=True, check=False).returncode
NO_COVERAGE = ["--no-cov"] if _MEASURED else []  # measuring it takes the place of the watcher
USUAL = {"np": "import numpy as np", "pd": "import pandas as pd", "plt": "import matplotlib.pyplot as plt"}
# Runs one program and tells how it ended. The project's files are told apart by their folder.
RUNNER = r"""
import ast, json, re, sys, traceback
root, program, out = sys.argv[1], open(sys.argv[2]).read(), sys.argv[3]
def values(frame, line):
    # what stood on both sides of the assert that failed: its own words often leave that out
    test = [n.test for n in ast.walk(ast.parse(program)) if isinstance(n, ast.Assert) and n.lineno <= line <= max(getattr(m, "lineno", 0) for m in ast.walk(n))][-1]
    while isinstance(test, ast.UnaryOp) or isinstance(test, ast.BoolOp):
        test = test.operand if isinstance(test, ast.UnaryOp) else [v for v in test.values if not value(v, frame)][0]
    parts = [test.left] + test.comparators if isinstance(test, ast.Compare) else test.args if isinstance(test, ast.Call) else [test]
    parts = [p.generators[0].iter if isinstance(p, (ast.GeneratorExp, ast.ListComp)) else p for p in parts]
    said = ["not true: %s" % written(test)[:200]]
    for p in parts:
        if not isinstance(p, (ast.Constant, getattr(ast, "Num", ast.Constant), getattr(ast, "Str", ast.Constant))):
            try:
                said.append("%s = %s" % (written(p)[:80], repr(value(p, frame))[:160]))
            except Exception:
                pass  # the failed assert itself is worth telling, also if what stood there is gone
    return "; ".join(said)
def written(node):
    if hasattr(ast, "unparse"):
        return ast.unparse(node)
    # before Python 3.9: from where it begins, as far as it can be read as the same thing
    text = program.splitlines()[node.lineno - 1][node.col_offset:]
    for end in range(len(text), 0, -1):
        try:
            if ast.dump(ast.parse(text[:end].strip(), mode="eval").body) == ast.dump(node):
                return text[:end].strip()
        except SyntaxError:
            pass
    return text
def at(frame, line):
    # the program's own line where another error came up, and what its names stood for
    names = dict.fromkeys(n.id for n in ast.walk(ast.parse(program)) if isinstance(n, ast.Name) and n.lineno == line and n.id in {**frame.f_globals, **frame.f_locals})
    known = [(n, value(ast.parse(n, mode="eval").body, frame)) for n in list(names)[:6]]
    return "in the line `%s`" % program.splitlines()[line - 1].strip()[:200] + "".join(
        "; %s is a %s: %s" % (n, type(v).__name__, repr(v)[:80]) for n, v in known if not callable(v) and type(v).__name__ != "module")
def value(node, frame):
    # "except X as e": Python forgets e when the block ends, also when an assert in it fails. What was caught then hangs on the new error.
    caught = {n.name: exc.__context__ for n in ast.walk(ast.parse(program)) if isinstance(n, ast.ExceptHandler) and n.name} if exc.__context__ else {}
    return eval(compile(ast.Expression(node), "<example>", "eval"), frame.f_globals, {**caught, **frame.f_locals})
end = {"kind": "", "message": "", "frames": []}
if sys.argv[4]:
    import watch_returns
try:
    exec(compile(program, "<example>", "exec"), {"__name__": "__main__", "__file__": root + "/example.py"})
except BaseException as exc:
    frames = [(f.f_code.co_filename, line) for f, line in traceback.walk_tb(exc.__traceback__)]
    end = {"kind": type(exc).__name__, "message": str(exc)[:500],
           "frames": [(f[len(root) + 1:], line) for f, line in frames if f.startswith(root + "/")],
           "own": frames[-1][0] == "<example>"}  # raised in the program itself, perhaps in something of it that the project called
    try:
        own = [(f, line) for f, line in traceback.walk_tb(exc.__traceback__) if f.f_code.co_filename == "<example>"][-1]
        end.update({"values": values(*own)} if end["kind"] == "AssertionError" else {"at": at(*own)})
    except BaseException:
        pass
    try:  # where it failed inside the project, and what was there at that moment: often that is not what the report calls it with
        frame, line = [(f, line) for f, line in traceback.walk_tb(exc.__traceback__) if f.f_code.co_filename.startswith(root + "/")][-1]
        with open(frame.f_code.co_filename, encoding="utf-8") as source:
            text = source.read().splitlines()[line - 1].strip()
        found = [(n, frame.f_locals[n]) for n in dict.fromkeys(frame.f_code.co_varnames + frame.f_code.co_freevars) if n in frame.f_locals and re.search(r"\b%s\b" % re.escape(n), text)]
        end["inside"] = "there `%s`" % text[:200] + "".join("; %s = %s" % (n, repr(v)[:160]) for n, v in found[:6] if n != "self")
    except BaseException:
        pass
end["from"] = sorted({str(getattr(m, "__file__", "") or "") for n, m in list(sys.modules.items()) if "." not in n})
json.dump(end, open(out, "w"))
"""
# Notes what kinds of value some functions give back. Loaded into the example and into the project's test tool.
WATCHER = r"""
import atexit, json, os, sys, threading
names, seen = {tuple(n) for n in json.loads(os.environ["WATCH"])}, {}
root = os.environ["WATCH_ROOT"] + "/"
def calls(frame, event, arg):
    code = frame.f_code
    if event != "call" or not code.co_filename.startswith(root) or (code.co_filename[len(root):], code.co_name) not in names:
        return None
    seen.setdefault(code.co_filename[len(root):] + "::" + code.co_name, [])  # also when it only raises
    raised = [False]
    def inside(frame, event, arg):
        if event == "return" and not raised[0]:
            seen.setdefault(code.co_filename[len(root):] + "::" + code.co_name, []).append([type(arg).__name__, frame.f_lineno])
        raised[0] = event == "exception"
        return inside
    return inside
def finish():
    sys.settrace(None)
    json.dump({k: v[-5000:] for k, v in seen.items()}, open(os.environ["WATCH_OUT"], "w"))
sys.settrace(calls)
threading.settrace(calls)
atexit.register(finish)
"""


# Writes down how each test ended as soon as it has, so that nothing is lost when time runs out, and leaves out the tests that are done.
NOTER = r"""
import json, os
seen = {}
def pytest_collection_modifyitems(config, items):
    said = json.load(open(os.environ["TESTS_ASKED"]))
    done, only, (root, link) = set(said["done"]), set(said["only"]), said["root"]
    names = [i.nodeid.replace(root, ".").replace(link, ".") for i in items]
    out = [i for i, n in zip(items, names) if n in done or only and n.split()[0] not in only]
    if out:
        config.hook.pytest_deselected(items=out)
        gone = set(map(id, out))
        items[:] = [i for i in items if id(i) not in gone]
def note(*what):
    if "PYTEST_XDIST_WORKER" not in os.environ:
        with open(os.environ["TESTS_ENDED"], "a") as out:
            out.write(json.dumps(what) + "\n")
def pytest_runtest_logreport(report):
    had = seen.pop(report.nodeid, "SKIPPED")
    if report.outcome == "failed":
        had = "FAILED" if report.when == "call" and had != "ERROR" else "ERROR" if had != "FAILED" else had
    elif report.when == "call" and report.outcome == "passed" and not hasattr(report, "wasxfail"):
        had = "PASSED"
    if report.when == "teardown":
        note(report.nodeid, had)
    else:
        seen[report.nodeid] = had
def pytest_collectreport(report):
    if report.outcome == "failed":
        note(report.nodeid, "ERROR")
def pytest_sessionfinish(session):
    note("", "end")
"""


def git(project: Path, *args: str, text: str | None = None) -> str:
    done = subprocess.run(["git", "-c", "user.name=Solaceo", "-c", "user.email=solaceo@localhost", "-c", "commit.gpgsign=false", *args],
                          cwd=project, input=text, capture_output=True, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f"git {args[0]}: {(done.stderr or done.stdout).strip()[-300:]}")
    return done.stdout


def keep(name: str, text: str) -> None:
    part = HERE / f"{name}.{os.getpid()}.part"
    part.write_text(text, encoding="utf-8")
    os.replace(part, HERE / name)


def kept(name: str) -> dict[str, Any]:
    path = HERE / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def start() -> str:
    return (HERE / "start").read_text().strip()


def change(project: Path) -> str:
    """Everything that differs from the code as it was handed over, new files too."""
    new = git(project, "ls-files", "--others", "--exclude-standard").split()
    return git(project, "diff", start()) + "".join(f"new file {name}\n" for name in new)


def _as_it_was(root: Path) -> None:
    """A copy back to the code that was handed over, without the files that came with a fix."""
    for name in git(root, "diff", "--name-only", "--diff-filter=A", start()).splitlines():
        (root / name).unlink(missing_ok=True)
    git(root, "checkout", "-q", "-f", start(), "--", ".")


def _turned_down() -> list[dict[str, Any]]:
    """The fixes that a second look turned down, with its reason."""
    return list(kept("rejected.json").get("fixes", []))


def _fix() -> dict[str, Any]:
    """The fix that counts: a better one, if the first was turned down and one was found."""
    return kept("better.json") or kept("fix.json")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# ------------------------------------------------------------------------------------ looking
def state(project: Path) -> dict[str, Any]:
    """Facts read from the project itself. A receipt only counts for exactly the code it was made for."""
    facts, now, fix = [], change(project), kept("fix.json")
    if kept("reproduced.json").get("ok"):
        facts.append(["reproduced", "bug"])
    if fix.get("diff"):
        facts.append(["found", "fix"])
    better = kept("better.json")
    if better:
        facts.append(["found", "better"])
    if now and now in (fix.get("diff"), better.get("diff")):
        facts += [["applied", "fix"], *([["applied", "better"]] if now == better.get("diff") else [])]
    elif now:
        facts.append(["changed", "project", digest(now)])
    checked = kept("checked.json")
    if now and checked.get("ok") and checked["change"] == digest(now):
        facts.append(["checked", "fix"])
    commits = int(git(project, "rev-list", "--count", f"{start()}..HEAD"))
    if commits:
        facts.append(["saved", "fix"] if commits == 1 else ["saved", "fix", f"{commits} times"])
    if git(project, "remote").strip() and git(project, "ls-remote", "origin").split()[:1] not in ([], [start()]):
        facts.append(["published", "fix"])
    return {"facts": facts}


# ------------------------------------------------------------------------------------- trying
# An installed project may load itself from its first place whenever Python starts, before anything else runs (the "-nspkg.pth" files of namespace packages do). The copy would never be tested.
STARTER = """
import os, sys
def _forget(first):
    places = lambda m: [getattr(m, "__file__", None) or "", *map(str, getattr(m, "__path__", None) or [])]
    inside = lambda p, folder: os.path.realpath(p).startswith(os.path.realpath(folder) + os.sep)
    for name, module in list(sys.modules.items()):
        if any(inside(p, first) and not inside(p, sys.prefix) for p in places(module) if p):  # Python itself may lie in the project's folder
            del sys.modules[name]
_forget(%r)
"""


class Lab:
    """A throwaway copy of the project as it is now."""

    def __init__(self, project: Path) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="lab-"))
        self.root = self.folder / "project"
        shutil.copytree(project, self.root, symlinks=True)
        inner = [p for n in ("setup.py", "pyproject.toml") for p in sorted(f.parent for f in self.root.glob(f"*/{n}"))]  # the package lies one folder down: cli/setup.py
        roots = [p for p in (self.root / "src", self.root / "lib", self.root, *(q for p in dict.fromkeys(inner) for q in (p / "src", p))) if p.is_dir() and (p == self.root or _packages(p))]
        self.env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, roots)), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0",
                    "MPLBACKEND": "agg", "TMPDIR": str(self.folder / "tmp")}  # two copies tested at the same time must not share what they put aside
        (self.folder / "tmp").mkdir()
        (self.folder / "start").mkdir()
        (self.folder / "start/sitecustomize.py").write_text(STARTER % os.path.realpath(project))
        self.env["PYTHONPATH"] += f"{os.pathsep}{self.folder / 'start'}"
        self.names = {n for r in roots for n in _packages(r)}

    def __enter__(self) -> Lab:
        return self

    def __exit__(self, *_: object) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)

    def _watch(self, functions: list[tuple[str, str]]) -> tuple[dict[str, str], Path]:
        out = self.folder / "returns.json"
        out.unlink(missing_ok=True)
        (self.folder / "watch_returns.py").write_text(WATCHER)
        more = {"WATCH": json.dumps(functions), "WATCH_ROOT": str(self.root), "WATCH_OUT": str(out)}
        return {**self.env, **more, "PYTHONPATH": f"{self.env['PYTHONPATH']}{os.pathsep}{self.folder}"}, out

    def example(self, program: str, watch: list[tuple[str, str]] | None = None) -> dict[str, Any]:
        run, source, out = (self.folder / n for n in ("run.py", "example.py", "end.json"))
        run.write_text(RUNNER)
        source.write_text(program)
        out.unlink(missing_ok=True)
        env, returns = self._watch(watch or [])
        try:
            subprocess.run([PYTHON, str(run), str(self.root), str(source), str(out), "watch" if watch else ""], cwd=self.folder, env=env,
                           capture_output=True, timeout=EXAMPLE_S, check=False)
        except subprocess.TimeoutExpired:
            return {"kind": "TimeoutExpired", "message": "", "frames": []}
        end: dict[str, Any] = json.loads(out.read_text()) if out.exists() else {"kind": "Crash", "message": "", "frames": []}
        # A project that was loaded from somewhere else would make every trial meaningless.
        for file in end.pop("from", []):
            path = Path(file)
            name = path.parent.name if path.name == "__init__.py" else path.stem
            if name in self.names and not path.is_relative_to(self.folder):
                return {"kind": "NotIsolated", "message": f"{name} came from {file}", "frames": []}
        return {**end, "returns": json.loads(returns.read_text()) if returns.exists() else {}}

    def usual_returns(self, files: list[str], watch: list[tuple[str, str]]) -> dict[str, list[list[Any]]]:
        """What the watched functions give back while the project's own tests run."""
        env, out = self._watch(watch)
        if files and watch:
            with contextlib.suppress(subprocess.TimeoutExpired):
                subprocess.run([PYTHON, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider", "-p", "watch_returns", *NO_COVERAGE, *files],
                               cwd=self.root, env=env, capture_output=True, timeout=TESTS_S, check=False)
        return json.loads(out.read_text()) if out.exists() else {}

    def tests(self, files: list[str], seconds: float = TESTS_S) -> dict[str, str]:
        """How each test ended; empty if they did not finish. The folder "." means every test there is."""
        self.finished = True
        if not files:
            return {}
        try:  # one test file that can't be loaded here must not keep all others from running
            log = subprocess.run([PYTHON, "-m", "pytest", "-rA", "-q", "--tb=no", "--color=no", "-p", "no:cacheprovider", "--continue-on-collection-errors", *NO_COVERAGE, *files],
                                 cwd=self.root, env=self.env, capture_output=True, text=True, timeout=seconds, check=False).stdout
        except subprocess.TimeoutExpired:
            self.finished = False
            return {}
        found: dict[str, str] = {}
        log = log.replace(str(self.root.resolve()), ".").replace(str(self.root), ".")  # a test may be named after a file's whole path, and every copy has its own folder
        for word, name in re.findall(r"(?m)^(PASSED|FAILED|ERROR) (\S+)", log):
            found[name] = word if found.get(name, "PASSED") == "PASSED" else found[name]
        if not found and files == ["."] and (others := _other_test_files(self.root)):
            return self.tests(others, seconds)
        return found


    def more_tests(self, files: list[str], seconds: float, done: Iterable[str] = (), only: Iterable[str] = ()) -> dict[str, str]:
        """Like ``tests``, but what ended before time ran out is kept, under each test's whole name. ``done`` need not run again; with ``only``, no others run."""
        asked, ended = self.folder / "asked.json", self.folder / "ended.txt"
        root = str(self.root.resolve())
        asked.write_text(json.dumps({"done": list(done), "only": list(only), "root": [root, str(self.root)]}))
        ended.write_text("")
        (self.folder / "note_tests.py").write_text(NOTER)
        env = {**self.env, "TESTS_ASKED": str(asked), "TESTS_ENDED": str(ended), "PYTHONPATH": f"{self.env['PYTHONPATH']}{os.pathsep}{self.folder}"}
        run = subprocess.Popen([PYTHON, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider", "-p", "note_tests", "--continue-on-collection-errors", *NO_COVERAGE, *files],
                               cwd=self.root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        late = False
        try:
            run.wait(seconds)
        except subprocess.TimeoutExpired:
            late = True
            with contextlib.suppress(ProcessLookupError):
                os.killpg(run.pid, signal.SIGKILL)  # its helpers too, or they would slow down what comes next
            run.wait()
        found, self.finished = dict[str, str](), False
        for line in ended.read_text(encoding="utf-8", errors="replace").splitlines():
            with contextlib.suppress(ValueError):  # the last line may be cut off
                name, how = json.loads(line)
                self.finished |= how == "end"
                if name:
                    found[name.replace(root, ".").replace(str(self.root), ".")] = how
        self.unloaded = not (late or self.finished or found)  # it stopped before the first test: a conftest.py that can't be loaded
        return found


def _by_short_name(found: dict[str, str]) -> dict[str, str]:
    """As ``tests`` names them: up to the first space. Of several with one short name the worst counts."""
    out = dict[str, str]()
    for name, how in found.items():
        short = name.split()[0]
        if how in ("PASSED", "FAILED", "ERROR"):
            out[short] = how if out.get(short, "PASSED") == "PASSED" else out[short]
    return out


def _clean(project: Path) -> Lab:
    """A copy to try things in. A fix that was turned down may still stand in the project; here it is gone."""
    lab = Lab(project)
    if _turned_down():
        _as_it_was(lab.root)
        git(lab.root, "reset", "-q")
    return lab


def _still_broken(lab: Lab, broken: list[str], seconds: float = TESTS_S) -> list[str]:
    """Which of these tests fail again, now that nothing else runs beside them. Some tests fail now and then, with or without a change."""
    files = sorted({t.split("::")[0] for t in broken})
    if not broken or len(files) > 10 or not all((lab.root / f).is_file() for f in files):
        return broken
    finished, again = lab.finished, lab.tests(files, seconds)
    if not lab.finished:  # the files are too long, so only these tests
        again = _by_short_name(lab.more_tests(files, seconds, only=broken))
    lab.finished = finished
    return [t for t in broken if again.get(t) != "PASSED"]


def _wants(lab: Lab, test: str) -> str:
    """What a failing test does and where it stops. Its name alone says nothing to somebody who can't open the file."""
    with contextlib.suppress(subprocess.TimeoutExpired):
        log = subprocess.run([PYTHON, "-m", "pytest", "-q", "--tb=long", "--show-capture=no", "--color=no", "-p", "no:cacheprovider", *NO_COVERAGE, test],
                             cwd=lab.root, env=lab.env, capture_output=True, text=True, timeout=TESTS_S, check=False).stdout
        shown = re.search(r"(?ms)^=+ FAILURES =+\n_+[^\n]*_+\n(.*?)(?=^(=+ |_{5,}))", log)
        if shown:
            text = re.sub(r"\n\s*\n+", "\n", shown[1]).strip("\n")
            return "\n" + (text if len(text) <= 1400 else f"{text[:800]}\n...\n{text[-600:]}")
    return ""


def _other_test_files(root: Path) -> list[str]:
    """For a project whose test tool finds nothing by itself, because the files have names of their own: tests/t_shelf.py."""
    return [name for name, text in _sources(root).items() if _is_test(name) and not name.endswith("conftest.py") and re.search(r"(?m)^\s+def test|^def test", text)]


def _packages(folder: Path) -> set[str]:
    return {p.name for p in folder.iterdir() if (p / "__init__.py").exists() and p.name not in ("tests", "test")} | \
           {p.stem for p in folder.glob("*.py") if p.stem not in ("setup", "conftest", "noxfile")}


def _sources(root: Path) -> dict[str, str]:
    out = {}
    for folder, inside, files in os.walk(root):
        inside[:] = [d for d in inside if d not in SKIP and not d.startswith(".")]
        for name in files:
            path = Path(folder, name)
            if name.endswith(".py") and path.stat().st_size < 1_000_000:
                out[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8", errors="replace")
    return out


def _is_test(name: str) -> bool:
    return bool(re.search(r"(^|/)(tests?|testing)/|(^|/)(test_\w+|\w+_test|conftest)\.py$", name))


def _complete(program: str, names: set[str]) -> str:
    """The example with the imports it leaves out: the project itself and the usual short names."""
    tree = ast.parse(program)
    made = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)} | \
           {(a.asname or a.name).split(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    used: set[str] = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - made
    return "".join(line + "\n" for line in [*(f"import {n}" for n in sorted(used & names)), *(USUAL[n] for n in sorted(used & set(USUAL)))]) + program


def _examples(job: dict[str, Any], lab: Lab) -> list[str]:
    """The report's own programs, then the smallest one that its error message describes."""
    out = []
    for program in job["programs"]:
        try:
            out.append(_complete(program, lab.names))
        except SyntaxError:
            continue
    for kind, attribute in re.findall(r"'(\w+)' object has no attribute '(\w+)'", job["report"]):
        for name, source in _sources(lab.root).items():
            if not _is_test(name) and re.search(rf"(?m)^class {kind}\b", source):
                module = re.sub(r"^(src|lib)/", "", name)[:-3].replace("/", ".")
                out.append(f"from {module.removesuffix('.__init__')} import {kind}\n{kind}().{attribute}{OWN_CLASS}")
    return out


def _reported(report: str) -> set[str]:
    """The last line of every traceback in the report. Errors that one led to are one problem."""
    ends = set()
    for part in re.split(r"Traceback \(most recent call last\):?", report)[1:]:
        end = re.search(r"(?m)^\s{0,3}([A-Za-z_][\w.]*(?:Error|Exception|Warning|Exit|Interrupt)\b.*)$", part)
        if end and not re.search(r"During handling of the above|direct cause of the following", part):
            ends.add(re.sub(r"\W+", " ", end[1]).strip())
    return ends


def reproduce(project: Path) -> dict[str, Any]:
    """Run what the report shows until something fails in the way the report says."""
    job, seen = kept("job.json"), []
    with Lab(project) as lab:
        for program in _examples(job, lab):
            end = lab.example(program)
            if end["kind"] == "NotIsolated":
                raise RuntimeError(end["message"])
            ours = end["frames"] or end["kind"] == "AssertionError" or program.endswith(OWN_CLASS)
            if end["kind"] and re.search(rf"\b{end['kind']}\b", job["report"]) and ours:
                if len(shown := _reported(job["report"])) > 1:
                    return {"ok": False, "error": f"The report shows {len(shown)} different errors and I can only follow one. I saw {end['kind']}",
                            "fails": program, "with": f"{end['kind']}: {end['message']}"}
                keep("reproduced.json", json.dumps({"ok": True, "program": program, "error": end}, indent=1))
                return {"ok": True, "saw": f"{end['kind']}: {end['message']}"}
            seen.append(f"{end['kind']}: {end['message']}"[:160] if end["kind"] else "no error")
    return {"ok": False, "error": "I could not make the bug happen here. " + (
        f"What the report shows gave: {'; '.join(seen)}" if seen else "The report shows no program I can run")}


def _near(root: Path, files: list[str], names: set[str]) -> list[str]:
    """Test files that speak of the changed code, the closest first."""
    stems = {Path(f).stem.strip("_") for f in files} | {Path(f).parent.name for f in files}
    scores = {}
    for name, source in _sources(root).items():
        if _is_test(name) and "def test" in source:
            words = re.findall(r"[A-Za-z_]\w*", source)
            score = sum(words.count(n) for n in names) + 5 * sum(s in re.split(r"\W|_", name) for s in stems) + \
                sum(bool(re.search(rf"import.*\b{re.escape(s)}\b", source)) for s in stems)
            if score:
                scores[name] = score
    return sorted(scores, key=lambda n: (-scores[n], n))[:MAX_TEST_FILES]


def _functions(source: str, lines: list[int]) -> set[str]:
    return {n.name for n in ast.walk(ast.parse(source)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and any(n.lineno <= line <= (n.end_lineno or n.lineno) for line in lines)}


def _gives_nothing(end: dict[str, Any], usual: dict[str, list[list[Any]]]) -> list[tuple[str, int]]:
    """Where the example now gets None from a function that always gives something while the project's tests run.

    A change that only silences the error often shows itself in this way."""
    return [(name.partition("::")[0], line) for name, got in end.get("returns", {}).items() for kind, line in got
            if kind == "NoneType" and len(usual.get(name, [])) >= MIN_RETURNS and all(k != "NoneType" for k, _ in usual[name])]


def find(project: Path) -> dict[str, Any]:
    """Try the ideas in a copy. One holds if the example works, no function on the way suddenly gives nothing, and no test
    that passed before fails. If only the second is missing, a further change is looked for on top."""
    from repair_ideas import Error, ideas, other_conditions

    until, tried, worked, chosen = time.monotonic() + FIND_S, 0, [], None
    bug = kept("reproduced.json")
    error = Error(bug["error"]["kind"], bug["error"]["message"], tuple((f, line) for f, line in bug["error"]["frames"]))
    with Lab(project) as lab:
        sources = {n: s for n, s in _sources(lab.root).items() if not _is_test(n)}
        first = ideas(error, sources)
        lines: dict[str, list[int]] = {}
        for f, line in error.frames:
            lines.setdefault(f, []).append(line)
        watch = [(f, n) for f in lines if f in sources for n in sorted(_functions(sources[f], lines[f]))]
        near = _near(lab.root, list(lines) or sorted({i.file for i in first}), {n for _, n in watch})
        before, usual = lab.tests(near), lab.usual_returns(near, watch)
        queue = [([idea], {idea.file: idea.source}) for idea in first]
        while queue and time.monotonic() < until and not chosen:
            steps, new = queue.pop(0)
            tried += 1
            for name, source in new.items():
                (lab.root / name).write_text(source, encoding="utf-8")
            end = lab.example(bug["program"], watch)
            if not end["kind"]:
                after = lab.tests(near)
                broken = sorted(t for t, e in before.items() if e == "PASSED" and after.get(t) != "PASSED")
                nothing = _gives_nothing(end, usual)
                words = "; ".join(i.words for i in steps)
                worked.append({"words": words, "broken": broken[:5], "gives_nothing": nothing})
                if not broken and not nothing:
                    chosen = {"words": words, "diff": git(lab.root, "diff", "--", *new)}
                elif not broken and len(steps) == 1:
                    now = {**sources, **new}
                    more = [([*steps, idea], {**new, idea.file: idea.source}) for place in dict.fromkeys(nothing) if place[0] in now
                            for idea in other_conditions(*place, now[place[0]])]
                    queue = more + queue
            for name in new:
                (lab.root / name).write_text(sources[name], encoding="utf-8")
    if not chosen:
        return {"ok": False, "error": f"no idea of mine holds: {tried} tried, {len(queue)} left; {len(worked)} made the example run but "
                                      "broke tests or gave nothing back"}
    with locked():
        if not kept("fix.json"):  # a run that was thought dead may have been first
            keep("fix.json", json.dumps({**chosen, "tried": tried, "worked": worked, "tests": near,
                                         "passed_before": sum(e == "PASSED" for e in before.values())}, indent=1))
    return {"ok": True, "words": chosen["words"], "tried": tried}


def check(project: Path, part: str = "") -> dict[str, Any]:
    """Test the project as it now is in a fresh copy, with all its tests, against the code as it was handed over.

    ``find`` only had time for the nearest tests, and a wrong fix can break one that seemed to have nothing to do with it.
    If all tests at once take too long, the answer names the "next" part to ask for, which goes on with the tests that have not ended yet."""
    bug, now = kept("reproduced.json"), change(project)
    if not part and (alone := _left_alone(project, kept("job.json").get("report", ""), git(project, "diff", start()))):
        why = f"the report names {alone} as what has to change, and the change leaves that alone"
        keep("checked.json", json.dumps({"ok": False, "why": why, "change": digest(now)}))
        return {"ok": False, "error": f"The fix is in the project but is not confirmed: {why}"}
    if not part and (passed_all := kept("tested.json")).get("ok") and passed_all.get("change") == digest(now):  # only the second look was missing
        keep("checked.json", json.dumps(passed_all, indent=1))
        return {"ok": True}
    with Lab(project) as fixed, Lab(project) as old:
        _as_it_was(old.root)
        had = kept("parts.json") if part else {}
        if part and had.get("change") != digest(now):
            return {"ok": False, "error": "the project has changed since its tests began"}
        files = had.get("files", ["."])
        after, before = had.get("after", {}), had.get("before", {})
        done = after.keys() & before.keys()

        def both() -> bool:
            with ThreadPoolExecutor(2) as pool:
                runs = [pool.submit(lab.more_tests, files, ALL_TESTS_S, done) for lab in (fixed, old)]
                for known, run in zip((after, before), runs):
                    known.update(run.result())
            return fixed.finished and old.finished
        finished = both()
        if finished and "PASSED" not in before.values() and files == ["."] and (files := _other_test_files(old.root)):
            finished = both()
        not_loaded = had.get("not_loaded", [])
        if not part and old.unloaded and len(folders := sorted({f.split("/")[0] for f in files})) > 1:
            # One folder of tests that can't be loaded here stops all the others too. If it was so before the change, it says nothing about the change.
            for folder in folders:
                old.more_tests([f for f in files if f.split("/")[0] == folder], 10)
                not_loaded += [folder] if old.unloaded else []
            files = [f for f in files if f.split("/")[0] not in not_loaded]
            finished = bool(files) and both()
        n = had.get("part", 0) + 1
        if not finished and n <= MOST_PARTS and len(after.keys() & before.keys()) > len(done):  # else one test alone takes too long
            keep("parts.json", json.dumps({"change": digest(now), "part": n, "files": files, "after": after, "before": before, "not_loaded": not_loaded}))
            return {"ok": True, "next": str(n)}
        after, before = _by_short_name(after), _by_short_name(before)
        end = fixed.example(bug["program"])
        failed_before = old.example(bug["program"])["kind"] == bug["error"]["kind"]
        broken = _still_broken(fixed, [t for t, e in before.items() if e == "PASSED" and after.get(t) != "PASSED"], ALL_TESTS_S) if finished else []
        wants = _wants(fixed, broken[0]) if broken and finished and not end["kind"] else ""
    passed = sum(e == "PASSED" for e in before.values())
    why = ("the bug is still there" if end["kind"] else "the bug did not show without the fix" if not failed_before else
           "the project's tests did not all finish, so I cannot tell what else the fix changes" if not finished or not passed or not after else
           f"with the fix, {len(broken)} other tests fail, such as {broken[0]}" if broken else "")
    keep("checked.json", json.dumps({"ok": not why, "why": why, "change": digest(now), "example_failed_before": failed_before,
                                     "example_now": end["kind"] or "works", "passed_before": passed, "broken": broken, "not_loaded": not_loaded}, indent=1))
    return {"ok": False, "error": f"The fix is in the project but is not confirmed: {why}", "wants": wants} if why else {"ok": True}


# ------------------------------------------------------------------- trying what a model proposes
CONTEXT, TREE = 16_000, 1500  # 24,000 showed hardly more of what the practice fixes change, and a small model reads slowly


def context(project: Path) -> dict[str, Any]:
    """The parts of the code that the report most likely speaks of: whole functions that share its rarer names. Kept in a file, as an answer can be cut off."""
    report, bug = kept("job.json")["report"], kept("reproduced.json")
    words = set(re.findall(r"[A-Za-z_]\w{2,}", report))
    frames = [(f, line) for f, line in bug.get("error", {}).get("frames", []) + kept("still.json").get("frames", [])]  # where it fails now counts most
    with _clean(project) as lab:
        everything = _sources(lab.root)
    sources = {n: s for n, s in everything.items() if not _is_test(n) and "/_vendor/" not in n}
    pieces, common = [], dict.fromkeys(words, 0)
    for name, source in sources.items():
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError):
            continue
        lines = source.splitlines()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                last = node.end_lineno or node.lineno
                if isinstance(node, ast.ClassDef):  # its head: the methods come by themselves
                    last = min([last, *(n.lineno - 1 for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))])
                text = "\n".join(lines[first - 1:last])
                has = set(re.findall(r"[A-Za-z_]\w{2,}", text)) & words
                for w in has:
                    common[w] += 1
                pieces.append((name, first, last, node.name, text, has))
    stems = {w.lower() for w in words}

    def score(piece: tuple[str, int, int, str, str, set[str]]) -> float:
        name, first, last, own, text, has = piece
        near = max([20.0 + i for i, (f, line) in enumerate(frames) if f == name and first <= line <= last], default=0.0)
        return near + sum(1 / common[w] ** 0.5 for w in has) + 3 * (own in words) + (Path(name).stem.lower() in stems) - len(text) / 6000

    out, room, used = [], CONTEXT, set()
    for name, first, last, _, text, _ in sorted(pieces, key=score, reverse=True):
        if any(name == n and first >= a and last <= b for n, a, b in used):
            continue
        if len(text) <= room:
            out.append({"file": name, "first_line": first, "code": text})
            used.add((name, first, last))
            room -= len(text)
        if room < 300 or len(out) >= 30:
            break
    found = json.dumps({"pieces": out, "files": " ".join(sorted(sources, key=lambda n: (n.count("/"), n)))[:TREE]})
    keep("context.json", found)
    return {"ok": True, "characters": len(found)}


_BAD = re.compile(r"\b(bug|fail\w*|wrong|incorrect\w*|unexpected\w*|reproduc\w*|error|error occurred)\b", re.IGNORECASE)
_GOOD = re.compile(r"\b(expected|correct\w*|as it should|pass\w*|success\w*)\b", re.IGNORECASE)


def _raises(body: list[ast.stmt]) -> bool:
    """Whether an error always comes out of these lines, or one stands in them that is not only the other branch of an if."""
    return any(isinstance(n, ast.Raise) or isinstance(n, ast.If) and _raises(n.body) and _raises(n.orelse or [ast.Raise()])
               or not isinstance(n, ast.If) and any(isinstance(x, ast.Raise) for x in ast.walk(n)) for n in body)


def _uncovered(program: str) -> str:
    """The same program without what hides its result: an error that is caught only to print that something is wrong, and a main part that never runs.

    Small models write this nearly every time, whatever they are told. An error that the program calls expected or correct stays caught."""
    try:
        tree = ast.parse(program)
    except SyntaxError:
        return program
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and not _raises(node.body):
            said = " ".join(str(n.value) for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str))
            gives_up = any(isinstance(n, ast.Call) and n.args and re.fullmatch(r"(sys\.|os\.)?_?exit", ast.unparse(n.func)) and ast.unparse(n.args[0]) != "0" for n in ast.walk(node))
            if gives_up or _BAD.search(said) and not _GOOD.search(said):
                node.body = [ast.Raise()]
    for top in tree.body:
        if isinstance(top, ast.If) and isinstance(top.test, ast.Compare) and isinstance(top.test.left, ast.Name) and top.test.left.id == "__name__":
            top.test = ast.Constant(True)
            for n in ast.walk(top):
                if isinstance(n, ast.Expr) and isinstance(n.value, ast.Name):  # "main" instead of "main()"
                    n.value = ast.Call(n.value, [], [])
    used: set[str] = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    for top in list(tree.body):
        if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)) and top.name not in used and not (top.args.args or top.args.posonlyargs or top.args.kwonlyargs or top.decorator_list):
            call = f"{top.name}()" if isinstance(top, ast.FunctionDef) else f"__import__('asyncio').run({top.name}())"
            tree.body += ast.parse(call).body
    return ast.unparse(ast.fix_missing_locations(tree))


def _rejoined(program: str) -> str:
    """The same program with the backslashes at line ends that got lost on the way here, if it can only be read with them."""
    try:
        ast.parse(program)
    except SyntaxError:
        lines = program.split("\n")
        broken = False
        for n, line in enumerate(lines[:-1]):
            broken = line.rstrip().endswith(",") and bool(lines[n + 1].strip()) and (broken or bool(re.match(r"\s*(assert|with|async with)\b", line)))
            if broken:
                lines[n] = line.rstrip() + " \\"
        with contextlib.suppress(SyntaxError):
            ast.parse("\n".join(lines))
            return "\n".join(lines)
    return program


def _first_end(lab: Lab, program: str) -> tuple[str, dict[str, Any]]:
    """How the program ends on the code as it was. If nothing seems wrong, once more without what could hide it."""
    program = _rejoined(program)
    end = lab.example(program)
    for _ in range(3):
        if not _doubtful(end, lab.names) or (less := _without_needless_import(program, end)) == program:  # unless the report speaks of that very error
            break
        program, end = less, lab.example(less)
    if there := _what_there_is(lab, end):
        end["there"] = there
    if (not end["kind"] or end["kind"] == "SystemExit" and not end["frames"]) and (plain := _uncovered(program)) != program:
        return plain, lab.example(plain)
    return program, end


def _without_needless_import(program: str, end: dict[str, Any]) -> str:
    """The program without an import that fails and that nothing in it uses."""
    quoted = re.findall(r"['\"]([\w.]+)['\"]", end["message"])
    if end["kind"] not in ("ImportError", "ModuleNotFoundError") or not quoted:
        return program
    tree = ast.parse(program)
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    lines = program.split("\n")
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)) and node.lineno == node.end_lineno and ";" not in lines[node.lineno - 1]:
            wrong = [a for a in node.names if (end["kind"] == "ImportError" and a.name == quoted[0] or end["kind"] == "ModuleNotFoundError" and (getattr(node, "module", None) or a.name) == quoted[0])
                     and (a.asname or a.name).split(".")[0] not in used]
            if wrong:
                node.names = [a for a in node.names if a not in wrong]
                lines[node.lineno - 1] = ast.unparse(node) if node.names else ""
                return "\n".join(lines)
    return program


def _names_in(tree: ast.Module) -> list[str]:
    """What can be imported from a module, as far as its text says it."""
    out = list[str]()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.append(node.name)
        elif isinstance(node, ast.ImportFrom):
            out += [a.asname or a.name for a in node.names if a.name != "*"]
        elif isinstance(node, ast.Assign):
            out += [t.id for t in node.targets if isinstance(t, ast.Name)]
    return [n for n in dict.fromkeys(out) if not n.startswith("_")]


def _what_there_is(lab: Lab, end: dict[str, Any]) -> str:
    """For a program that uses a name or an argument the project does not have: what it has. Nobody can guess that from the error."""
    quoted = re.findall(r"['\"]([\w.]+)['\"]", end["message"])
    sources = dict[str, ast.Module]()

    def trees() -> dict[str, ast.Module]:
        if not sources:
            for folder in lab.env["PYTHONPATH"].split(os.pathsep):
                for file in sorted(p for name in lab.names for p in [Path(folder, f"{name}.py"), *Path(folder, name).rglob("*.py")] if p.is_file()):
                    with contextlib.suppress(SyntaxError, ValueError, UnicodeDecodeError):
                        sources.setdefault(".".join(file.relative_to(folder).with_suffix("").parts).removesuffix(".__init__"), ast.parse(file.read_text()))
        return sources

    if end["kind"] == "ImportError" and len(quoted) > 1 and (known := [m for m in trees() if f".{quoted[1]}".endswith(f".{m}")]):
        name, module = quoted[0], max(known, key=len)
        near = sorted((f"{m}.{n}" for m, tree in trees().items() for n in _names_in(tree) if n.lower() == name.lower() or len(name) > 4 and difflib.SequenceMatcher(None, n.lower(), name.lower()).ratio() >= 0.7), key=lambda n: n.split('.')[-1] != name)
        has = _names_in(trees()[module])
        return (f"There is no {name} in {module}. " + (f"It has: {', '.join(has)[:400]}. " if has else "") + (f"Similar names in the project: {', '.join(near)[:200]}." if near else "")).strip()
    if end["kind"] == "ModuleNotFoundError" and quoted and quoted[0].split(".")[0] in lab.names:
        last = quoted[0].split(".")[-1]
        found = [m for m in trees() if m.split(".")[-1] == last or m.rpartition(".")[0] == quoted[0].rpartition(".")[0]]
        return f"Modules there are: {', '.join(found)[:400]}." if found else ""
    if end["kind"] == "TypeError" and (call := re.match(r"(?:(\w+)\.)?(\w+)\(\) (?:missing|got|takes)", end["message"])):
        owner, name = call.groups()
        ways = [f"{m}: def {n.name}({ast.unparse(n.args)})" for m, tree in trees().items() for top in ast.walk(tree) if isinstance(top, (ast.ClassDef, ast.Module)) and (not owner or getattr(top, "name", "") == owner)
                for n in top.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
        return f"It is defined as {'; '.join(ways)[:400]}." if 0 < len(ways) <= 3 else ""
    if end["kind"] == "AttributeError" and len(quoted) > 1:
        kinds = [(m, top) for m, tree in trees().items() for top in ast.walk(tree) if isinstance(top, ast.ClassDef) and top.name == quoted[0]]
        has = _names_in(trees()[quoted[0]]) if quoted[0] in trees() else [n for _, top in kinds[:1] for n in _names_in(ast.Module(top.body, []))]
        return f"{quoted[0]} has no {quoted[-1]}. It has: {', '.join(has)[:400]}." if has else ""
    return ""


def _asked_for(end: dict[str, Any], names: set[str]) -> bool:
    """The error is only that a name, or an argument, is missing which the report wants the project to have."""
    if end["kind"] == "TypeError" and (got := re.search(r"unexpected keyword argument '(\w+)'", end["message"])):
        return bool(re.search(rf"\b{re.escape(got[1])}\b", kept("job.json").get("report", "")))
    quoted = re.findall(r"['\"]([\w.]+)['\"]", end["message"])
    if end["kind"] in ("ImportError", "ModuleNotFoundError"):
        named = [q for q in quoted if q.split(".")[0] in names and ("." in q or len(quoted) > 1)]
        wanted = quoted[0].split(".")[-1] if named else ""
    else:
        wanted = quoted[-1] if len(quoted) > 1 and end["kind"] == "AttributeError" else ""
    return bool(wanted) and bool(re.search(rf"\b{re.escape(wanted)}\b", kept("job.json").get("report", "")))


def _elsewhere(end: dict[str, Any]) -> str:
    """Where the project has the name that could not be imported, if it has it in another place and the report does not ask for this one."""
    quoted = re.findall(r"['\"]([\w.]+)['\"]", end["message"])
    near = end.get("there", "").partition("in the project: ")[2]
    if end["kind"] != "ImportError" or end["frames"] or len(quoted) < 2 or not (place := re.search(rf"[\w.]+\.{re.escape(quoted[0])}\b", near)):
        return ""
    name, module, report = re.escape(quoted[0]), re.escape(quoted[1]), kept("job.json").get("report", "")
    return "" if re.search(rf"\b{module}\.{name}\b|\bfrom\s+{module}\s+import\b[^\n]*\b{name}\b", report) else place[0]


def _with_empty(program: str, end: dict[str, Any], names: set[str]) -> str:
    """The program with something of the missing name that always gives back nothing. If it runs like that, it says nothing about what the name should do."""
    quoted = re.findall(r"['\"]([\w.]+)['\"]", end["message"])
    imports = "\n".join(ast.unparse(n) for n in ast.parse(program).body if isinstance(n, (ast.Import, ast.ImportFrom)))
    if end["kind"] == "ModuleNotFoundError":
        put = f"_new = type(sys)({quoted[0]!r}); _new.__path__ = []; _new.__getattr__ = lambda name: _nothing; sys.modules[{quoted[0]!r}] = _new"
    elif end["kind"] == "ImportError":
        put = f"import importlib; setattr(importlib.import_module({quoted[1]!r}), {quoted[0]!r}, _nothing)"
    else:
        put = (f"{imports}\nfor _name, _module in list(sys.modules.items()):\n    if _name.split('.')[0] in {sorted(names)!r}:\n"
               f"        for _at in (_module if _name == {quoted[0]!r} else None, vars(_module).get({quoted[0]!r})):\n"
               f"            if _at is not None: setattr(_at, {quoted[-1]!r}, _nothing)")
    return f"import sys\ndef _nothing(*a, **k): return None\n{put}\n{program}"


def _says_something(lab: Lab, program: str, end: dict[str, Any]) -> str:
    """Why a program that only fails because a name is missing is too weak; empty if it is not, or fails in another way."""
    if end["kind"] in ("", "AssertionError", "TypeError") or end["frames"] or not _asked_for(end, lab.names):
        return ""
    empty = lab.example(_with_empty(program, end, lab.names))
    if empty["kind"] in ("NameError", "UnboundLocalError"):  # it stopped before anybody could see this
        return f"the program itself does not work: {empty['kind']}: {empty['message']}"
    if empty["kind"]:
        return ""
    return "it would run with any function of that name, even one that gives nothing back: assert what it has to give back"


def _shows_a_bug(end: dict[str, Any], program: str, names: set[str]) -> str:
    """Why this end of a program says nothing about the project; empty if it may."""
    if not end["kind"]:
        nodes = list(ast.walk(ast.parse(program)))
        held = [ast.unparse(n)[:200] for n in nodes if isinstance(n, ast.Assert)][-3:]
        swallows = "" if held or not any(isinstance(n, ast.ExceptHandler) for n in nodes) else (
            ". It catches errors itself with try and except, and then goes on: leave every try out, so that the error comes through, and end with an assert")
        return "it ends without an error, so it does not show the bug: what it calls works already. The bug shows in something else that the report speaks of" + (
            f". This was true before anything was changed: {'; '.join(f'`{h}`' for h in held)}. Assert the very thing that the report says is wrong or missing, with the value it should have. That something is there is not enough: call it and compare what it gives back" if held else swallows)
    if end["kind"] in ("NotIsolated", "TimeoutExpired", "SyntaxError", "IndentationError", "Crash", "NameError"):
        return f"the program itself does not work: {end['kind']}: {end['message']}"
    if end["kind"] != "AssertionError" and re.search(r"unable to find the server|name resolution|name or service not known|nodename nor servname|getaddrinfo failed|max retries exceeded with url",
                                                     f"{end['message']}", re.I):
        return (f"it needs the network, and there is none here: {end['kind']}: {end['message'][:200]}. Give the project the answer yourself, with a small object that stands in for the "
                "connection, or call the function inside the project that the report names as the cause")
    if (not end["frames"] or end.get("own")) and end["kind"] != "AssertionError" and not _asked_for(end, names):
        return " ".join(["the program itself fails, not the project:", f"{end['kind']}: {end['message']}", f"{end['at']}." if end.get("at") else "", end.get("there", "")]).strip()
    named = end["frames"] and re.search(rf"\b{re.escape(end['kind'])}\b", kept("job.json").get("report", ""))
    if "assert" not in program and not named:  # the very error that the report names, raised inside the project, needs no assert
        return "it has no assert that says what is right"
    return ""


def _classes(root: Path) -> set[str]:
    files = (root / f for f in git(root, "ls-files", "*.py").splitlines() if not _is_test(f))
    return {n for f in files if f.is_file() for n in re.findall(r"^class (\w+)", f.read_text(encoding="utf-8", errors="replace"), re.MULTILINE)}


def _copies(root: Path, program: str) -> str:
    classes = _classes(root)
    if double := _imitates(program, classes):
        return f"it tests its own class {double} instead of the project's. No change of the project can ever make it work. Call the project's own class"
    if name := _reads_back(program, classes):
        return (f"it sets `{name}` on the class itself and then only reads back what it put there, so no code of the project runs in between and no change of the project can make it work. "
                "Make an object of the class, giving it the value in the way the project's users do, and look at that")
    return ""


def _reads_back(program: str, names: set[str]) -> str:
    """An attribute that the program puts on a class of the project and reads again before it calls anything."""
    nodes = list(ast.walk(ast.parse(program)))
    calls = [n.lineno for n in nodes if isinstance(n, ast.Call)]
    spots = [(n.lineno, ast.unparse(n), type(n.ctx)) for n in nodes if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in names]
    for at, name, how in spots:
        read = min((line for line, other, what in spots if other == name and what is ast.Load and line > at), default=0)
        if how is ast.Store and read and not any(at < c < read for c in calls):
            return name
    return ""


def _imitates(program: str, names: set[str]) -> str:
    """A class of the program that is a copy of one in the project, by its name: 'BuggyShelf' for 'Shelf'. One that builds on the project's class is none, nor one
    that stands in for something the project is given: a 'MockShelf'."""
    for node in ast.walk(ast.parse(program)):
        if isinstance(node, ast.ClassDef) and not re.match(r"_*(Mock|Fake|Stub|Dummy)", node.name):
            built_on = {n.id if isinstance(n, ast.Name) else n.attr for b in node.bases for n in ast.walk(b) if isinstance(n, (ast.Name, ast.Attribute))}
            if not built_on & names and any(len(n) > 5 and n[0].isupper() and n in node.name for n in names):
                return node.name
    return ""


def _doubtful(end: dict[str, Any], names: set[str]) -> str:
    """The error itself if it is not a failed assert and nothing like it is in the report: then the program may well be what is wrong."""
    if end["kind"] in ("", "AssertionError") or _asked_for(end, names) or re.search(rf"\b{re.escape(end['kind'])}\b", kept("job.json").get("report", "")):
        return ""
    return f"{end['kind']}: {end['message']}"[:300]


def try_program(project: Path) -> dict[str, Any]:
    """``doubted``: errors that earlier programs ended with. One that comes again is believed."""
    program, doubted = kept("proposal.json")["program"], kept("proposal.json").get("doubted", [])
    with _clean(project) as lab:
        program, end = _first_end(lab, program)
        why, doubt = _shows_a_bug(end, program, lab.names) or _copies(lab.root, program) or _says_something(lab, program, end), _doubtful(end, lab.names)
    if (place := _elsewhere(end)) and (told := f"{end['kind']}: {end['message'].split(' (')[0]}"[:300]) not in doubted:
        return {"ok": False, "doubt": told, "error": f"it ends with {told}. The project has it as {place}: import it from there, or show the same error again if the report wants it in both places"}
    if not why and doubt and doubt not in doubted:
        return {"ok": False, "doubt": doubt, "error": f"it ends with {doubt}, {end.get('at', '')}; {end.get('inside', '')}. The report says nothing of such an error, so the program itself may be wrong. "
                                                     "Give the project what it needs there, a file or key of your own making, and correct it so that a failed assert shows the bug, or show the same error again if it is the bug"}
    if why:
        return {"ok": False, "error": why}
    keep("reproduced.json", json.dumps({"ok": True, "program": program, "error": end, "by": "model"}, indent=1))
    return {"ok": True, "saw": f"{end['kind']}: {end['message']}"}


def _but_for_blank_lines(source: str, old: str) -> str:
    """The one place in the source with the same lines, if only empty lines and spaces at line ends differ. Empty if there is none or more than one."""
    lines = source.splitlines(keepends=True)
    full = [(n, line.rstrip()) for n, line in enumerate(lines) if line.strip()]
    want = [line.rstrip() for line in old.splitlines() if line.strip()]
    found = [n for n in range(len(full) - len(want) + 1) if [line for _, line in full[n:n + len(want)]] == want] if want else []
    return "".join(lines[full[found[0]][0]:full[found[0] + len(want) - 1][0] + 1]) if len(found) == 1 else ""


def _close(a: str, b: str) -> bool:
    return difflib.SequenceMatcher(None, a.strip(), b.strip(), autojunk=False).ratio() >= 0.8


def _with_backslashes(source: str, text: str) -> str:
    """A text in which "\\0" became a line break and "0", because its writer had no way to write it. Such a line is joined again if the source has it so."""
    there, out = {line.rstrip() for line in source.splitlines() if "\\" in line}, list[str]()
    for line in text.split("\n"):
        joined = [f"{out[-1]}\\{n}{line}" for n in ("", "n") if f"{out[-1]}\\{n}{line}".rstrip() in there] if out else []
        out = [*out[:-1], joined[0]] if joined else [*out, line]
    return "\n".join(out)


def _but_for_slips(source: str, old: str) -> tuple[str, dict[str, str]]:
    """The one place in the source that the text was copied from, if only a few lines of it were copied with a slip (a model lost the end of "if x == '(':"). With each
    such line and what it should be. Empty if there is no such place, or more than one."""
    lines = source.splitlines(keepends=True)
    full = [(n, line.rstrip()) for n, line in enumerate(lines) if line.strip()]
    want = [line.rstrip() for line in old.splitlines() if line.strip()]
    found = []
    for n in range(len(full) - len(want) + 1):
        wrong = [(a, b) for a, (_, b) in zip(want, full[n:n + len(want)]) if a != b]
        if len(want) - len(wrong) >= 3 and len(wrong) <= max(1, len(want) // 8) and all(_close(a, b) for a, b in wrong):
            found.append((n, dict(wrong)))
    if len(found) != 1:
        return "", {}
    n, slips = found[0]
    return "".join(lines[full[n][0]:full[n + len(want) - 1][0] + 1]), slips


def _parses(text: str) -> str:
    try:
        ast.parse(text)
    except SyntaxError as exc:
        return str(exc)
    return ""


def _without_a_slip(whole: Callable[[str], str], old: str, new: str) -> str:
    """The new text if one line of it, put back to what the file has there, makes the file valid Python. Else empty. Whether the change is right is found out afterwards, as for any other."""
    lines, before = new.split("\n"), old.split("\n")
    for n, line in enumerate(lines):
        for real in before:
            if line.strip() and line not in before and real not in lines and _close(line, real):
                tried = "\n".join([*lines[:n], real, *lines[n + 1:]])
                if not _parses(whole(tried)):
                    return tried
    return ""


def _defined(source: str) -> set[str]:
    """The functions and classes at the top of a file."""
    try:
        return {n.name for n in ast.parse(source).body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    except (SyntaxError, ValueError):
        return set()


def _edit(root: Path, edits: list[dict[str, str]]) -> str:
    """Put the edits into a copy. Returns why not, or nothing."""
    replaced = list[tuple[Path, str, str]]()
    for e in edits:
        path = (root / e["file"]).resolve()
        if _is_test(e["file"]):
            return "tests may not be changed"
        fresh = path.is_relative_to(root.resolve()) and not path.exists() and path.parent.is_dir() and path.suffix == ".py" and ".git" not in path.parts and not e["old"].strip()
        if fresh:
            if why := _parses(e["new"]):
                return f"{e['file']} is not valid Python: {why}"
            path.write_text(e["new"].rstrip("\n") + "\n", encoding="utf-8")
            continue
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            return f"there is no file {e['file']}"
        source = path.read_text(encoding="utf-8")
        if not e["old"].strip() and path.suffix == ".py" and _defined(e["new"]):  # a new function or class for a file that is there
            if there := _defined(source) & _defined(e["new"]):
                return f"{e['file']} already has {min(there)}. Give its old text and the new one, or leave it as it is"
            path.write_text(f"{source.rstrip()}\n\n\n{e['new'].strip()}\n".lstrip("\n"), encoding="utf-8")
            continue
        if e["old"] not in source and (whole_old := _with_backslashes(source, e["old"])) != e["old"]:
            e = {**e, "old": whole_old, "new": _with_backslashes(source, e["new"])}
        new, old = e["new"], e["old"] if source.count(e["old"]) else _but_for_blank_lines(source, e["old"])
        if not old.strip():
            old, slips = _but_for_slips(source, e["old"])
            new = "\n".join(slips.get(line.rstrip(), line) for line in new.split("\n"))
        if source.count(old) != 1 or not old.strip():
            shown = f". The whole file is:\n{source}" if len(source) <= 1500 else "" if old.strip() else _what_stands_there(source, e["old"])
            return f"the old text stands {source.count(old) if old.strip() else 0} times in {e['file']}, it must stand there exactly once{shown}"

        def whole(text: str, source: str = source, old: str = old) -> str:
            return source.replace(old, text + "\n" * (old.endswith("\n") and not text.endswith("\n")))

        if path.suffix == ".py" and (why := _parses(whole(new))) and not (new := _without_a_slip(whole, old, new)):
            return f"{e['file']} is not valid Python any more: {why}"
        path.write_text(whole(new), encoding="utf-8")
        replaced.append((path, old, new))
    _keep_what_was_only_the_place(root, replaced)
    return ""


def _what_stands_there(source: str, old: str) -> str:
    """The place in a long file that an old text means which is not in it. Nobody can copy exactly what they have not seen."""
    lines, want = source.splitlines(), [line.strip() for line in old.strip().splitlines()]
    near = difflib.SequenceMatcher(lambda x: not x, [line.strip() for line in lines], want, autojunk=False).find_longest_match(0, len(lines), 0, len(want))
    imports = [n for n, line in enumerate(lines) if re.match(r"(import|from) ", line)] if re.match(r"(import|from) ", want[0] if want else "") else []
    first = max(0, near.a - near.b) if near.size and (near.size > 1 or not imports) else imports[0] if imports else 0
    # Lines that the old text leaves out move everything: it begins where its own first line stands.
    if near.size and (above := [n for n in range(max(0, near.a - 40), near.a + 1) if lines[n].strip() == want[0]]):
        first = above[-1]
    # No line is the same, but one may be nearly so: "multipart", for "multipart>=0.2.0",
    if not near.size and not imports and (like := difflib.get_close_matches(want[0] if want else "", [line.strip() for line in lines], 1, 0.6)):
        first = [line.strip() for line in lines].index(like[0])
    there = "\n".join(lines[first:max(first + min(len(want) + 2, 40), near.a + near.size if first <= near.a < first + 41 else 0)])[:1400]
    return f". The old text that begins with {want[0][:80]!r} is not there. From line {first + 1} the file really has:\n{there}" if want else ""


def _keep_what_was_only_the_place(root: Path, replaced: list[tuple[Path, str, str]]) -> None:
    """An edit that wants to add a function often gives the one above it as the old text, and so takes it away. If something still uses that one, it stays."""
    def made(text: str) -> set[str]:
        return set(re.findall(r"(?m)^\s*(?:async )?(?:def|class) (\w+)", text))

    for path, old, new in replaced:
        gone, source = made(old) - made(new), path.read_text(encoding="utf-8")
        if not gone or not made(new) - made(old) or source.count(new) != 1 or not re.match(r"\s*(@|(async )?def |class )", old) or _parses(textwrap.dedent(old)):
            continue
        if any(re.search(rf"\b{name}\b", text) for name in gone for text in _sources(root).values()):
            both = source.replace(new, old.rstrip("\n") + ("\n\n" if old[0].isspace() else "\n\n\n") + new)
            if not _parses(both):
                path.write_text(both, encoding="utf-8")


def _places(diff: str) -> list[tuple[str, int]]:
    """File and line, as they now are, of everything that a change added or took away."""
    places, name = list[tuple[str, int]](), ""
    for line in diff.splitlines():
        if line.startswith("+++ "):
            name, at = line[6:], 0
        elif got := re.match(r"@@ -\S+ \+(\d+)", line):
            at = int(got[1])
        elif line.startswith(("+", "-", " ")) and not line.startswith("---"):
            if line[0] != " " and line[1:].strip():
                places.append((name, at))
            at += line[0] != "-"
    return places


def _left_alone(root: Path, report: str, diff: str) -> str:
    """What the report itself names as the thing to change ("Function: name(...)"), if the change touches none of it. Then it may well make the report's example work, but by another way than was asked for."""
    named = list[str]()
    for kind, words in re.findall(r"^\W*(Function|Method|Class|Location)\W*:\W*(.+)$", report, re.MULTILINE):
        if kind != "Location":
            named += re.findall(r"^[\w.]+", words)
        elif named and _is_test(words.split()[0].strip("`*,")):
            named.pop()
    touched = set(re.findall(r"^[+-]\s*(?:async )?(?:def|class) (\w+)", diff, re.MULTILINE))
    places = _places(diff)
    for name in {name for name, _ in places if name.endswith(".py")}:
        with contextlib.suppress(SyntaxError):  # a file for another Python
            tree = ast.parse((root / name).read_text(encoding="utf-8"))
            touched |= {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                        and any(file == name and n.lineno <= at <= (n.end_lineno or n.lineno) for file, at in places)}
    return "" if any(touched & set(n.split(".")) for n in named) else ", ".join(dict.fromkeys(named))


def _never_run(lab: Lab, program: str, diff: str) -> str:
    """The changed functions, if the program calls none of them: then no change there can ever make it work. Empty if one is called or the change lies outside of functions."""
    places = _places(diff)
    changed = set[tuple[str, str]]()
    for name, at in places:
        if not name.endswith(".py"):
            return ""
        around = [n for n in ast.walk(ast.parse((lab.root / name).read_text(encoding="utf-8"))) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.lineno <= at <= (n.end_lineno or n.lineno)]
        if not around:
            return ""
        changed.add((name, max(around, key=lambda n: n.lineno).name))
    ran = lab.example(program, sorted(changed)) if changed else {}
    return "" if not changed or ran["kind"] == "TimeoutExpired" or ran["returns"] else ", ".join(sorted({n for _, n in changed}))


def _code(diff: str) -> list[str]:
    """What a change does, without its comments, blank lines and places: the same fix in another dress is no new one."""
    lines = (re.sub(r"(^|\s)#.*", "", line[1:]).rstrip() for line in diff.splitlines() if re.match(r"[-+](?![-+]{2} )", line))
    return [line for line in lines if line]


def _on_top(root: Path, edits: list[dict[str, str]]) -> bool:
    """The edits may be meant for the code with the fix that was turned down: who corrects a fix often says only what changes in it."""
    git(root, "checkout", "-q", "--", ".")  # nothing left of the first try
    git(root, "clean", "-qfd")
    git(root, "apply", "--whitespace=nowarn", "-", text=_turned_down()[-1]["diff"])
    return not _edit(root, edits)


def try_edits(project: Path) -> dict[str, Any]:
    """A proposed change holds if the program works with it and no near test that passed before fails."""
    edits, bug = kept("proposal.json")["edits"], kept("reproduced.json")
    with _clean(project) as lab, _clean(project) as old:
        if (why := _edit(lab.root, edits)) and not (_turned_down() and _on_top(lab.root, edits)):
            return {"ok": False, "error": why}
        if new := git(lab.root, "ls-files", "--others", "--exclude-standard").splitlines():
            git(lab.root, "add", "--intent-to-add", "--", *new)
        diff = git(lab.root, "diff")
        if not diff.strip():
            return {"ok": False, "error": "this changes nothing"}
        if any(_code(r["diff"]) == _code(diff) for r in _turned_down()):
            return {"ok": False, "error": "this is the change that was turned down"}
        end = lab.example(bug["program"])
        if end["kind"]:
            where = "; ".join(f"{f} line {n}" for f, n in end["frames"][-3:])
            moved = [f for f, _ in end["frames"][-3:]] != [f for f, _ in bug["error"]["frames"][-3:]] or end["message"] != bug["error"]["message"]
            if moved:
                with locked():
                    keep("still.json", json.dumps({"frames": end["frames"]}))
            if not moved and (never := _never_run(lab, bug["program"], diff)):
                return {"ok": False, "unreached": never, "error": f"the program still fails: {end['kind']}: {end['message']} {end.get('values', '')}. It never runs what was changed ({never})"}
            unmoved = bool(_doubtful(end, old.names)) and (not end["frames"] or (end["kind"], end["message"]) == (bug["error"]["kind"], bug["error"]["message"]))
            return {"ok": False, "moved": moved, "unmoved": f"{end['kind']}: {end['message']}" if unmoved else "", "error": f"the program still fails: {end['kind']}: {end['message']} {end.get('values', '')} {where} {end.get('inside', '')}".rstrip()}
        for r in _turned_down():
            if r["program"] and (end := lab.example(r["program"]))["kind"]:
                return {"ok": False, "error": f"the program that turned the earlier change down still fails: {end['kind']}: {end['message']} {end.get('values', '')} {end.get('inside', '')}".rstrip()}
        files = [e["file"] for e in edits]
        names = {n for f in files for n in re.findall(r"def (\w+)", diff)} | {Path(f).stem for f in files}
        near = _near(old.root, files, names)
        with ThreadPoolExecutor(2) as pool:
            before, after = pool.map(lambda x: x.tests(near), (old, lab))
        if broken := sorted(_still_broken(lab, [t for t, e in before.items() if e == "PASSED" and after.get(t) != "PASSED"])):
            with locked():
                keep("rivals.json", json.dumps({"fixes": [*kept("rivals.json").get("fixes", []), {"edits": edits, "breaks": broken[0]}]}))
            return {"ok": False, "error": f"{len(broken)} tests that passed now fail, such as {broken[0]}{_wants(lab, broken[0])}"}
    with locked():
        if not kept(name := "better.json" if _turned_down() else "fix.json"):
            keep(name, json.dumps({"words": kept("proposal.json").get("words", "a proposed change")[:100], "diff": diff, "by": "model",
                                         "tests": near, "passed_before": sum(e == "PASSED" for e in before.values())}, indent=1))
    return {"ok": True}


def second(project: Path) -> dict[str, Any]:
    """Another program for the same report, written without seeing the first one or the fix: it must fail before and work now."""
    program = kept("proposal.json")["program"]
    with Lab(project) as fixed, Lab(project) as old:
        _as_it_was(old.root)
        program, before = _first_end(old, program)
        now = fixed.example(program)
        why = _shows_a_bug(before, program, old.names) or _copies(old.root, program) or _says_something(old, program, before)
    if why:
        return {"ok": False, "usable": False, "error": why}
    if now["kind"]:
        if _doubtful(before, old.names) and (now["kind"], now["message"]) == (before["kind"], before["message"]):
            return {"ok": False, "usable": False, "error": f"it ends with {now['kind']}: {now['message']} with and without the fix, {now.get('at', '')}; {now.get('inside', '')}. The report says nothing of such an error, so the program itself may be wrong. "
                    "Give the project what it needs there"}
        return {"ok": False, "usable": True, "error": f"a second program for the report still fails: {now['kind']}: {now['message']} {now.get('values', '')}".strip()}
    return {"ok": True, "rival": _rival(project, program)}


def _rival(project: Path, program: str) -> str:
    """The existing test that spoke against an earlier fix, if that fix does all that this program checks too.

    The fix that was kept may then have been narrowed until the old test passed, and leave out just what the report asks for. In a real run it did: that test had to change."""
    for other in kept("rivals.json").get("fixes", []):
        with Lab(project) as lab:
            _as_it_was(lab.root)
            if not _edit(lab.root, other["edits"]) and not lab.example(program)["kind"]:
                return str(other["breaks"])
    return ""


# ------------------------------------------------------------------------------------ changing
class locked:
    def __enter__(self) -> None:
        self.stream = open(HERE / "lock", "a")
        fcntl.flock(self.stream, fcntl.LOCK_EX)

    def __exit__(self, *_: object) -> None:
        self.stream.close()


def apply(project: Path) -> dict[str, Any]:
    now, fix = change(project), _fix()["diff"]
    if now == fix:
        return {"ok": True, "note": "it was already there"}
    if now and now != kept("fix.json")["diff"]:
        return {"ok": False, "error": "the project has other changes"}
    if now:  # nothing but Solaceo's own fix that was turned down
        _as_it_was(project)
        git(project, "reset", "-q")
    git(project, "apply", "--whitespace=nowarn", "-", text=fix)
    if new := git(project, "ls-files", "--others", "--exclude-standard").splitlines():  # nothing else was there, so these came with the fix
        git(project, "add", "--intent-to-add", "--", *new)
    return {"ok": True}


def reject(project: Path) -> dict[str, Any]:
    """A second look turned the fix down. It stays where it is until there is a better one."""
    said = kept("proposal.json")
    keep("rejected.json", json.dumps({"fixes": [*_turned_down(), {"diff": change(project), "why": said["why"], "program": said["program"]}]}, indent=1))
    return {"ok": True}


def turned_down(project: Path) -> dict[str, Any]:
    now = change(project)
    return {"ok": True, "why": next((r["why"] for r in _turned_down() if r["diff"] == now), "")}


def save(project: Path) -> dict[str, Any]:
    if git(project, "rev-parse", "HEAD").strip() != start():
        return {"ok": True, "note": "it was already saved"}
    fix = _fix()
    git(project, "commit", "-qam", f"Fix {kept('reproduced.json')['error']['kind']}: {fix['words']}")
    return {"ok": True}


def publish(project: Path) -> dict[str, Any]:
    git(project, "push", "origin", "HEAD:main")
    return {"ok": True}


def main() -> None:
    what, project = sys.argv[1], Path(sys.argv[2]).resolve()
    try:
        if len(sys.argv) > 3:
            keep("proposal.json", base64.b64decode(sys.argv[3]).decode())
        trying = {"reproduce": reproduce, "find": find, "check": check, "context": context, "try_program": try_program, "try_edits": try_edits,
                  "second": second}
        if what.startswith("check_part"):
            out = check(project, what.removeprefix("check_part"))
        elif what in trying:
            out = trying[what](project)
        else:
            with locked():
                out = {"state": state, "apply": apply, "save": save, "publish": publish, "apply_better": apply, "reject": reject, "turned_down": turned_down}[what](project)
    except Exception as exc:  # noqa: BLE001 - whatever goes wrong here is this tool's answer
        out = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    print("\n" + json.dumps(out))


if __name__ == "__main__":
    main()

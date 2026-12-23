"""Run a project's own existing tests against one source tree, with the project's own test tool.

Standalone on purpose, like ``repair_probe_worker``: it runs inside the sandbox on the target project's
Python (3.6 or later). Reads one JSON job on stdin, ``{"tree", "tests", "budget", "seconds"}``, and writes
``{"tests": {name: status}, "notes": {name: [what the test looked at, ..., status]},
"calls": {name: [[watched function, what it returned], ...]}}`` on stdout. Statuses
are pass, skip, timeout or ``fail:<type>``. Tests not reached when the budget ran out are left out. Notes come from
tests rewritten by ``repair_checks.recording_tests``, which call ``__probe_note__``. The job's ``watch``,
``{file: [function, ...]}``, names the functions whose calls to note.
"""

import builtins
import json
import os
import random
import re
import runpy
import signal
import sys
import time
import unittest

RESULTS = {}  # type: dict
NOTES = {}  # type: dict
CALLS = {}  # type: dict
WATCH = {}  # type: dict
STATE = {"test": None, "end": 0.0, "seconds": 5.0, "out": None}
PROBE_MARK = "__probe"
MOST_NOTES = 40
MOST_CALLS = 30
GRACE = 3.0
DJANGO_RUNNER = "tests/runtests.py"


class OutOfTime(BaseException):
    """Not an Exception, so a test cannot swallow it."""


class BudgetSpent(KeyboardInterrupt):
    """Ends the whole run: test tools let a KeyboardInterrupt through."""


def _stop(_signum, _frame):
    late = time.time() - STATE["end"]
    if late > GRACE and STATE["out"] is not None:
        _finish(outcome())  # the test tool did not let the first interrupts end the run
    if late >= 0:
        signal.setitimer(signal.ITIMER_REAL, GRACE)
        raise BudgetSpent
    signal.setitimer(signal.ITIMER_REAL, late * -1)
    raise OutOfTime


def _finish(result):
    """Write the result and leave at once, without waiting for threads or exit handlers."""
    signal.setitimer(signal.ITIMER_REAL, 0)
    with os.fdopen(STATE["out"], "wb") as out:
        out.write(json.dumps(result).encode())
    os._exit(0)


def _begin(name):
    """Start the clock for one test, and make its random numbers the same on every run."""
    left = STATE["end"] - time.time()
    if left <= 0:
        raise BudgetSpent
    STATE["test"] = name
    random.seed(0)
    if "numpy" in sys.modules:
        sys.modules["numpy"].random.seed(0)
    signal.setitimer(signal.ITIMER_REAL, min(left, STATE["seconds"]))
    if WATCH:
        sys.setprofile(_watch)


def _end():
    sys.setprofile(None)
    STATE["test"] = None
    signal.setitimer(signal.ITIMER_REAL, max(0.01, STATE["end"] - time.time()))


def show(value):
    """Return stable text for a value: no addresses, no temporary paths, no counters."""
    text = str(value)
    if re.fullmatch(r"<[\w.<>]+ (object|instance)? ?at 0x[0-9a-fA-F]+>", text) and hasattr(value, "__dict__"):
        text = str(sorted(vars(value).items(), key=lambda item: item[0]))
    text = re.sub(r"0x[0-9a-fA-F]+", "0x", type(value).__name__ + ":" + text)
    text = re.sub(r"/tmp/[\w./-]+", "/tmp", text)
    return re.sub(r"_\d{2,}", "_N", text)[:1500]


def plain(value, depth=2):
    """Describe a returned value without running any code of its own: other objects show as their type only."""
    if value is None or type(value) in (bool, int, float, complex, str, bytes):
        return repr(value)[:300]
    kind = type(value).__name__
    if type(value) in (list, tuple) and depth:
        return kind + "[" + ", ".join(plain(v, depth - 1) for v in value[:10]) + "]"
    if type(value) is dict and depth:
        items = list(value.items())[:10]
        return kind + "{" + ", ".join(plain(k, depth - 1) + ": " + plain(v, depth - 1) for k, v in items) + "}"
    if type(value) in (set, frozenset) and depth:
        return kind + str(sorted(plain(v, depth - 1) for v in value)[:10])
    if kind == "ndarray" and value.dtype.kind in "biufcSU":
        return kind + str(value.shape) + str(value.ravel()[:20].tolist())
    return kind


def _watch(frame, event, value):
    """The profile hook: note what each watched function returned."""
    if event != "return":
        return
    code = frame.f_code
    names = WATCH.get(code.co_filename)
    if names and code.co_name in names:
        seen = CALLS.setdefault(STATE["test"], [])
        if len(seen) < MOST_CALLS:
            text = re.sub(r"0x[0-9a-fA-F]+", "0x", plain(value))
            seen.append([code.co_name, re.sub(r"/tmp/[\w./-]+", "/tmp", text)])


def note(look):
    """Record what a check in a test was about to look at."""
    try:
        seen = show(look())
    except Exception as error:  # noqa: BLE001
        seen = "raise:" + type(error).__name__
    seen_so_far = NOTES.setdefault(STATE["test"], [])
    if len(seen_so_far) < MOST_NOTES:
        seen_so_far.append(seen)


def _set(name, status):
    """Keep the worst status: a test can pass and then fail while it is being torn down."""
    if not RESULTS.get(name, "").startswith("fail"):
        RESULTS[name] = "timeout" if status == "fail:OutOfTime" else status


class PytestRecorder:
    """The pytest plugin that notes how each test ended."""

    def pytest_runtest_setup(self, item):
        _begin(item.nodeid)

    def pytest_runtest_logfinish(self, nodeid):
        _end()

    def pytest_runtest_makereport(self, item, call):
        if call.excinfo is None:
            if call.when == "call":
                _set(item.nodeid, "pass")
            return
        kind = call.excinfo.typename
        if kind != "BudgetSpent":
            _set(item.nodeid, "skip" if kind in ("Skipped", "XFailed") else "fail:" + kind)

    def pytest_collectreport(self, report):
        if report.failed:
            _set(report.nodeid + "::import", "fail:collect")


def run_pytest(tree, tests):
    """Run the files with pytest. Plugins that need a network, a display or many processes stay off."""
    import pytest

    os.chdir(tree)
    pytest.main(["-q", "-p", "no:cacheprovider", "--tb=no", "--continue-on-collection-errors", *tests], plugins=[PytestRecorder()])


def _record_unittest():
    """Make unittest's text result note how each test ended, whichever runner is on top of it."""
    result = unittest.TextTestResult

    def patch(method, status):
        old = getattr(result, method)

        def noted(self, test, *rest):
            kind = rest[0][0].__name__ if status == "fail" else ""
            if kind != "BudgetSpent":
                _set(test.id(), "fail:" + kind if status == "fail" else status)
            return old(self, test, *rest)

        setattr(result, method, noted)

    for method, status in (("addSuccess", "pass"), ("addFailure", "fail"), ("addError", "fail"),
                           ("addSkip", "skip"), ("addExpectedFailure", "pass")):
        patch(method, status)
    start, stop = result.startTest, result.stopTest

    def start_test(self, test):
        _begin(test.id())
        start(self, test)

    def stop_test(self, test):
        stop(self, test)
        _end()

    result.startTest, result.stopTest = start_test, stop_test


def django_labels(tests):
    """Turn ``tests/lookup/test_x.py`` into the label ``lookup.test_x`` that Django's runner takes."""
    return [t[len("tests/"):-len(".py")].replace("/", ".") for t in tests if not t.endswith("__init__.py")]


def run_django(tree, tests):
    _record_unittest()
    os.chdir(os.path.join(tree, "tests"))
    sys.path.insert(0, os.getcwd())
    sys.argv = ["runtests.py", "--parallel", "1", "-v", "0", *django_labels(tests)]
    runpy.run_path("runtests.py", run_name="__main__")


def outcome():
    """Return what has been seen so far."""
    tests = {name: status for name, status in RESULTS.items() if PROBE_MARK not in name}
    notes = {name: [*NOTES.get(name, []), status] for name, status in RESULTS.items() if PROBE_MARK in name}
    return {"tests": tests, "notes": notes, "calls": CALLS, "error": None}


def work(job):
    """Run the tests in this process and return the result."""
    tree = os.path.realpath(job["tree"])
    for folder in ("lib", "src", ""):
        if os.path.isdir(os.path.join(tree, folder)):
            sys.path.insert(0, os.path.join(tree, folder))
    signal.signal(signal.SIGALRM, _stop)
    STATE["end"] = time.time() + job.get("budget", 60)
    STATE["seconds"] = job.get("seconds", 5)
    signal.setitimer(signal.ITIMER_REAL, job.get("budget", 60))
    for file, names in job.get("watch", {}).items():
        WATCH[os.path.join(tree, file)] = set(names)
    builtins.__probe_note__ = note
    error = None
    try:
        if os.path.exists(os.path.join(tree, DJANGO_RUNNER)):
            run_django(tree, job["tests"])
        else:
            run_pytest(tree, job["tests"])
    except SystemExit:
        pass
    except BaseException as caught:  # noqa: BLE001
        error = type(caught).__name__
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    return dict(outcome(), error=error)


def main():
    """Keep the real stdout for the result, so nothing the untrusted code prints can reach it."""
    job = json.load(sys.stdin)
    STATE["out"] = os.dup(1)
    null = os.open(os.devnull, os.O_WRONLY)
    if not job.get("debug"):
        os.dup2(null, 1)
        os.dup2(null, 2)
    else:
        os.dup2(2, 1)
    _finish(work(job))


if __name__ == "__main__":
    main()

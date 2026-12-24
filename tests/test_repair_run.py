"""Tests for running the fix checks on projects with their own layout and test tool."""

import builtins
import json
import os
import signal
import subprocess
import sys
import time
import unittest

import pytest

from solaceo_autonomous import repair_checks as checks
from solaceo_autonomous import repair_run as run
from solaceo_autonomous import repair_test_worker as worker

PLAIN = [sys.executable, "-B"]
SOURCE = """class Cart:
    def __init__(self, items):
        self.items = items

    def total(self, discount=0):
        return self._sum() - discount

    def _sum(self):
        return sum(self.items)


def label(name):
    return name.title()
"""
PYTEST_TESTS = """import pytest
from shop.cart import Cart, label


@pytest.fixture
def cart():
    return Cart([3, 4])


class TestCart:
    @pytest.mark.parametrize("discount", [0, 2])
    def test_total(self, cart, discount):
        assert cart.total(discount) == 7 - discount

    def test_big_discount(self, cart):
        assert cart.total(discount=9) == -2


def test_label():
    assert label("red hat") == "Red Hat"
"""
UNITTEST_TESTS = """import unittest
from shop.cart import Cart


class CartTests(unittest.TestCase):
    def test_total(self):
        self.assertEqual(Cart([3, 4]).total(2), 5)

    def test_skipped(self):
        self.skipTest("not here")

    def test_wrong(self):
        self.assertEqual(Cart([1]).total(), 2)
"""
RUNNER = """import sys, unittest
suite = unittest.defaultTestLoader.loadTestsFromNames([a for a in sys.argv[1:] if a.startswith("cart_tests")])
unittest.TextTestRunner(verbosity=0).run(suite)
"""
REPORT = "Cart.total goes below zero when the discount is larger than the sum, for example `Cart([3, 4]).total(9)`"
HEAD = "--- a/src/shop/cart.py\n+++ b/src/shop/cart.py\n@@ -3,5 +3,5 @@\n         self.items = items\n \n" \
       "     def total(self, discount=0):\n-        return self._sum() - discount\n+        return {}\n \n"
FIXES = [HEAD.format(body) for body in (
    "-discount + self._sum()", "max(0, self._sum() - discount)", "max(self._sum() - discount, 0)")]


@pytest.fixture
def shop(tmp_path):
    (tmp_path / "src" / "shop").mkdir(parents=True)
    (tmp_path / "testing").mkdir()
    (tmp_path / "src" / "shop" / "__init__.py").write_text("")
    (tmp_path / "src" / "shop" / "cart.py").write_text(SOURCE)
    (tmp_path / "testing" / "test_basket.py").write_text(PYTEST_TESTS)
    (tmp_path / "testing" / "test_other.py").write_text("def test_nothing():\n    assert 1 + 1 == 2\n")
    return tmp_path


def test_fixes_are_compared_through_the_projects_own_pytest_tests(shop, monkeypatch):
    monkeypatch.setattr(run, "ISOLATE", [])
    result = run.check(shop, REPORT, FIXES, sys.executable)
    assert result["pick"] in (1, 2)
    assert result["probes_see_the_bug"]
    assert result["fixes"][0]["rejected"] == ["changes nothing, though other fixes do"]
    assert not list(shop.rglob("test_zz_probe*"))


def test_plan_uses_tests_that_reach_the_changed_code(shop):
    plan = run.prepare(shop, REPORT, FIXES, PLAIN)
    assert plan.modules == ["shop.cart"]
    assert plan.watch == {"src/shop/cart.py": ["total"]}
    assert plan.tests[0] == "testing/test_basket.py"
    assert "test_total__probe0" in plan.recorders["testing/test_zz_probe_0.py"]
    assert plan.probes[0] == "from shop.cart import Cart\nCart([3, 4]).total(9)"
    seen = run.observe(shop, plan, PLAIN)
    assert seen["notes"]["testing/test_zz_probe_0.py::TestCart::test_big_discount__probe0"][0] == "int:-2"
    assert ["total", "-2"] in seen["calls"]["testing/test_zz_probe_0.py::TestCart::test_big_discount__probe0"]
    assert seen["tests"]["testing/test_basket.py::TestCart::test_total[2]"] == "pass"


def test_project_with_its_own_runner(tmp_path):
    for folder in ("shop", "tests/cart_tests"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "__init__.py").write_text("")
    (tmp_path / "shop" / "cart.py").write_text(SOURCE)
    (tmp_path / "tests" / "runtests.py").write_text(RUNNER)
    (tmp_path / "tests" / "cart_tests" / "test_total.py").write_text(UNITTEST_TESTS)
    job = {"tree": str(tmp_path), "tests": ["tests/cart_tests/test_total.py"], "watch": {"shop/cart.py": ["_sum"]}}
    seen = checks.run_worker(PLAIN, job, worker=checks.TEST_WORKER)
    name = "cart_tests.test_total.CartTests."
    assert seen["tests"] == {name + "test_total": "pass", name + "test_skipped": "skip",
                             name + "test_wrong": "fail:AssertionError"}
    assert seen["calls"][name + "test_total"] == [["_sum", "7"]]


def test_slow_tests_and_spent_budgets_do_not_lose_the_other_results(shop):
    (shop / "testing" / "test_slow.py").write_text(
        "def test_a():\n    pass\n\ndef test_b():\n    while True: pass\n\ndef test_c():\n    pass\n")
    job = {"tree": str(shop), "tests": ["testing/test_slow.py"], "seconds": 0.3, "budget": 20}
    seen = checks.run_worker(PLAIN, job, worker=checks.TEST_WORKER)["tests"]
    assert [seen[f"testing/test_slow.py::test_{x}"] for x in "abc"] == ["pass", "timeout", "pass"]
    seen = checks.run_worker(PLAIN, {**job, "seconds": 60, "budget": 1.5}, worker=checks.TEST_WORKER)["tests"]
    assert "testing/test_slow.py::test_c" not in seen
    (shop / "testing" / "test_slow.py").write_text(
        "def test_a():\n    pass\n\ndef test_b():\n    while True:\n        try:\n            while True: pass\n"
        "        except BaseException: pass\n")
    seen = checks.run_worker(PLAIN, {**job, "budget": 1.5}, timeout=20, worker=checks.TEST_WORKER)["tests"]
    assert seen["testing/test_slow.py::test_a"] == "pass"


def test_checks_become_notes_and_keep_what_must_raise():
    source = ("class TestIt:\n    def test_one(self):\n        with raises(ValueError):\n            parse(1)\n"
              "        self.assertEqual(parse('a'), 'b')\n        self.assertRaises(ValueError, parse, 3)\n"
              "        assert 'x' in parse(4)\n\ndef test_far():\n    assert other() == 1\n")
    made = checks.recording_tests(source, "parse('zebra') is wrong", set(), 1, 30)
    assert "def test_one__probe0(self):" in made and "test_far" not in made
    assert "__probe_note__(lambda: parse('a'))" in made
    assert "self.assertRaises(ValueError, parse, 3)" in made
    assert "__probe_note__(lambda: 'x' in parse(4))" in made
    assert "parse('zebra')" in made
    assert checks.recording_tests(source, "nothing shared", set(), 3, 3) == ""


def test_changed_functions_are_found_when_line_numbers_have_moved():
    moved = "\n\n\n" + SOURCE
    assert checks.changed_functions(FIXES[1], {"src/shop/cart.py": moved}) == {"src/shop/cart.py": {"total"}}
    assert checks.changed_functions(FIXES[1], {"elsewhere.py": moved}) == {}


def test_left_out_imports_are_filled_in_from_the_tests():
    known = checks.known_imports(["import numpy as np\nfrom shop.cart import Cart, label\n", "import numpy as np\n"])
    assert checks.add_imports("x = np.ones(2)\nCart(x)", known).startswith(
        "from shop.cart import Cart\nimport numpy as np\n")
    assert checks.add_imports("import numpy as np\nnp.ones(2)", known) == "import numpy as np\nnp.ones(2)"


def test_one_visible_oddity_does_not_reject_the_fixes_that_agree():
    before = {"probes": [["a"]], "tests": {}}
    odd = {"probes": [["b"]], "tests": {}}
    best, verdicts = checks.choose(before, [odd, before, before], ["+x = 1", "+y = 2", "+y = 2 + z"])
    assert best in (1, 2) and not verdicts[1].reasons


def test_fixes_that_behave_alike_are_told_apart_by_shared_edits():
    same = {"probes": [["a"]], "tests": {}}
    fixes = ["+while broken(): pass", "+return max(low, value)", "+return max(value, low)"]
    assert checks.choose(same, [same] * 3, fixes)[0] in (1, 2)


def test_returned_values_are_described_without_running_their_code():
    class Loud:
        def __repr__(self):
            raise RuntimeError

    assert worker.plain([1, Loud(), {"a": (None,)}]) == "list[1, Loud, dict{'a': tuple}]"
    assert worker.plain({3, 1}) == "set['1', '3']"


def test_command_line_reports_the_pick(shop, tmp_path_factory):
    if subprocess.run(["unshare", "-rn", "true"], capture_output=True, check=False).returncode:
        pytest.skip("no user namespaces here")
    work = tmp_path_factory.mktemp("fixes")
    (work / "bug.txt").write_text(REPORT)
    for number, fix in enumerate(FIXES):
        (work / f"{number}.diff").write_text(fix)
    done = subprocess.run([sys.executable, "scripts/check_fixes.py", "--tree", str(shop), "--python", sys.executable,
                           "--report", str(work / "bug.txt"), *(str(work / f"{n}.diff") for n in range(3))],
                          capture_output=True, text=True, check=True)
    assert json.loads(done.stdout)["pick"] in (1, 2)


@pytest.fixture
def in_process(monkeypatch):
    """Let the worker run inside this process, and put back everything it changes."""
    monkeypatch.setattr(sys, "path", [*sys.path])
    monkeypatch.setattr(sys, "argv", [*sys.argv])
    monkeypatch.chdir(".")
    for store in ("RESULTS", "NOTES", "CALLS", "WATCH"):
        monkeypatch.setattr(worker, store, {})
    monkeypatch.setattr(worker, "STATE", {**worker.STATE})
    for method in ("addSuccess", "addFailure", "addError", "addSkip", "addExpectedFailure", "startTest", "stopTest"):
        monkeypatch.setattr(unittest.TextTestResult, method, getattr(unittest.TextTestResult, method))
    monkeypatch.setattr(builtins, "__probe_note__", None, raising=False)
    before, handler, profile = set(sys.modules), signal.getsignal(signal.SIGALRM), sys.getprofile()
    yield worker
    signal.setitimer(signal.ITIMER_REAL, 0)
    signal.signal(signal.SIGALRM, handler)
    sys.setprofile(profile)
    for name in set(sys.modules) - before:
        if name.split(".")[0] in ("shop", "cart_tests", "test_basket", "test_zz_probe_0", "test_loop"):
            del sys.modules[name]


def test_worker_runs_pytest_files_in_this_process(shop, in_process):
    recorder = checks.recording_tests(PYTEST_TESTS, REPORT, {"total"}, 3, 2)
    (shop / "testing" / "test_zz_probe_0.py").write_text(recorder)
    (shop / "testing" / "test_loop.py").write_text(
        "import pytest\n\ndef test_loop():\n    while True: pass\n\ndef test_bad():\n    assert 0\n\n"
        "def test_skip():\n    pytest.skip('no')\n")
    seen = worker.work({"tree": str(shop), "seconds": 0.3, "watch": {"src/shop/cart.py": ["total"]}, "tests": [
        "testing/test_zz_probe_0.py", "testing/test_loop.py"]})
    assert seen["error"] is None
    assert [seen["tests"][f"testing/test_loop.py::test_{x}"] for x in ("loop", "bad", "skip")] == [
        "timeout", "fail:AssertionError", "skip"]
    name = "testing/test_zz_probe_0.py::TestCart::test_big_discount__probe0"
    assert seen["notes"][name] == ["int:-2", "int:-2", "pass"] and seen["calls"][name] == [["total", "-2"]]


def test_worker_runs_a_projects_own_runner_in_this_process(tmp_path, in_process):
    for folder in ("shop", "tests/cart_tests"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "__init__.py").write_text("")
    (tmp_path / "shop" / "cart.py").write_text(SOURCE)
    (tmp_path / "tests" / "runtests.py").write_text(RUNNER + "raise SystemExit(1)\n")
    (tmp_path / "tests" / "cart_tests" / "test_total.py").write_text(UNITTEST_TESTS)
    seen = worker.work({"tree": str(tmp_path), "tests": ["tests/cart_tests/test_total.py"]})
    assert sorted(seen["tests"].values()) == ["fail:AssertionError", "pass", "skip"]
    (tmp_path / "tests" / "runtests.py").write_text("raise ValueError\n")
    assert worker.work({"tree": str(tmp_path), "tests": []})["error"] == "ValueError"


def test_worker_clock(in_process):
    worker.STATE["end"] = time.time() - 1
    with pytest.raises(worker.BudgetSpent):
        worker._begin("late")
    with pytest.raises(worker.BudgetSpent):
        worker._stop(None, None)
    worker.STATE["end"] = time.time() + 60
    with pytest.raises(worker.OutOfTime):
        worker._stop(None, None)


def test_worker_leaves_with_what_it_has_when_a_run_will_not_stop(in_process, monkeypatch, tmp_path):
    def leave(code):
        raise SystemExit(code)

    monkeypatch.setattr(worker.os, "_exit", leave)
    with (tmp_path / "out").open("wb") as out:
        worker.STATE.update(out=os.dup(out.fileno()), end=time.time() - 60)
    worker.RESULTS["a"] = "pass"
    with pytest.raises(SystemExit):
        worker._stop(None, None)
    assert json.loads((tmp_path / "out").read_text())["tests"] == {"a": "pass"}


def test_shown_values_have_no_addresses_or_temporary_names(in_process):
    class Box:
        def __init__(self):
            self.size = 3

    assert worker.show(Box()) == "Box:[('size', 3)]"
    assert worker.show("at 0x7f12 in /tmp/abc/d id_123") == "str:at 0x in /tmp id_N"
    worker.STATE["test"] = "t"
    worker.note(lambda: 1 / 0)
    worker.note(lambda: "fine")
    assert worker.NOTES == {"t": ["raise:ZeroDivisionError", "str:fine"]}

"""Tests for choosing between fixes and finding bugs without a model."""

import json
import subprocess
import sys

import pytest

from solaceo_autonomous import repair_checks as checks
from solaceo_autonomous import repair_locate as locate
from solaceo_autonomous import repair_probe_worker as worker

REPORT = """clamp ignores the lower limit
```python
>>> from shop.maths import clamp
>>> clamp(-4, 0, 9)
-4
```
"""
SOURCE = "def clamp(value, low, high):\n    return min(value, high)\n\n\ndef double(value):\n    return value * 2\n"
TESTS = "from shop.maths import clamp, double\n\n\ndef test_clamp():\n    assert clamp(12, 0, 9) == 9\n" \
        "    assert clamp(-1, 0, 9) == -1\n\n\ndef test_double():\n    assert double(4) == 8\n"


@pytest.fixture
def shop(tmp_path):
    (tmp_path / "shop" / "tests").mkdir(parents=True)
    for folder in ("shop", "shop/tests"):
        (tmp_path / folder / "__init__.py").write_text("")
    (tmp_path / "shop" / "maths.py").write_text(SOURCE)
    (tmp_path / "shop" / "tests" / "test_maths.py").write_text(TESTS)
    return tmp_path


def run(tree, source, programs, **more):
    (tree / "shop" / "maths.py").write_text(source)
    job = {"tree": str(tree), "modules": ["shop.maths"], "probes": programs,
           "tests": ["shop/tests/test_maths.py"], "seconds": 1, **more}
    return checks.run_worker([sys.executable, "-B"], job)


def test_example_programs_are_read_from_prompts_fences_and_inline_code():
    assert checks.extract_programs(REPORT) == ["from shop.maths import clamp\nclamp(-4, 0, 9)"]
    assert checks.extract_programs("In [1]: f(2)\nOut[1]: 3") == ["f(2)"]
    assert checks.extract_programs("`f(1)` differs from `g`") == ["f(1)"]
    assert checks.extract_programs("```\nx = f(2)\nnot python here\nx + 1\n```") == ["x = f(2)\nx + 1"]
    assert checks.extract_programs("nothing to run") == []


def test_existing_assertions_become_programs_without_their_expected_value():
    programs = checks.programs_from_tests(TESTS, "clamp is wrong", 5)
    assert len(programs) == 2
    assert programs[0].endswith("clamp(12, 0, 9)")
    assert not any("==" in program for program in programs)


def test_variations_differ_from_the_example_and_are_repeatable():
    made = checks.vary("f(2, 'a') + True", {"f": ["g"]}, 50)
    assert "g(2, 'a') + True" in made and "f(3, 'a') + True" in made and "f(2, '') + True" in made
    assert "f(2, 'a') + True" not in made
    assert made == checks.vary("f(2, 'a') + True", {"f": ["g"]}, 50)
    assert len(checks.vary("f(2, 3)", {}, 2)) == 2


def test_right_fix_wins_although_it_breaks_a_test_that_had_the_bug_in_it(shop):
    programs = checks.extract_programs(REPORT)
    programs += checks.programs_from_tests(TESTS, REPORT, 5)
    programs += [v for program in list(programs) for v in checks.vary(program, {}, 20)]
    right = SOURCE.replace("min(value, high)", "max(low, min(value, high))")
    same = SOURCE.replace("min(value, high)", "min(high, max(value, low))")
    fixes = [
        SOURCE.replace("min(value, high)", "min(high, value)"),
        SOURCE.replace("min(value, high)", "max(low, value)"),
        right,
        same,
        SOURCE + "import missing_module\n",
    ]
    before = run(shop, SOURCE, programs)
    results = [run(shop, fix, programs) for fix in fixes]
    best, verdicts = checks.choose(before, results, fixes)
    assert best == 2
    assert verdicts[2].visible and "test_clamp" in str(checks.broken_tests(before, results[2]))
    assert verdicts[0].reasons == ["changes nothing, though another fix does"]
    assert verdicts[4].reasons == ["the code does not load"]


def test_probes_that_cannot_see_the_bug_reject_nothing(shop):
    before = run(shop, SOURCE, ["double(3)"])
    assert checks.choose(before, [before, before], ["a", "b"])[0] == 0
    assert not checks.choose(before, [before, before], ["a", "b"])[1][0].visible


def test_worker_survives_endless_loops_bad_names_and_dead_workers(shop):
    result = run(shop, SOURCE, ["while True: pass", "nowhere(1)", "print(double(2))", "x + 1"], tests=[],
                 setup="Symbol = str")
    assert result["probes"] == [["timeout"], ["raise:NameError"], ["out:str:4\n"], ["raise:TypeError"]]
    assert checks.run_worker(["false"], {}) == {"broken": "worker"}


def test_worker_lists_siblings_and_traces_calls(shop):
    job = {"tree": str(shop), "setup": "from shop.maths import *", "names": ["clamp"], "trace": ["double(1)"]}
    result = checks.run_worker([sys.executable, "-B"], job)
    assert result["siblings"] == {"clamp": ["double"]}
    assert result["trace"] == [["shop/maths.py:double"]]


def test_bug_is_found_from_words_and_from_what_the_example_runs(shop):
    (shop / "shop" / "words.py").write_text("class Text:\n    def limit(self, lower):\n        return lower\n")
    found = locate.places(shop, "shop")
    assert {(p.file, p.owner, p.name) for p in found} >= {("shop/words.py", "Text", "limit"),
                                                         ("shop/maths.py", "", "clamp")}
    assert locate.rank(found, "clamp ignores the limit")[0][1].name == "clamp"
    ranked = locate.rank(found, "wrong answer", ["shop/maths.py:clamp", "shop/maths.py:double"],
                         [["shop/maths.py:double"]] * 5)
    assert ranked[0][1].name == "clamp"
    assert locate.rank_files(ranked)[0] == "shop/maths.py"


def test_worker_job_in_this_process(shop, monkeypatch):
    monkeypatch.setattr(sys, "path", [*sys.path])
    before = set(sys.modules)
    (shop / "shop" / "tests" / "test_more.py").write_text(
        "def test_bad():\n    assert False\n\ndef test_slow():\n    while True: pass\n\nhelper = 1\n")
    (shop / "shop" / "tests" / "test_gone.py").write_text("import missing_module\n")
    job = {"tree": str(shop), "setup": "from shop.maths import clamp\nSymbol = str", "names": ["clamp", "len", "nope"],
           "modules": ["shop.maths"], "trace": ["double(1)"], "seconds": 0.2, "test_seconds": 0.2,
           "probes": ["double(x)", "nowhere(1)", "y = 2\nprint(y)\ny", "while True: pass", "import math", "1/0"],
           "tests": [f"shop/tests/test_{name}.py" for name in ("maths", "more", "gone")]}
    try:
        result = worker.work(job)
        late = worker.work({**job, "probe_budget": -1, "test_budget": -1})
        broken = worker.work({"tree": str(shop), "modules": ["shop.absent"]})
    finally:
        for name in set(sys.modules) - before:
            del sys.modules[name]
    assert result["siblings"] == {"clamp": []}  # double is not in reach of the set-up
    assert result["trace"] == [["shop/maths.py:double"]]
    assert result["probes"] == [["str:xx"], ["raise:NameError"], [None, "out:str:2\n", "int:2"], ["timeout"], [None],
                                ["raise:ZeroDivisionError"]]
    assert result["tests"] == {
        "shop/tests/test_maths.py::test_clamp": "pass", "shop/tests/test_maths.py::test_double": "pass",
        "shop/tests/test_more.py::test_bad": "fail:AssertionError", "shop/tests/test_more.py::test_slow": "timeout",
        "shop/tests/test_gone.py::import": "fail:ModuleNotFoundError"}
    assert set(late["probes"]) == {None} and "shop/tests/test_more.py::test_bad" not in late["tests"]
    assert broken["broken"] == "ModuleNotFoundError"


def test_command_line_picks_the_right_fix(shop, tmp_path_factory):
    if subprocess.run(["unshare", "-rn", "true"], capture_output=True, check=False).returncode:
        pytest.skip("no user namespaces here")
    work = tmp_path_factory.mktemp("fixes")
    (work / "bug.txt").write_text(REPORT)
    head = "--- a/shop/maths.py\n+++ b/shop/maths.py\n@@ -1,2 +1,2 @@\n def clamp(value, low, high):\n" \
           "-    return min(value, high)\n+    return "
    for name, body in {"wrong": "max(value, low)", "right": "max(low, min(value, high))",
                       "also": "min(high, max(low, value))"}.items():
        (work / f"{name}.diff").write_text(head + body + "\n")
    command = [sys.executable, "scripts/check_fixes.py", "--tree", str(shop), "--python", sys.executable,
               "--report", str(work / "bug.txt")]
    done = subprocess.run([*command, *(str(work / f"{n}.diff") for n in ("wrong", "right", "also"))],
                          capture_output=True, text=True, check=True)
    assert json.loads(done.stdout)["pick"] == 1
    assert json.loads(done.stdout)["probes_see_the_bug"]
    listed = subprocess.run([*command, "--find", "shop"], capture_output=True, text=True, check=True)
    assert listed.stdout.startswith("shop/maths.py")

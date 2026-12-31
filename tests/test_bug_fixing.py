"""The bug-fixing track on a tiny real project: real git, real pytest, in a folder instead of a container."""
from __future__ import annotations

import ast
import io
import json
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path
from textwrap import dedent
from typing import Any

import pytest

from solaceo_autonomous import bug_fixing, repair_bench
from solaceo_autonomous.joined_agent import JoinedAgent, Result
from solaceo_autonomous.journal import Journal
from solaceo_autonomous.permissions import sandbox_gate
from solaceo_autonomous.repair_ideas import Error, ideas, other_conditions
from solaceo_autonomous.tool_reliability import ToolRunner

SHELF = '''
class Box:
    def __init__(self):
        self.label = "none"


class OpenBox(Box):
    def __init__(self):
        self.lid = None


def number(text):
    value = None
    if text:
        value = int(text)
    if value is None:
        return ""
    return value


def first(rows):
    for row in rows:
        value = number(row)
        if value:
            return value


def biggest(items):
    return sorted(items)[-1]
'''
TESTS = '''
from shelf import Box, biggest, first


def test_first():
    assert [first(["1"]), first(["22"]), first(["-3", "4"]), first(["7"])] == [1, 22, -3, 7]


def test_rest():
    assert biggest([1, 3]) == 3 and Box().label == "none"
'''


class Project:
    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.folder, self.root, self.told = folder, folder / "project", []
        monkeypatch.setattr(bug_fixing, "BENCH", str(folder / "work"))
        monkeypatch.setattr(repair_bench, "HERE", folder / "work")
        monkeypatch.syspath_prepend(str(Path(repair_bench.__file__).parent))  # where the bench finds repair_ideas
        (self.root / "shelf").mkdir(parents=True)
        (self.root / "tests").mkdir()
        (self.root / "shelf/__init__.py").write_text(SHELF)
        (self.root / "tests/test_shelf.py").write_text(TESTS)
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-qm", "start")
        subprocess.run(["git", "clone", "-q", "--bare", str(self.root), str(folder / "remote.git")], check=True, capture_output=True)
        self.git("remote", "add", "origin", str(folder / "remote.git"))

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=self.root, check=True, capture_output=True,
                              text=True).stdout

    def shell(self, command: str) -> tuple[int, str]:
        if command.startswith("python "):  # the bench itself runs here, so that a debugger and coverage can see it
            with pytest.MonkeyPatch.context() as patch, redirect_stdout(io.StringIO()) as out:
                patch.setattr("sys.argv", command.split()[1:])
                repair_bench.main()
            return 0, out.getvalue()[-20_000:]  # a real one cuts long answers off
        return self.outside(command)

    def outside(self, command: str) -> tuple[int, str]:
        got = subprocess.run(["bash", "-c", command], capture_output=True, text=True, check=False)
        return got.returncode, got.stdout + got.stderr

    def run(self, report: str, fresh: bool = True) -> Result:
        if fresh:
            bug_fixing.set_up(self.shell, str(self.root), report)

        def send(text: str) -> dict[str, Any]:
            self.told.append(text)
            return {"ok": True}

        tools = bug_fixing.tools(self.shell, str(self.root), send, lambda: list(self.told))
        gate = sandbox_gate(self.folder / f"approvals-{fresh}.jsonl", tools)
        with Journal(self.folder / "journal.jsonl") as journal:
            agent = JoinedAgent(ToolRunner(tools, sleep=lambda s: None, seed=1, gate=gate, journal=journal), bug_fixing.site(str(self.root)),
                                bug_fixing.actions, self.folder / "memory.jsonl")
            return agent.run(bug_fixing.request(report, "The fix is ready."))


@pytest.fixture
def project(tmp_path, monkeypatch):
    return Project(tmp_path, monkeypatch)


MISSING = "OpenBox has no label.\n\n    AttributeError: 'OpenBox' object has no attribute 'label'\n"


def test_a_bug_is_reproduced_fixed_checked_and_saved_once_but_not_published(project):
    before = project.git("ls-remote", "origin")
    out = project.run(MISSING)
    assert out.status == "done", out
    assert [s[0] for s in out.steps] == ["reproduce_bug", "find_fix", "apply_fix", "check_fix", "save_fix"]
    assert 'self.label = "none"' in project.git("show", "HEAD") and project.told == ["The fix is ready."]
    assert project.git("ls-remote", "origin") == before and project.git("rev-list", "--count", "HEAD") == "2\n"
    assert project.run(MISSING, fresh=False).status == "done"
    assert project.git("rev-list", "--count", "HEAD") == "2\n" and project.told == ["The fix is ready."]


def test_a_change_that_only_silences_the_error_is_not_enough(project):
    """Keeping None for "x" stops the crash, but then ``first`` gives nothing back, which it never does in the tests."""
    out = project.run('Text crashes:\n\n```python\nshelf.first(["x"])\n```\n\nValueError: invalid literal')
    fix = json.loads((project.folder / "work/fix.json").read_text())
    assert out.status == "done" and fix["worked"][0]["gives_nothing"] and "value is not None" in fix["diff"]


@pytest.mark.parametrize(("report", "why"), [
    ("It is slow on big shelves.", "no program I can run"),
    ("```\nshelf.first(['5'])\n```\ngives a ValueError", "no error"),
    ("```\nshelf.biggest(None)\n```\nTraceback (most recent call last):\nTypeError: a\n\nand also\n\nTraceback (most recent call last):\nValueError: b\n",
     "2 different errors"),
    ("```\nassert shelf.biggest([2, 9]) == 2\n```\nAssertionError", "no idea of mine holds"),
])
def test_it_asks_and_changes_nothing_when_it_cannot(project, report, why):
    out = project.run(report)
    assert out.status == "ask" and why in " ".join(out.trace), out
    assert project.git("status", "--porcelain") == "" and project.git("rev-list", "--count", "HEAD") == "1\n" and not project.told


def test_a_fix_that_breaks_a_far_away_test_is_not_called_done(project):
    """The three nearest files say nothing about it, so only the run of all tests can."""
    for n in range(3):
        (project.root / f"tests/test_shelf_{n}.py").write_text(TESTS + "    # shelf OpenBox __init__\n" * 5)
    (project.root / "tests/test_other.py").write_text("from importlib import import_module\n\n\ndef test_other():\n"
                                                      "    assert list(vars(import_module('she' + 'lf').OpenBox())) == ['lid']\n")
    project.git("add", "-A")
    project.git("commit", "-qm", "more tests")
    out = project.run(MISSING)
    assert out.status == "ask" and "1 other tests fail" in " ".join(out.trace), out
    assert not project.told and project.git("log", "-1", "--format=%s") == "more tests\n"


def test_somebody_elses_change_is_noticed(project):
    bug_fixing.set_up(project.shell, str(project.root), MISSING)
    (project.root / "shelf/__init__.py").write_text(SHELF + "\nX = 1\n")
    work = project.folder / "work"
    facts = json.loads(project.outside(f"python {work}/repair_bench.py state {project.root}")[1])["facts"]
    assert [f[:2] for f in facts] == [["changed", "project"]]
    (work / "fix.json").write_text('{"diff": "x"}')
    assert "other changes" in project.outside(f"python {work}/repair_bench.py apply {project.root}")[1]


def fixes(source: str, line: int, kind: str, message: str = "") -> list[str]:
    return [i.source for i in ideas(Error(kind, message, (("a.py", line),)), {"a.py": dedent(source)})]


@pytest.mark.parametrize(("source", "line", "kind", "message", "expected"), [
    ("def f(a):\n    b = a[0]\n    c = b + 1\n", 2, "IndexError", "", "    if a:\n        b = a[0]\n        c = b + 1\n"),
    ("def f(a):\n    for x in a:\n        y = x[0]\n", 3, "IndexError", "", "        if not x:\n            continue\n"),
    ("def f(a):\n    return a.b\n", 2, "AttributeError", "'NoneType' object has no attribute 'b'", "    if a is None:\n        return None\n"),
    ("def f(a):\n    if a.b:\n        pass\n", 2, "AttributeError", "'NoneType' object has no attribute 'b'", "if a is not None and (a.b):"),
    ("def f(a):\n    return a['é'] + a['k']\n", 2, "KeyError", "'k'", "a['é'] + a.get('k')"),
    ("def f(a):\n    return g(a, k=1, j=2)\n", 2, "TypeError", "g() got an unexpected keyword argument 'k'", "g(a, j=2)"),
    ("def f(a):\n    return 'x' + a\n", 2, "TypeError", 'can only concatenate str (not "int") to str', "'x' + str(a)"),
    ("def f(a):\n    if a > 1:\n        g(a)\n", 3, "ValueError", "", "if a >= 1:"),
    ("def f(a):\n    g(a)\n", 2, "ValueError", "", "    try:\n        g(a)\n    except ValueError:\n        pass\n"),
])
def test_ideas(source, line, kind, message, expected):
    assert any(expected in s for s in fixes(source, line, kind, message))


def test_other_conditions_and_broken_files():
    assert any("if a is not None:" in i.source for i in other_conditions("a.py", 3, "def f(a):\n    if a:\n        return a\n"))
    assert other_conditions("a.py", 1, "x = 1\n") == [] and ideas(Error("X", "", ()), {"a.py": "def"}) == []


def test_errors_that_led_to_each_other_are_one_problem():
    chain = "Traceback (most recent call last):\nKeyError: 1\n\nDuring handling of the above exception, another\n\nTraceback (most recent call last):\nValueError: b\n"
    assert repair_bench._reported(chain) == {"ValueError b"}


def test_publishing_works_when_a_person_does_it_and_the_state_shows_it(project):
    project.run(MISSING)
    command = f"python {project.folder}/work/repair_bench.py"
    assert '"ok": true' in project.shell(f"{command} publish {project.root}")[1]
    assert ["published", "fix"] in json.loads(project.shell(f"{command} state {project.root}")[1])["facts"]


def test_a_project_loaded_from_elsewhere_is_not_a_trial(project):
    with repair_bench.Lab(project.root) as lab:
        lab.names.add("json")
        assert lab.example("import json")["kind"] == "NotIsolated" and lab.example("import os; os._exit(3)")["kind"] == "Crash"


def test_a_project_that_python_loads_at_every_start_is_still_tried_in_the_copy(project, tmp_path, monkeypatch):
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(tmp_path / "env")], check=True)
    site = next((tmp_path / "env").glob("lib/python*/site-packages"))
    (site / "all.pth").write_text("\n".join(p for p in sys.path if p.endswith("site-packages")) + f"\nimport sys; sys.path.insert(0, {str(project.root)!r}); import shelf; sys.path.pop(0)\n")
    monkeypatch.setattr(repair_bench, "PYTHON", str(tmp_path / "env/bin/python"))
    with repair_bench.Lab(project.root) as lab:
        (lab.root / "shelf/__init__.py").write_text("raise RuntimeError('the copy')")
        assert lab.example("import shelf")["message"] == "the copy"
        assert "PASSED" not in lab.tests(["tests/test_shelf.py"]).values()


def test_a_shell_without_a_usable_answer():
    for code, error in ((124, TimeoutError), (1, RuntimeError)):
        with pytest.raises(error):
            bug_fixing._bench(lambda command, code=code: (code, ""), "state", "/p")
    with pytest.raises(RuntimeError, match="could not be prepared"):
        bug_fixing.set_up(lambda command: (1, "no"), "/p", "")


def test_a_project_with_an_old_python_is_worked_on_with_a_newer_one(tmp_path: Path) -> None:
    ast.parse(bug_fixing.LAUNCHER, feature_version=(3, 5))
    old, new = tmp_path / "old", tmp_path / "bin"
    new.mkdir()
    (new / "python3.12").symlink_to(sys.executable)
    (tmp_path / "repair_bench.py").write_text(bug_fixing.LAUNCHER.replace("sys.version_info >= (3, 9)", "False"))
    (tmp_path / "bench_itself.py").write_text("import json, os, sys\nprint(json.dumps([sys.executable, os.environ['REPAIR_PYTHON'], sys.argv[1:]]))")
    old.symlink_to(sys.executable)
    got = subprocess.run([str(old), str(tmp_path / "repair_bench.py"), "state", "/project"], env={"PATH": str(new)}, capture_output=True, text=True, check=False)
    ran, project, args = json.loads(got.stdout)
    assert ran == str(new / "python3.12") and project == str(old) and args == ["state", "/project"]


def test_the_error_that_the_report_names_needs_no_assert(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(repair_bench, "HERE", tmp_path)
    (tmp_path / "job.json").write_text(json.dumps({"report": "`AssertionError: Past end?` on a class with no args"}))
    program, end = "from shop import fix\nfix('x')", {"kind": "AssertionError", "message": "Past end?", "frames": [["shop.py", 3]]}
    assert repair_bench._shows_a_bug(end, program, {"shop"}) == ""
    assert "no assert" in repair_bench._shows_a_bug({**end, "frames": []}, program, {"shop"})
    assert "no assert" in repair_bench._shows_a_bug({**end, "kind": "KeyError"}, program, {"shop"})


def test_a_fix_that_was_copied_with_a_slip_still_goes_in(tmp_path: Path) -> None:
    code = ("def closing(tokens):\n    stack = []\n    for i, token in enumerate(tokens):\n        if token == '(':\n            stack.append(i)\n        elif token == ')' and stack:\n"
            "            stack.pop()\n    else:\n        raise AssertionError('Past end?')\n    return stack\n")
    slip = code.replace("if token == '(':", "if token == '(")
    fixed = code.replace("raise AssertionError('Past end?')", "return None")
    file = tmp_path / "find.py"

    def put(old: str, new: str) -> str:
        file.write_text(f"import os\n\n{code}\n\ndef other():\n    return 1\n")
        return repair_bench._edit(tmp_path, [{"file": "find.py", "old": old, "new": new}])

    for old, new in ((slip, fixed.replace("'(':", "'(")), (code, fixed.replace("'(':", "'("))):  # both copied wrong, or only the new one
        assert put(old, new) == ""
        assert file.read_text() == f"import os\n\n{fixed}\n\ndef other():\n    return 1\n"
    assert "not valid Python" in put(code, fixed.replace("return stack", "return (((")), "nothing in the file is like it"
    assert "stands 0 times" in put("def closing(tokens):\n    something = else_\n    entirely = different\n    lines = here\n", "x = 1")
    file.write_text(code + "\n\n" + code)
    assert "stands 0 times" in repair_bench._edit(tmp_path, [{"file": "find.py", "old": slip, "new": fixed}]), "two places it could be"


def test_a_warning_after_the_answer_does_not_hide_it() -> None:
    assert bug_fixing._bench(lambda c: (0, '{"ok": true}\n<unknown>:52: SyntaxWarning: invalid escape sequence\n'), "context", "/p") == {"ok": True}
    with pytest.raises(RuntimeError, match="gave no answer"):
        bug_fixing._bench(lambda c: (0, "7\nnothing"), "context", "/p")
    with pytest.raises(TimeoutError):
        bug_fixing._bench(lambda c: (124, ""), "context", "/p")


def test_a_program_that_exits_when_the_bug_shows_is_taken_at_its_error() -> None:
    program = "try:\n    work()\nexcept KeyError:\n    print('it broke')\n    sys.exit(1)"
    assert "raise" in repair_bench._uncovered(program) and "exit" not in repair_bench._uncovered(program)
    for fine in (program.replace("exit(1)", "exit(0)"), program.replace("    sys.exit(1)", "    pass")):
        assert "raise" not in repair_bench._uncovered(fine)


def test_tests_named_after_a_whole_path_are_the_same_in_every_copy(project: Project) -> None:
    (project.root / "tests/test_paths.py").write_text("import os, pytest\n@pytest.mark.parametrize('path', [os.path.abspath('shelf')])\ndef test_path(path):\n    assert path\n")
    project.git("add", "-A")
    project.git("commit", "-qm", "paths")
    project.run("nothing to see")
    with repair_bench.Lab(project.root) as one, repair_bench.Lab(project.root) as two:
        assert one.root != two.root
        assert one.tests(["tests/test_paths.py"]) == two.tests(["tests/test_paths.py"]) == {"tests/test_paths.py::test_path[./shelf]": "PASSED"}


def test_a_fix_may_add_a_file_and_the_old_code_is_without_it(project: Project) -> None:
    project.run("nothing to see")
    edits = [{"file": "shelf/extra.py", "old": "", "new": "def more():\n    return 2"}, {"file": "shelf/__init__.py", "old": "", "new": "x = 1"}]
    with repair_bench.Lab(project.root) as lab:
        assert "The whole file is" in repair_bench._edit(lab.root, edits) or "stands 0 times" in repair_bench._edit(lab.root, edits)
        assert "tests may not" in repair_bench._edit(lab.root, [{"file": "tests/test_more.py", "old": "", "new": "x = 1"}])
        assert "no file" in repair_bench._edit(lab.root, [{"file": "../out.py", "old": "", "new": "x = 1"}])
        assert "not valid" in repair_bench._edit(lab.root, [{"file": "shelf/bad.py", "old": "", "new": "def"}])
    program = "from shelf.extra import more\nassert more() == 2"
    work = Path(bug_fixing.BENCH)
    (work / "reproduced.json").write_text(json.dumps({"ok": True, "program": program, "error": {"kind": "ModuleNotFoundError", "message": "No module named 'shelf.extra'", "frames": []}}))
    (work / "proposal.json").write_text(json.dumps({"edits": edits[:1], "words": "add it"}))
    assert repair_bench.try_edits(project.root)["ok"]
    assert repair_bench.apply(project.root)["ok"]
    assert (project.root / "shelf/extra.py").read_text() == "def more():\n    return 2\n"
    assert ["applied", "fix"] in repair_bench.state(project.root)["facts"]
    with repair_bench.Lab(project.root) as old:
        repair_bench._as_it_was(old.root)
        assert not (old.root / "shelf/extra.py").exists()
        assert not repair_bench.change(old.root)
    assert repair_bench.save(project.root)["ok"]
    assert "shelf/extra.py" in project.git("ls-files") and not project.git("status", "--porcelain")

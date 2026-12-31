"""Bug fixing with a scripted model, on the tiny real project of test_bug_fixing."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from test_bug_fixing import Project

from solaceo_autonomous import bug_fixing, helped_fixing, repair_bench
from solaceo_autonomous.joined_agent import JoinedAgent, Result
from solaceo_autonomous.journal import Journal
from solaceo_autonomous.model_help import Helper
from solaceo_autonomous.permissions import sandbox_gate
from solaceo_autonomous.tool_reliability import ToolRunner

REPORT = "`number` in the shelf module should ignore spaces inside a number: \"1 2\" is 12, and \"3 4 5\" is 345. Now it ends with a ValueError."
SHOWS = "from shelf import number\nassert number('1 2') == 12"
OTHER = "from shelf import number\nassert number('3 4 5') == 345"
RIGHT = [{"file": "shelf/__init__.py", "old": "        value = int(text)", "new": "        value = int(text.replace(' ', ''))"}]
NARROW = [{"file": "shelf/__init__.py", "old": "        value = int(text)", "new": "        value = 12 if text == '1 2' else int(text)"}]
BREAKS = [{"file": "shelf/__init__.py", "old": "        value = int(text)", "new": "        value = 12"}]


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Project:
    return Project(tmp_path, monkeypatch)


def run(project: Project, programs: list[Any], edits: list[Any], against: str = "", shell: Any = None) -> tuple[Result, list[str]]:
    prompts: list[str] = []

    def door(kind: str, prompt: str, schema: Any, tokens: int) -> dict[str, str]:
        if "everything_met" in schema["properties"]:
            assert "value = " in prompt  # it sees the change itself
            return {"text": json.dumps({"complete_job_shows": "", "sentences": [], "wrong_or_missing": against, "everything_met": not against})}
        prompts.append(prompt)
        left = programs if "program" in schema["properties"] else edits
        if not left:
            return {"error": "503 overloaded"}
        said = left.pop(0)
        return {"text": json.dumps({"expected": "", "program": said} if isinstance(said, str) else {"cause": "spaces", "edits": said})}

    root = str(project.root)
    if not (Path(bug_fixing.BENCH) / "start").exists():
        bug_fixing.set_up(project.shell, root, REPORT)
    tools = helped_fixing.tools(shell or project.shell, root, REPORT, lambda text: {"ok": True}, list, Helper(door))
    with Journal(project.folder / "journal.jsonl") as journal:
        agent = JoinedAgent(ToolRunner(tools, max_attempts=1, gate=sandbox_gate(project.folder / "a.jsonl", tools), journal=journal), bug_fixing.site(root),
                            helped_fixing.actions, project.folder / "memory.jsonl")
        return agent.run(bug_fixing.request(REPORT)), prompts


def test_model_and_checks_together_fix_a_bug_that_the_rules_cannot_read(project: Project) -> None:
    result, prompts = run(project, ["print('fine')", SHOWS, OTHER], [BREAKS, RIGHT])
    assert result.status == "done", result.reason
    assert "replace(' ', '')" in (project.root / "shelf/__init__.py").read_text()
    assert project.git("rev-list", "--count", "HEAD").strip() == "2"
    assert "def number" in prompts[0] and "ends without an error" in prompts[1]
    assert "did not hold" in prompts[3]


def test_a_second_program_that_is_itself_wrong_is_told_what_it_gave_the_project(project: Project) -> None:
    wrong = "from shelf import biggest, number\nrows = []\nassert biggest(rows) == number('3 4 5')"
    result, prompts = run(project, [SHOWS, wrong, OTHER], [RIGHT])
    assert result.status == "done", result.reason
    assert "items = []" in prompts[-1] and "with and without the fix" in prompts[-1]


def test_a_program_that_shows_nothing_is_told_what_it_asserted(project: Project) -> None:
    result, prompts = run(project, ["from shelf import number\nassert callable(number)", SHOWS, "from shelf import number\nassert number('7') == 7", OTHER], [RIGHT])
    assert result.status == "done", result.reason
    assert "`assert callable(number)`" in prompts[1] and "`assert number('7') == 7`" in prompts[-1]


def test_a_program_that_only_reads_back_what_it_set_is_no_use(project: Project) -> None:
    reads = "from shelf import Box\nBox.label = '1 2'\ngot = Box.label\nassert got == 12"
    result, prompts = run(project, [reads, SHOWS, OTHER], [RIGHT])
    assert result.status == "done", result.reason
    assert "sets `Box.label` on the class itself" in prompts[1]
    names = {"Box"}
    assert not repair_bench._reads_back("Box.label = 1\nbox = Box()\nassert Box.label == 2", names)
    assert not repair_bench._reads_back("box = Box()\nbox.label = 1\nassert box.label == 2", names)


def test_an_assert_about_a_caught_error_is_told_with_its_text(project: Project) -> None:
    program = "from shelf import number\ntry:\n    number('x')\nexcept ValueError as e:\n    assert 'Shelf' in str(e)"
    with repair_bench.Lab(project.root) as lab:
        said = lab.example(program)["values"]
        assert "not true: 'Shelf' in str(e); str(e) = " in said and "invalid literal" in said
        gone = lab.example("def f():\n    raise SystemError\nclass A:\n    def __eq__(self, other):\n        global A\n        del A\n        return False\nassert A() == 1")
        assert gone["values"].startswith("not true: A() == 1")


def test_a_program_that_catches_the_bug_itself_is_told_so_and_the_tests_run_only_once(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    swallows = "from shelf import number\ntry:\n    number('3 4 5')\nexcept ValueError:\n    print('caught')"
    ran, whole = [], repair_bench.Lab.more_tests
    monkeypatch.setattr(repair_bench.Lab, "more_tests", lambda lab, *a, **k: ran.append(1) or whole(lab, *a, **k))
    # four programs are of no use, so the check fails and is asked for again: only the second look is made again then
    result, prompts = run(project, [SHOWS, *[swallows + "\n" * n for n in range(4)], OTHER], [RIGHT])
    assert result.status == "done", result.reason
    assert "leave every try out" in prompts[-1]  # what it learnt is not forgotten either
    assert len(ran) == 2


def test_a_fix_that_leaves_alone_what_the_report_names_is_not_claimed(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    here = project.root / "shelf/__init__.py"
    here.write_text(here.read_text(encoding="utf-8") + "\n\ndef read(text):\n    return number(text)\n", encoding="utf-8")
    project.git("add", "-A")
    project.git("commit", "-qm", "read")
    monkeypatch.setitem(run.__globals__, "REPORT", REPORT + "\n\nNames the change should use:\n- Function: `read(text)`\n  Location: shelf")
    result, prompts = run(project, [SHOWS, OTHER], [RIGHT])
    assert result.status != "done" and "names read as what has to change" in " ".join([result.reason, *result.trace, *prompts])


def test_what_a_report_names_is_looked_up_in_the_change(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("class Box:\n    size = 1\n\n    def open(self):\n        return 2\n\n\ndef other():\n    return 3\n", encoding="utf-8")
    inside = "+++ b/a.py\n@@ -5 +5 @@\n-        return 1\n+        return 2\n"
    for named, alone in (("Method: Box.open(self)", ""), ("**Method:** `Box.close`", ""), ("Function: other()", "other"), ("Function: other()\nLocation: tests/test_a.py", ""),
                         ("Function: other()\nFunction: open()", ""), ("other() is slow", ""), ("Class: Gone", "Gone")):
        assert repair_bench._left_alone(tmp_path, f"It fails.\n\n{named}\n", inside) == alone, named


def test_an_error_that_is_only_raised_in_the_other_branch_is_uncovered() -> None:
    program = "try:\n    f()\nexcept ValueError as e:\n    if 'empty' in str(e):\n        print(%r)\n    else:\n        raise"
    assert "print" not in repair_bench._uncovered(program % "BUG: it still fails")
    assert "print" in repair_bench._uncovered(program % "correct, this error is expected")
    both = "try:\n    f()\nexcept ValueError as e:\n    if 'empty' in str(e):\n        raise AssertionError('the bug')\n    else:\n        raise"
    assert "AssertionError('the bug')" in repair_bench._uncovered(both)


def test_a_fix_for_one_example_only_is_not_claimed(project: Project) -> None:
    result, _ = run(project, [SHOWS, OTHER], [NARROW])
    assert result.status != "done"
    assert "second look" in " ".join(result.trace)
    assert project.git("rev-list", "--count", "HEAD").strip() == "1"


@pytest.mark.parametrize("programs", [[], ["import nothing_here\nassert False"] * 3, ["raise ValueError('x')"] * 3, ["assert undefined_name"] * 3, [SHOWS], [SHOWS, SHOWS + "\n)"]])
def test_without_evidence_nothing_is_claimed(project: Project, programs: list[str]) -> None:
    assert run(project, list(programs), [RIGHT])[0].status != "done"


def test_edits_cannot_touch_tests_or_leave_the_project(project: Project) -> None:
    outside = [{"file": "../remote.git/config", "old": "bare", "new": "x"}]
    test = [{"file": "tests/test_shelf.py", "old": "def test_first", "new": "def no_first"}]
    result, prompts = run(project, [SHOWS], [outside, test, RIGHT[:0], [{**RIGHT[0], "old": "not there"}]])
    assert result.status != "done"
    assert "there is no file" in prompts[2] and "tests may not be changed" in prompts[3] and "changes nothing" in prompts[4]


def test_a_large_project_still_reaches_the_model(project: Project) -> None:
    text = "".join(f"def number_{i}(text):\n    # number of a price, é\n    return {'text or ' * 100}None\n\n\n" for i in range(200))
    (project.root / "shelf/large.py").write_text(text, encoding="utf-8")
    project.git("add", "-A")
    project.git("commit", "-qm", "large")
    result, prompts = run(project, [SHOWS, OTHER], [RIGHT])
    assert result.status == "done", result.reason
    assert len(prompts[0]) > 15_000


HIDDEN = """from shelf import number
def main():
    assert number('1 2') == 12, 'BUG'
if __name__ == '__main__':
    try:
        main()
    except AssertionError as e:
        print(f'Test failed: {e}')
"""


def test_a_program_that_hides_its_own_result_is_uncovered(project: Project) -> None:
    result, prompts = run(project, [HIDDEN, HIDDEN.replace("1 2", "3 4 5").replace("12", "345").replace("        main()", "        main")], [RIGHT])
    assert result.status == "done", result.reason
    assert len(prompts) == 3


def test_what_is_uncovered_and_what_not() -> None:
    assert "raise" in repair_bench._uncovered("try:\n    f()\nexcept Exception as e:\n    print('An error occurred', e)\n    return_ = 1")
    for right in ("try:\n    f()\nexcept ValueError:\n    print('ValueError, as expected')", "try:\n    f()\nexcept ValueError:\n    pass"):
        assert "raise" not in repair_bench._uncovered(right)
    assert repair_bench._uncovered("async def go():\n    assert 0").endswith("run(go())")
    assert repair_bench._uncovered("not python (") == "not python ("


def test_a_name_that_the_report_asks_for_may_be_missing_but_no_other(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(repair_bench, "kept", lambda name: {"report": "Please add is_new(name) to shelf.tools"})

    def why(kind: str, message: str) -> str:
        return repair_bench._shows_a_bug({"kind": kind, "message": message, "frames": []}, "assert 1", {"shelf"})
    assert not why("ImportError", "cannot import name 'is_new' from 'shelf.tools' (/lab/shelf/tools.py)")
    assert not why("AttributeError", "module 'shelf.tools' has no attribute 'is_new'")
    assert why("ImportError", "cannot import name 'is_old' from 'shelf.tools' (/lab/shelf/tools.py)")
    assert why("ImportError", "cannot import name 'is_new' from 'json' (/lib/json.py)")
    assert why("ModuleNotFoundError", "No module named 'shelf'")


def test_a_test_file_that_cannot_be_loaded_here_does_not_stop_the_check(project: Project) -> None:
    (project.root / "tests/test_other.py").write_text("import a_package_that_is_not_here\n")
    project.git("add", "-A")
    project.git("commit", "-qm", "other")
    result, _ = run(project, [SHOWS, OTHER], [RIGHT])
    assert result.status == "done", result.reason


@pytest.mark.parametrize("slow", [False, True])
def test_a_long_test_suite_is_run_in_parts_and_every_part_has_to_finish(project: Project, monkeypatch: pytest.MonkeyPatch, slow: bool) -> None:
    whole = repair_bench.Lab.more_tests

    def tests(lab: Any, files: list[str], seconds: float, done: Any = (), only: Any = ()) -> dict[str, str]:
        found = whole(lab, files, seconds, done, only)
        left = sorted(found)
        if done and not slow or only:
            return found
        lab.finished = False  # time ran out after the first test, and with "slow" the next one never ends
        return {n: found[n] for n in left[:0 if done else 1]}
    monkeypatch.setattr(repair_bench.Lab, "more_tests", tests)
    result, _ = run(project, [SHOWS, OTHER], [RIGHT])
    assert result.status == ("ask" if slow else "done"), result.reason


def test_an_old_text_may_differ_in_empty_lines_only() -> None:
    source = "a = 1\n\n\nb = 2  \nc = 3\n"
    assert repair_bench._but_for_blank_lines(source, "a = 1\n\nb = 2") == "a = 1\n\n\nb = 2  \n"
    assert repair_bench._but_for_blank_lines(source, "a = 1\n    b = 2") == ""
    assert repair_bench._but_for_blank_lines(source + source, "a = 1\nb = 2") == ""


ADDS = "Please add `doubled(text)` to the shelf module. It gives back twice the number: doubled(\"2\") is 4."


@pytest.mark.parametrize(("program", "good"), [("from shelf import doubled\nassert doubled('2') == 4", True), ("from shelf import doubled\nassert doubled('2') or True", False),
                                               ("import shelf\nassert shelf.doubled('2') == 4", True), ("from shelf import doubled\nassert number('2') == 2 and doubled('2') == 4", False), ("import shelf\nshelf.doubled('2')\nassert True", False),
                                               ("import shelf\nassert shelf.Box().doubled() == 4", True), ("import shelf\nshelf.Box().doubled()\nassert 1", False)])
def test_a_program_for_a_new_name_has_to_say_what_it_gives_back(project: Project, program: str, good: bool) -> None:
    bug_fixing.set_up(project.shell, str(project.root), ADDS)
    (project.folder / "work/proposal.json").write_text(json.dumps({"program": program}))
    got = repair_bench.try_program(project.root)
    assert got["ok"] is good, got


def test_an_error_that_the_report_does_not_know_is_doubted_once(project: Project) -> None:
    bug_fixing.set_up(project.shell, str(project.root), "biggest should give None for an empty list.")
    program = "from shelf import biggest\nassert biggest([]) is None"
    (project.folder / "work/proposal.json").write_text(json.dumps({"program": program}))
    first = repair_bench.try_program(project.root)
    assert not first["ok"] and first["doubt"].startswith("IndexError")
    (project.folder / "work/proposal.json").write_text(json.dumps({"program": program, "doubted": [first["doubt"]]}))
    assert repair_bench.try_program(project.root)["ok"]


def test_a_program_whose_error_no_change_moves_is_replaced_and_the_changes_are_tried_again(project: Project) -> None:
    wrong = "from shelf import number\nassert number(['1 2']) == 12"
    good = [{**RIGHT[0], "new": "        value = int(text.replace(' ', '') if isinstance(text, str) else text)"}]
    result, prompts = run(project, [wrong, wrong + "  # again", SHOWS, OTHER], [NARROW, good])
    assert result.status == "done", result.trace
    assert "nothing to do with the report" in prompts[4]
    assert "replace(' ', '')" in (project.root / "shelf/__init__.py").read_text()


def test_a_name_imported_from_the_wrong_place_is_no_bug(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    (project.root / "shelf/crates.py").write_text("class Crate:\n    def full(self):\n        return True\n")
    def tried(report: str, doubted: list[str]) -> dict[str, Any]:
        monkeypatch.setattr(repair_bench, "kept", lambda name: {"proposal.json": {"program": "from shelf import Crate\nassert not Crate().full()", "doubted": doubted}, "job.json": {"report": report}}.get(name, {}))
        monkeypatch.setattr(repair_bench, "keep", lambda *_: None)
        monkeypatch.setattr(repair_bench, "_clean", repair_bench.Lab)
        return repair_bench.try_program(project.root)
    first = tried("Crate.full says True for an empty Crate", [])
    assert not first["ok"] and "The project has it as shelf.crates.Crate: import it from there" in first["error"]
    assert "import it from there" not in str(tried("Crate.full says True for an empty Crate", [first["doubt"]]))
    assert "import it from there" not in str(tried("I want to write: from shelf import Crate", []))


def test_a_change_the_model_stands_by_makes_the_program_doubtful(project: Project) -> None:
    wrong = "from shelf import number\nassert number(['1 2']) == 13"
    good = [{**RIGHT[0], "new": "        value = int(text.replace(' ', '') if isinstance(text, str) else text)"}]
    result, prompts = run(project, [wrong, wrong + "  # again", SHOWS, OTHER], [good, good])
    assert result.status == "done", result.trace
    assert "the change to the project that seems right" in " ".join(prompts)


def test_a_program_that_uses_what_is_not_there_is_told_what_there_is(tmp_path: Path) -> None:
    (tmp_path / "shelf").mkdir()
    (tmp_path / "shelf/__init__.py").write_text("")
    (tmp_path / "shelf/box.py").write_text("LIMIT = 3\n\n\nclass Box:\n    def __init__(self, name, size=1):\n        self.name = name\n\n    def full(self):\n        return True\n")
    with repair_bench.Lab(tmp_path) as lab:
        def why(program: str) -> str:
            _, end = repair_bench._first_end(lab, program)
            return repair_bench._shows_a_bug(end, program, lab.names)

        assert "There is no ShelfBox in shelf.box. It has: LIMIT, Box" in why("from shelf.box import ShelfBox\nassert ShelfBox")
        assert "Similar names in the project: shelf.box.Boxes" not in why("from shelf import Boxes\nassert Boxes")
        assert "shelf.box.Box" in why("from shelf import box, BOX\nassert BOX")
        assert "Modules there are: shelf.box" in why("import shelf.crate\nassert shelf")
        assert "def __init__(self, name, size=1)" in why("from shelf.box import Box\nassert Box()")
        assert "Box has no empty. It has: full" in why("from shelf.box import Box\nassert Box('a').empty()")
        assert "in the line `assert len(got) == 1`; got is a bool: True" in why("from shelf.box import Box\ngot = Box('a').full()\nassert len(got) == 1")


def test_a_program_that_needs_the_network_shows_no_bug(tmp_path: Path) -> None:
    end = {"kind": "ServerNotFoundError", "message": "Unable to find the server at example.org", "frames": [("shelf/a.py", 3)]}
    assert "there is none here" in repair_bench._shows_a_bug(end, "assert 1", {"shelf"})


def test_tests_in_files_with_names_of_their_own_are_found(tmp_path: Path) -> None:
    (tmp_path / "shelf/tests").mkdir(parents=True)
    (tmp_path / "shelf/__init__.py").write_text("")
    (tmp_path / "shelf/tests/t_box.py").write_text("import unittest\n\n\nclass TestBox(unittest.TestCase):\n    def test_one(self):\n        pass\n")
    with repair_bench.Lab(tmp_path) as lab:
        assert lab.tests(["."]) == {"shelf/tests/t_box.py::TestBox::test_one": "PASSED"}


def test_a_rule_that_only_hushes_the_error_up_is_the_last_resort(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(globals(), "REPORT", REPORT + "\n```python\nfrom shelf import number\nnumber('1 2')\n```\nValueError: invalid literal for int() with base 10: '1 2'")
    result, prompts = run(project, [OTHER], [RIGHT])
    assert result.status == "done", result.trace
    assert "It ends with ValueError" in prompts[0]
    assert "replace(' ', '')" in (project.root / "shelf/__init__.py").read_text()


def test_a_package_one_folder_down_is_the_projects_own(tmp_path: Path) -> None:
    (tmp_path / "cli/shelf").mkdir(parents=True)
    (tmp_path / "cli/setup.py").write_text("")
    (tmp_path / "cli/shelf/__init__.py").write_text("def one():\n    return 1 / 0\n")
    with repair_bench.Lab(tmp_path) as lab:
        assert "shelf" in lab.names
        assert lab.example("import os\nassert os.path.isdir(os.path.dirname(os.path.abspath(__file__)) + '/cli')")["kind"] == ""  # as in a file of the project
        assert lab.example("import shelf\nshelf.one()")["frames"] == [["cli/shelf/__init__.py", 2]]
        _, end = repair_bench._first_end(lab, "from cli.shelf import two\nassert two")
        assert "There is no two in shelf. It has: one" in end["there"]


def test_a_fix_that_an_old_test_speaks_against_leads_to_a_question_about_that_test(project: Project) -> None:
    result, _ = run(project, [SHOWS, OTHER], [BREAKS, BREAKS, BREAKS])
    assert result.status != "done"
    assert "fails. Does that test expect what the report wants gone" in " ".join(result.trace)


def test_a_function_that_only_marked_the_place_stays_if_it_is_still_used(tmp_path: Path) -> None:
    one, two = "def one(a):\n    return a", "def two(a):\n    return a + a"
    (tmp_path / "shelf.py").write_text(f"import os\n\n\n{one}\n")
    (tmp_path / "shop.py").write_text("from shelf import one\n")
    edit = [{"file": "shelf.py", "old": one, "new": two}]
    assert repair_bench._edit(tmp_path, edit) == ""
    assert (tmp_path / "shelf.py").read_text() == f"import os\n\n\n{one}\n\n\n{two}\n"
    (tmp_path / "shelf.py").write_text(f"{one}\n")
    renamed = [*edit, {"file": "shop.py", "old": "import one", "new": "import two"}]
    assert repair_bench._edit(tmp_path, renamed) == ""
    assert (tmp_path / "shelf.py").read_text() == f"{two}\n"


def test_what_stood_on_both_sides_is_told_by_an_old_python_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "shelf.py").write_text("")
    program = "got = [1, 2]\nassert len(got) == 3, 'three'"
    with repair_bench.Lab(tmp_path) as lab:
        new = lab.example(program)["values"]
        monkeypatch.setattr(repair_bench, "RUNNER", "import ast\ndel ast.unparse\n" + repair_bench.RUNNER)
        assert lab.example(program)["values"] == new == "not true: len(got) == 3; len(got) = 2"


def test_an_old_text_that_is_not_there_is_answered_with_what_is(tmp_path: Path) -> None:
    lines = [f"line_{n} = {n}" for n in range(200)]
    (tmp_path / "shelf.py").write_text("\n".join(lines) + "\n")
    said = repair_bench._edit(tmp_path, [{"file": "shelf.py", "old": "line_0 = 0\nimport other\nline_100 = 100\nline_101 = 101\nline_102 = 7", "new": "x = 1"}])
    assert "stands 0 times" in said
    assert "From line 99 the file really has:\nline_98 = 98\nline_99 = 99\nline_100 = 100" in said
    assert "line_102 = 102" in said
    (tmp_path / "shelf.py").write_text("# words\n" * 200 + "import os\nimport sys\n")
    needs = "name = 'shelf'\nneeds = [\n    'attrs',\n    'boxes',\n]\n"
    assert "From line 4 the file really has:\n    'boxes',\n]" in repair_bench._what_stands_there(needs, "    'boxes>=0.2',")
    assert "From line 1 the" in repair_bench._what_stands_there(needs, "nothing like it at all")
    assert "From line 201 the file really has:\nimport os\nimport sys" in repair_bench._edit(tmp_path, [{"file": "shelf.py", "old": "import re\nimport json", "new": "import re"}])


def test_a_step_that_starts_again_remembers_what_was_tried(project: Project) -> None:
    useless = [f"from shelf import number\nassert number('{n}') == {n}" for n in range(1, 5)]
    _, prompts = run(project, [*useless, SHOWS, OTHER], [RIGHT])
    assert "number('3')" in prompts[3]  # the second attempt at the step begins here
    assert "number('1')" not in prompts[4]
    assert "number('4')" in prompts[4]


def test_a_test_that_fails_only_now_and_then_does_not_count_against_a_fix(tmp_path: Path) -> None:
    (tmp_path / "test_box.py").write_text("import os\n\n\ndef test_first_time():\n    seen = os.path.exists('seen')\n    open('seen', 'w').close()\n    assert seen\n\n\ndef test_never():\n    assert 0\n"
                                          "\n\ndef test_own_folder():\n    import tempfile\n    assert 'lab-' in tempfile.gettempdir()\n")
    with repair_bench.Lab(tmp_path) as lab:
        first = lab.tests(["test_box.py"])
        broken = [t for t, how in first.items() if how != "PASSED"]
        assert broken == ["test_box.py::test_first_time", "test_box.py::test_never"]
        assert repair_bench._still_broken(lab, broken) == ["test_box.py::test_never"]


def test_a_program_that_never_runs_what_was_changed_is_replaced(project: Project) -> None:
    copy = "import shelf\n\n\ndef number(text):\n    return int(text.split()[0])\n\n\nassert number('1 2') == 12, 'spaces'"
    result, prompts = run(project, [copy, SHOWS, OTHER], [RIGHT])
    assert result.status == "done", result.trace
    assert "never runs number, where the project was changed" in prompts[2]


def test_a_changed_function_counts_as_run_even_if_it_only_raises(tmp_path: Path) -> None:
    (tmp_path / "shelf.py").write_text("def one():\n    raise ValueError('x')\n\n\ndef two():\n    return 2\n")
    diff = "+++ b/shelf.py\n@@ -{0},1 +{0},1 @@\n-    old\n+    new\n"
    program = "import shelf\ntry:\n    shelf.one()\nexcept ValueError:\n    pass\nassert 0"
    with repair_bench.Lab(tmp_path) as lab:
        assert repair_bench._never_run(lab, program, diff.format(2)) == ""
        assert repair_bench._never_run(lab, program, diff.format(6)) == "two"
        assert repair_bench._never_run(lab, program, diff.format(4)) == ""


def test_a_program_that_puts_its_own_faulty_code_into_the_project_shows_no_bug(tmp_path: Path) -> None:
    (tmp_path / "shelf.py").write_text("class Box:\n    pass\n\n\ndef put(box):\n    return {box: 1}\n")
    program = "import shelf\nshelf.Box.__hash__ = lambda self: hash(self.size)\nassert shelf.put(shelf.Box())"
    with repair_bench.Lab(tmp_path) as lab:
        _, end = repair_bench._first_end(lab, program)
        assert end["frames"]
        assert "the program itself fails, not the project" in repair_bench._shows_a_bug(end, program, lab.names)


def test_an_import_that_fails_and_is_not_used_is_left_out(tmp_path: Path) -> None:
    (tmp_path / "shelf.py").write_text("def one():\n    return 1\n")
    with repair_bench.Lab(tmp_path) as lab:
        program, end = repair_bench._first_end(lab, "from shelf import one, Shelf\nimport nothing_here\nassert one() == 2")
        assert (program, end["kind"]) == ("from shelf import one\n\nassert one() == 2", "AssertionError")
        assert repair_bench._first_end(lab, "from shelf import two\nassert two() == 2")[1]["kind"] == "ImportError"


def test_a_better_program_may_take_more_than_one_try(project: Project) -> None:
    copy = "import shelf\n\n\ndef number(text):\n    return int(text.split()[0])\n\n\nassert number('1 2') == 12, 'spaces'"
    result, prompts = run(project, [copy, "import json\nassert json.nothing", SHOWS, OTHER], [RIGHT])
    assert result.status == "done", result.trace
    assert "json.nothing" in prompts[3]


def test_the_model_sees_what_stood_where_it_failed_inside_the_project(tmp_path: Path) -> None:
    (tmp_path / "shelf.py").write_text("def one(text):\n    text = text.replace('-', 'x')\n    return int(text)\n")
    with repair_bench.Lab(tmp_path) as lab:
        assert lab.example("import shelf\nshelf.one('-5')")["inside"] == "there `return int(text)`; text = 'x5'"


def test_an_argument_that_the_report_wants_may_be_used_as_if_it_were_there(project: Project) -> None:
    bug_fixing.set_up(project.shell, str(project.root), "`number` should take an argument `strict`.")
    end = {"kind": "TypeError", "message": "number() got an unexpected keyword argument 'strict'", "frames": [], "own": True}
    assert repair_bench._shows_a_bug(end, "assert 1", {"shelf"}) == ""
    assert "the program itself fails" in repair_bench._shows_a_bug({**end, "message": end["message"].replace("strict", "loose")}, "assert 1", {"shelf"})


def test_the_same_useless_program_again_is_answered_with_another_way(project: Project) -> None:
    wrong = "from shelf import number\nassert len(number('12')) == 2"
    _, prompts = run(project, [wrong, wrong, SHOWS, OTHER], [RIGHT])
    assert "same program as before" not in prompts[1]
    assert "same program as before" in prompts[2]


def test_a_program_that_tests_its_own_copy_of_a_class_is_no_use() -> None:
    names = {"VersionRange", "Item"}
    for program, good in (("class BuggyVersionRange:\n    pass\nassert not BuggyVersionRange()", False), ("class Mine(VersionRange):\n    pass\nassert not Mine()", True),
                          ("class MyVersionRange(lib.VersionRange):\n    pass\nassert not MyVersionRange()", True), ("class ItemThing:\n    pass\nassert not ItemThing()", True),
                          ("class MockVersionRange:\n    pass\nassert lib.f(MockVersionRange())", True)):
        assert (repair_bench._imitates(program, names) == "") is good, program


def test_a_lost_backslash_is_put_back_and_a_sound_program_stays_as_it_is() -> None:
    lost = "import a\nif a:\n    with a.b(1),\n         a.c(2),\n         a.d(3) as d:\n        assert d == 1, \n            f'{d}'\n"
    compile(repair_bench._rejoined(lost), "x", "exec")
    for same in ("f(1,\n  2)\n", "assert (1,\n 2)\n", "assert 1,\n\nprint(\n"):
        assert repair_bench._rejoined(same) == same


def test_an_old_test_that_speaks_against_a_fix_that_does_what_the_report_says_leads_to_a_question(project: Project) -> None:
    plain = [{**RIGHT[0], "new": "        value = int(text.replace(' ', '').replace('-', ''))"}]
    result, _ = run(project, [SHOWS, OTHER], [plain, RIGHT])
    assert result.status != "done"
    assert "Which is right, that test or the report?" in " ".join(result.trace)
    assert project.git("rev-list", "--count", "HEAD").strip() == "1"


def test_a_second_look_at_the_change_keeps_it_from_being_claimed(project: Project) -> None:
    result, _ = run(project, [SHOWS, OTHER], [RIGHT], against="tabs are left out")
    assert result.status != "done"
    assert "tabs are left out" in " ".join(result.trace)
    assert project.git("rev-list", "--count", "HEAD").strip() == "1"


def test_the_code_shown_follows_the_error(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    """The report says nothing of the function where it goes wrong. Once a program shows the error, that function is among what the model sees."""
    (project.root / "shelf/deep.py").write_text(f"def hidden(q):\n    x = {'0 + ' * 70}0\n    return q[7 + x]\n")
    (project.root / "shelf/outer.py").write_text("from .deep import hidden\n\ndef number_of(q):\n    return hidden(q)\n")
    project.git("add", "-A")
    project.git("commit", "-qm", "more")
    monkeypatch.setattr(repair_bench, "CONTEXT", 400)
    _, prompts = run(project, ["from shelf.outer import number_of\nassert number_of([1]) == 1"] * 2, [RIGHT])
    assert "def hidden" not in prompts[0] and "def hidden" in prompts[-1]


def test_with_two_errors_in_a_report_the_model_starts_from_the_program_that_fails(project: Project) -> None:
    error = "Traceback (most recent call last):\n  File \"x.py\", line 1, in <module>\n{}\n"
    report = ("```\nfrom shelf import number\nnumber('1 2')\n```\n" + error.format("ValueError: invalid literal") + "and also\n" + error.format("KeyError: 'x'"))
    bug_fixing.set_up(project.shell, str(project.root), report)
    prompts: list[str] = []
    tool = helped_fixing.tools(project.shell, str(project.root), report, lambda text: {"ok": True}, list,
                               Helper(lambda k, prompt, s, t: prompts.append(prompt) or {"text": json.dumps({"expected": "", "program": SHOWS})}))
    assert next(t for t in tool if t.name == "reproduce_bug").run(str(project.root))["ok"]
    assert "does fail here, with ValueError" in prompts[0]


def test_a_fix_that_the_second_look_turns_down_is_replaced_by_a_better_one(project: Project) -> None:
    third = "from shelf import number\nassert number('7 8') == 78"
    result, prompts = run(project, [SHOWS, OTHER, third], [NARROW, RIGHT])
    assert result.status == "done", (result.reason, result.trace)
    text = (project.root / "shelf/__init__.py").read_text()
    assert "replace(' ', '')" in text and "12 if text" not in text
    assert "turned it down" in prompts[3] and "3 4 5" in prompts[3] and "12 if text" in prompts[3]
    assert "        value = int(text)\n" in prompts[3]  # the code as it was, not with the fix that was taken back
    assert "write another one" in prompts[4]
    assert project.git("rev-list", "--count", "HEAD").strip() == "2" and not project.git("status", "--porcelain").strip()


@pytest.mark.parametrize("edits", [[NARROW] * 6, [NARROW, BREAKS, BREAKS, BREAKS], [NARROW],
                                   [NARROW, *[[{**NARROW[0], "new": NARROW[0]["new"] + "  # spaces too"}]] * 4]])
def test_without_a_better_fix_the_first_one_stays_with_the_objection(project: Project, edits: list[Any]) -> None:
    result, prompts = run(project, [SHOWS, OTHER, OTHER, OTHER], list(edits))
    assert result.status != "done"
    assert sum("turned it down" in p for p in prompts) <= 4
    assert "nothing better" in " ".join(result.trace)
    assert "12 if text" in (project.root / "shelf/__init__.py").read_text()
    assert project.git("rev-list", "--count", "HEAD").strip() == "1"


def test_a_second_look_that_never_agrees_gets_one_more_try_and_no_more(project: Project) -> None:
    other = [{**RIGHT[0], "new": "        value = int(''.join(text.split(' ')))"}]
    result, prompts = run(project, [SHOWS, *[OTHER] * 8], [RIGHT, other, NARROW, RIGHT], against="tabs are left out")
    assert result.status != "done"
    assert sum("Give each edit as" in p for p in prompts) == 2
    assert "join(text.split" in (project.root / "shelf/__init__.py").read_text()
    assert project.git("rev-list", "--count", "HEAD").strip() == "1"


@pytest.mark.parametrize("what", ["reject", "try_edits", "apply_better", "check", "save"])
def test_an_interruption_while_a_fix_is_replaced_loses_nothing(project: Project, what: str) -> None:
    """The bench does its work, and then everything stops before Solaceo hears of it."""
    third, rejected = "from shelf import number\nassert number('7 8') == 78", project.folder / "work/rejected.json"

    def dies(command: str) -> tuple[int, str]:
        got = project.shell(command)
        if f"repair_bench.py {what} " in command and (rejected.exists() or what == "reject"):
            raise KeyboardInterrupt
        return got

    with pytest.raises(KeyboardInterrupt):
        run(project, [SHOWS, OTHER, third], [NARROW, RIGHT], shell=dies)
    result, _ = run(project, [third], [RIGHT])
    assert result.status == "done", (result.reason, result.trace)
    assert "replace(' ', '')" in (project.root / "shelf/__init__.py").read_text()
    assert project.git("rev-list", "--count", "HEAD").strip() == "2" and not project.git("status", "--porcelain").strip()


def test_a_fix_that_breaks_a_distant_test_is_looked_for_again(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    (project.root / "tests/test_far.py").write_text("from shelf import number\n\n\ndef test_far():\n    assert number('9') == 9\n")
    project.git("add", "-A")
    project.git("commit", "-qm", "far")
    monkeypatch.setattr(repair_bench, "_near", lambda *_: ["tests/test_shelf.py"])
    breaks = [{**RIGHT[0], "new": "        value = 10 if text == '9' else int(text.replace(' ', ''))"}]
    result, prompts = run(project, [SHOWS, OTHER], [breaks, RIGHT])
    assert result.status == "done", (result.reason, result.trace)
    assert "test_far" in prompts[2] and "tests pass" not in prompts[2]
    assert "assert number('9') == 9" in prompts[2] and "10 == 9" in prompts[2]  # what the test wants, not only its name


def test_a_new_function_goes_to_the_end_of_a_file_that_is_there(tmp_path: Path) -> None:
    box = tmp_path / "box.py"
    box.write_text("import os\n\n\ndef one():\n    return 1\n")
    assert repair_bench._edit(tmp_path, [{"file": "box.py", "old": "", "new": "def two():\n    return 2"}]) == ""
    assert box.read_text().endswith("    return 1\n\n\ndef two():\n    return 2\n")
    assert "already has two" in repair_bench._edit(tmp_path, [{"file": "box.py", "old": " ", "new": "def two():\n    return 3"}])
    assert repair_bench._edit(tmp_path, [{"file": "box.py", "old": "", "new": "    return 3"}])  # nowhere to put it


def test_a_better_fix_may_be_an_edit_to_the_one_that_was_turned_down(project: Project) -> None:
    helper = {"file": "shelf/more.py", "old": "", "new": "def narrow(text):\n    return 12 if text == '1 2' else int(text)"}
    uses = {**RIGHT[0], "new": "        from shelf.more import narrow\n        value = narrow(text)"}
    third = "from shelf import number\nassert number('7 8') == 78"
    result, _ = run(project, [SHOWS, OTHER, third], [[helper, uses], [{**helper, "old": "12 if text == '1 2' else int(text)", "new": "int(text.replace(' ', ''))"}]])
    assert result.status == "done", (result.reason, result.trace)
    assert "replace(' ', '')" in (project.root / "shelf/more.py").read_text() and "narrow(text)" in (project.root / "shelf/__init__.py").read_text()
    assert project.git("rev-list", "--count", "HEAD").strip() == "2" and not project.git("status", "--porcelain").strip()


def test_a_backslash_that_could_not_be_written_is_found_again(tmp_path: Path) -> None:
    box = tmp_path / "box.py"
    box.write_text("def lines(dump):\n    for line in dump.split('\\0'):\n        print(line, end='\\n')\n")
    old = "    for line in dump.split('\n0'):\n        print(line, end='\n')"
    assert repair_bench._edit(tmp_path, [{"file": "box.py", "old": old, "new": old.replace("        print", "        if line:\n            pass\n        print")}]) == ""
    assert box.read_text() == "def lines(dump):\n    for line in dump.split('\\0'):\n        if line:\n            pass\n        print(line, end='\\n')\n"


def test_tests_that_take_too_long_go_on_where_they_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, work = tmp_path / "project", tmp_path / "work"
    root.mkdir()
    work.mkdir()
    (root / "box.py").write_text("FULL = 0\nSIZE = 1\n")
    slow = "import time, pytest\nimport box\n\n\n@pytest.mark.parametrize('n', range(12))\ndef test_slow(n):\n    time.sleep(0.5)\n\n\n@pytest.mark.skip\ndef test_no():\n    pass\n"
    (root / "test_one_long_file.py").write_text(slow + "\n\ndef test_size():\n    assert box.SIZE == 1\n")
    for command in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "a"]):
        repair_bench.git(root, *command)
    monkeypatch.setattr(repair_bench, "HERE", work)
    monkeypatch.setattr(repair_bench, "ALL_TESTS_S", 4.0)
    (work / "start").write_text(repair_bench.git(root, "rev-parse", "HEAD"))
    (work / "reproduced.json").write_text(json.dumps({"program": "import box\nassert box.FULL", "error": {"kind": "AssertionError"}}))

    def check() -> tuple[dict[str, Any], int]:
        got, parts = repair_bench.check(root), 1
        while got.get("next"):
            got, parts = repair_bench.check(root, got["next"]), parts + 1
        return got, parts

    (root / "box.py").write_text("FULL = 1\nSIZE = 1\n")
    got, parts = check()
    assert got == {"ok": True} and parts > 1
    assert repair_bench.kept("checked.json")["passed_before"] == 13
    (root / "box.py").write_text("FULL = 1\nSIZE = 2\n")  # what breaks is seen in whichever part it runs, though the whole file is too long to run again
    got, _ = check()
    assert "with the fix, 1 other tests fail, such as test_one_long_file.py::test_size" in got["error"], got
    monkeypatch.setattr(repair_bench, "MOST_PARTS", 0)
    assert "did not all finish" in check()[0]["error"]


def test_a_folder_of_tests_that_can_not_be_loaded_does_not_stop_the_others(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, work = tmp_path / "project", tmp_path / "work"
    for folder in (work, root / "tests", root / "far"):
        folder.mkdir(parents=True)
    (root / "box.py").write_text("FULL = 0\nSIZE = 1\n")
    (root / "tests/conftest.py").write_text("import box\nassert box.SIZE < 3\n")
    (root / "tests/t_size.py").write_text("import box\n\n\ndef test_size():\n    assert box.SIZE == 1\n")
    (root / "far/conftest.py").write_text("import nothing_here\n")
    (root / "far/test_far.py").write_text("def test_far():\n    pass\n")
    (root / "far/__init__.py").write_text("")
    for command in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "a"]):
        repair_bench.git(root, *command)
    monkeypatch.setattr(repair_bench, "HERE", work)
    (work / "start").write_text(repair_bench.git(root, "rev-parse", "HEAD"))
    (work / "job.json").write_text(json.dumps({"report": ""}))
    (work / "reproduced.json").write_text(json.dumps({"program": "import box\nassert box.FULL", "error": {"kind": "AssertionError"}}))
    (root / "box.py").write_text("FULL = 1\nSIZE = 1\n")
    assert repair_bench.check(root) == {"ok": True}
    assert repair_bench.kept("checked.json")["not_loaded"] == ["far"] and repair_bench.kept("checked.json")["passed_before"] == 1
    (root / "box.py").write_text("FULL = 1\nSIZE = 2\n")
    assert "1 other tests fail" in repair_bench.check(root)["error"]
    (root / "box.py").write_text("FULL = 1\nSIZE = 3\n")  # now it is the change that keeps a folder from being loaded
    assert "did not all finish" in repair_bench.check(root)["error"]


def test_a_test_that_alone_takes_too_long_leaves_the_check_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "test_a.py").write_text("import os, time\n\n\ndef test_quick():\n    pass\n\n\ndef test_endless():\n    time.sleep(60)\n\n\ndef test_after():\n    pass\n")
    (tmp_path / "test_b.py").write_text("import os\n\n\ndef test_gone():\n    os._exit(3)\n")
    (tmp_path / "test_c.py").write_text("import nothing_like_it\n")
    with repair_bench.Lab(tmp_path) as lab:
        assert lab.more_tests(["test_a.py"], 3) == {"test_a.py::test_quick": "PASSED"} and not lab.finished
        assert lab.more_tests(["test_a.py"], 3, done=["test_a.py::test_quick"]) == {} and not lab.finished
        assert lab.more_tests(["test_a.py"], 20, only=["test_a.py::test_after"]) == {"test_a.py::test_after": "PASSED"} and lab.finished
        assert lab.more_tests(["test_b.py"], 20) == {} and not lab.finished  # a run that breaks off has not finished
        assert lab.more_tests(["test_c.py"], 20) == {"test_c.py": "ERROR"}


def test_an_old_text_that_leaves_lines_out_is_told_all_of_them_at_once(tmp_path: Path) -> None:
    names = ["broadcast", "concat", "expand", "move", "permute", "reshape", "roll", "squeeze", "stack"]
    (tmp_path / "shelf.py").write_text("import os\n\nfrom .shapes import (\n" + "".join(f"    {n},\n" for n in names) + ")\n\n" + "".join(f"line_{n} = {n}\n" for n in range(400)))
    old = "from .shapes import (\n" + "".join(f"    {n},\n" for n in names[5:]) + ")\n"
    said = repair_bench._edit(tmp_path, [{"file": "shelf.py", "old": old, "new": old.replace("roll", "flip")}])
    assert "From line 3 the file really has:\nfrom .shapes import (\n    broadcast," in said and "    stack,\n)" in said

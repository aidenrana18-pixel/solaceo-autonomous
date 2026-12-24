"""Bug fixing with a scripted model, on the tiny real project of test_bug_fixing."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from test_bug_fixing import Project

from solaceo_autonomous import bug_fixing, helped_fixing
from solaceo_autonomous.joined_agent import JoinedAgent, Result
from solaceo_autonomous.journal import Journal
from solaceo_autonomous.model_help import Helper
from solaceo_autonomous.permissions import sandbox_gate
from solaceo_autonomous.tool_reliability import ToolRunner

REPORT = "`number` in the shelf module should ignore spaces inside a number: \"1 2\" is 12, and \"3 4 5\" is 345."
SHOWS = "from shelf import number\nassert number('1 2') == 12"
OTHER = "from shelf import number\nassert number('3 4 5') == 345"
RIGHT = [{"file": "shelf/__init__.py", "old": "        value = int(text)", "new": "        value = int(text.replace(' ', ''))"}]
NARROW = [{"file": "shelf/__init__.py", "old": "        value = int(text)", "new": "        value = 12 if text == '1 2' else int(text)"}]
BREAKS = [{"file": "shelf/__init__.py", "old": "        value = int(text)", "new": "        value = 12"}]


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Project:
    return Project(tmp_path, monkeypatch)


def run(project: Project, programs: list[Any], edits: list[Any]) -> tuple[Result, list[str]]:
    prompts: list[str] = []

    def door(kind: str, prompt: str, schema: Any, tokens: int) -> dict[str, str]:
        prompts.append(prompt)
        left = programs if "program" in schema["properties"] else edits
        if not left:
            return {"error": "503 overloaded"}
        said = left.pop(0)
        return {"text": json.dumps({"expected": "", "program": said} if isinstance(said, str) else {"cause": "spaces", "edits": said})}

    root = str(project.root)
    bug_fixing.set_up(project.shell, root, REPORT)
    tools = helped_fixing.tools(project.shell, root, REPORT, lambda text: {"ok": True}, list, Helper(door))
    with Journal(project.folder / "journal.jsonl") as journal:
        agent = JoinedAgent(ToolRunner(tools, max_attempts=1, gate=sandbox_gate(project.folder / "a.jsonl", tools), journal=journal), bug_fixing.site(root),
                            bug_fixing.actions, project.folder / "memory.jsonl")
        return agent.run(bug_fixing.request(REPORT)), prompts


def test_model_and_checks_together_fix_a_bug_that_the_rules_cannot_read(project: Project) -> None:
    result, prompts = run(project, ["print('fine')", SHOWS, OTHER], [BREAKS, RIGHT])
    assert result.status == "done", result.reason
    assert "replace(' ', '')" in (project.root / "shelf/__init__.py").read_text()
    assert project.git("rev-list", "--count", "HEAD").strip() == "2"
    assert "def number" in prompts[0] and "ends without an error" in prompts[1]
    assert "did not hold" in prompts[3]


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
    assert len(prompts[0]) > 20_000

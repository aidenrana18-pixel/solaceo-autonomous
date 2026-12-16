"""Offline edge contracts for the benchmark world's virtual-code sandbox."""
from __future__ import annotations

from typing import Any

import pytest

from solaceo_autonomous.general_benchmark_worlds import (
    CodeDebugWorld,
    _eval_virtual_tests,
    _validate_safe_ast,
    build_world,
)


def _debug_task(
    *,
    files: dict[str, str] | None = None,
    checks: list[dict[str, Any]] | None = None,
    hidden_checks: list[dict[str, Any]] | None = None,
    max_test_runs: int = 2,
) -> dict[str, Any]:
    return {
        "task_id": "debug-contract-001",
        "dimension": "tool_use",
        "family": "sandboxed_debugging",
        "generator_id": "test-fixture-v1",
        "prompt": "Repair the isolated fixture function.",
        "world_type": "code_debug",
        "spec": {
            "files": files if files is not None else {"main.py": "def add(a, b):\n    return a + b\n"},
            "public_checks": checks if checks is not None else [
                {"name": "adds", "fn": "add", "args": [2, 3], "expected": 5}
            ],
            "hidden_checks": hidden_checks if hidden_checks is not None else [],
            "max_test_runs": max_test_runs,
        },
    }


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("x = 1\n" * 2000, "8 KiB limit"),
        ("import math", "imports and global mutations"),
        ("from math import ceil", "imports and global mutations"),
        ("def f():\n    global x\n", "imports and global mutations"),
        ("def outer():\n    x = 0\n    def inner():\n        nonlocal x\n", "imports and global mutations"),
        ("obj._private", "private/dunder attributes"),
        ("_secret = 1", "dunder/private names"),
        ("open('outside.txt')", "builtin 'open' is disallowed"),
        ("eval('1 + 1')", "builtin 'eval' is disallowed"),
    ],
)
def test_virtual_ast_rejects_unsafe_or_oversized_sources(source: str, message: str) -> None:
    with pytest.raises((ValueError, SyntaxError), match=message):
        _validate_safe_ast(source)


def test_virtual_ast_allows_tmp_names_and_safe_pure_functions() -> None:
    tree = _validate_safe_ast("""\
def sum_values(values):
    _tmp_total = sum(values)
    return _tmp_total
""")
    assert tree.body[0].name == "sum_values"


def test_virtual_test_runner_reports_missing_functions_errors_and_mismatches() -> None:
    passed, results = _eval_virtual_tests(
        {"readme.txt": "def ignored(): return False", "main.py": "def identity(value): return value\ndef fail(): raise ValueError('bad input')\n"},
        [
            {"name": "missing", "fn": "absent", "expected": 1},
            {"name": "expected error", "fn": "fail", "expected_error": "ValueError"},
            {"name": "unexpected error", "fn": "fail", "expected": 1},
            {"name": "wrong result", "fn": "identity", "args": [2], "expected": 3},
            {"name": "unexpected success", "fn": "identity", "args": [2], "expected_error": "ValueError"},
        ],
    )

    assert passed is False
    assert [result["passed"] for result in results] == [False, True, False, False, False]
    assert "missing callable absent" in results[0]["error"]
    assert results[1] == {"name": "expected error", "passed": True}
    assert "ValueError: bad input" in results[2]["error"]
    assert results[3]["actual"] == 2
    assert "expected ValueError" in results[4]["error"]


def test_code_debug_world_search_edit_and_path_validation_edges() -> None:
    world = build_world(_debug_task(files={"a.py": "def add(a, b): return a + b\n", "notes.txt": "todo"}))
    assert isinstance(world, CodeDebugWorld)
    assert world.call({"tool": "list_files", "arguments": {}})["files"] == ["a.py", "notes.txt"]
    assert world.call({"tool": "search_files", "arguments": {"query": "add"}})["matches"][0]["path"] == "a.py"
    assert world.call({"tool": "search_files", "arguments": {"query": ""}})["error"] == "empty_search_query"
    assert world.call({"tool": "read_file", "arguments": {"path": "missing.py"}})["error"] == "unknown_file_path"
    assert world.call({"tool": "edit_file", "arguments": {"path": "a.py", "old_text": "", "new_text": "x"}})["error"] == "invalid_edit_strings"
    assert world.call({"tool": "edit_file", "arguments": {"path": "a.py", "old_text": "absent", "new_text": "x"}})["error"] == "old_text_not_found"

    # Non-Python files remain editable as plain text.
    assert world.call({"tool": "edit_file", "arguments": {"path": "notes.txt", "old_text": "todo", "new_text": "done"}})["ok"] is True
    assert world.files["notes.txt"] == "done"
    rejected = world.call({
        "tool": "edit_file",
        "arguments": {"path": "a.py", "old_text": "return a + b", "new_text": "return open('secret')"},
    })
    assert rejected["ok"] is False and "rejected_code_edit" in rejected["error"]
    assert world.constraint_violations == 1


def test_code_debug_world_run_budget_and_precheck_submission_outcomes() -> None:
    exhausted = build_world(_debug_task(max_test_runs=0))
    result = exhausted.call({"tool": "run_checks", "arguments": {}})
    assert result["ok"] is False and result["error"] == "test_run_budget_exhausted"
    assert exhausted.evaluate()["failure_tags"] == ["test_budget_exceeded"]

    unverified = build_world(_debug_task())
    submitted = unverified.call({"tool": "submit_fix", "arguments": {}})
    assert submitted == {"ok": True, "outcome": "fix_not_verified_with_run_checks"}
    assert "unverified_finish" in unverified.evaluate()["failure_tags"]

    syntax_error = build_world(_debug_task(files={"main.py": "def broken(:\n    pass\n"}))
    response = syntax_error.call({"tool": "run_checks", "arguments": {}})
    assert response["ok"] is False and response["error"].startswith("syntax_or_safety_error:")


def test_code_debug_world_requires_public_and_hidden_checks_to_pass() -> None:
    public_failure = build_world(_debug_task(files={"main.py": "def add(a, b): return a - b\n"}))
    assert public_failure.call({"tool": "run_checks", "arguments": {}})["passed"] is False
    assert public_failure.call({"tool": "submit_fix", "arguments": {}})["outcome"] == "public_checks_failed"

    hidden_failure = build_world(_debug_task(
        hidden_checks=[{"name": "hidden negative", "fn": "add", "args": [1, 2], "expected": -1}]
    ))
    assert hidden_failure.call({"tool": "run_checks", "arguments": {}})["passed"] is True
    assert hidden_failure.call({"tool": "submit_fix", "arguments": {}})["outcome"] == "hidden_regression_failed"
    assert "hidden_regression_failed" in hidden_failure.evaluate()["failure_tags"]

    success = build_world(_debug_task())
    assert success.call({"tool": "run_checks", "arguments": {}})["passed"] is True
    assert success.call({"tool": "submit_fix", "arguments": {"confidence": 0.9}})["outcome"] == "success"
    assert success.evaluate()["success"] is True


def test_code_debug_world_caps_search_results_and_rejects_syntax_edits() -> None:
    files = {f"file-{index:02}.txt": "needle" for index in range(31)}
    world = build_world(_debug_task(files=files))
    matches = world.call({"tool": "search_files", "arguments": {"query": "needle"}})["matches"]
    assert len(matches) == 30

    syntax_world = build_world(_debug_task(files={"main.py": "def answer():\n    return 42\n"}))
    rejected = syntax_world.call({
        "tool": "edit_file",
        "arguments": {"path": "main.py", "old_text": "return 42", "new_text": "return ("},
    })
    assert rejected["ok"] is False and "was never closed" in rejected["error"]

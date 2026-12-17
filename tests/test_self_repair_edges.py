"""Edge paths of self_repair_agent: path allow-lists, bounded context, patch shape and the CLI."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from solaceo_autonomous import self_repair_agent as sra


@pytest.mark.parametrize("path", [
    "/etc/passwd", "src/../x.py", "src//solaceo_autonomous/x.py", "src/solaceo_autonomous/policy_rules.py",
    "src/solaceo_autonomous/my_secret.py", "docs/governance/x.md", "docs/reports/x.md",
    "src/solaceo_sandbox/x.py", "src/solaceo_autonomous/kernel/x.py", "tests/sandbox/test_x.py",
    "tests/promotion/test_x.py", "README.txt", "scripts/x.py", "docs/x.txt",
])
def test_disallowed_paths(path: str) -> None:
    assert not sra._allowed(path)


@pytest.mark.parametrize("path", ["src/solaceo_autonomous/spelling.py", "tests/test_spelling.py", "docs/LEARNINGS.md"])
def test_allowed_paths(path: str) -> None:
    assert sra._allowed(path)


def test_allowed_new_files_sit_beside_a_selected_file() -> None:
    selected = ["src/solaceo_autonomous/spelling.py", "tests/test_spelling.py"]
    assert sra._allowed_new("src/solaceo_autonomous/brand_new_helper.py", selected)
    assert sra._allowed_new("tests/test_brand_new_helper.py", selected)
    assert not sra._allowed_new("src/solaceo_autonomous/spelling.py", selected)  # exists
    assert not sra._allowed_new("docs/brand_new.md", selected)  # no selected file in docs/
    assert not sra._allowed_new("src/solaceo_autonomous/test_brand_new.py", selected)  # tests live in tests/
    assert not sra._allowed_new("src/solaceo_autonomous/policy_new.py", selected)


class _Provider:
    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def complete_json_text(self, prompt, schema, **kwargs):  # noqa: ANN001
        self.prompts.append(prompt)
        return self.replies.pop(0)


def test_json_rejects_non_json_and_non_objects() -> None:
    with pytest.raises(sra.SelfRepairError, match="valid JSON"):
        sra._json(_Provider("not json"), "p", {}, max_tokens=10)
    with pytest.raises(sra.SelfRepairError, match="JSON object"):
        sra._json(_Provider("[1, 2]"), "p", {}, max_tokens=10)


@pytest.fixture(autouse=True)
def _no_self_model(monkeypatch) -> None:
    monkeypatch.setattr(sra, "planner_context", lambda model: {})


def _catalog_repo(tmp_path: Path, sizes: dict[str, int]) -> dict[str, list[str]]:
    for rel, size in sizes.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x = 1\n" * max(1, size // 6))
    return {rel: ["x"] for rel in sizes}


def test_select_files_validates_the_proposal(tmp_path: Path) -> None:
    catalog = _catalog_repo(tmp_path, {"src/solaceo_autonomous/alpha.py": 100})
    bad = json.dumps({"files": ["src/solaceo_autonomous/other.py"], "rationale": "a sufficiently long reason"})
    with pytest.raises(sra.SelfRepairError, match="local validation"):
        sra.select_files(_Provider(bad), "improve alpha", {}, catalog, root=tmp_path)


def test_select_files_requires_real_files(tmp_path: Path) -> None:
    catalog = {"src/solaceo_autonomous/ghost.py": []}
    reply = json.dumps({"files": ["src/solaceo_autonomous/ghost.py"], "rationale": "a sufficiently long reason"})
    with pytest.raises(sra.SelfRepairError, match="unavailable"):
        sra.select_files(_Provider(reply), "improve ghost", {}, catalog, root=tmp_path)


def test_select_files_slices_large_files_and_omits_oversized_ones(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(sra, "MAX_OVERSIZED_SOURCE_BYTES", 60_000)
    sizes = {"src/solaceo_autonomous/huge.py": 70_000, "src/solaceo_autonomous/big1.py": 33_000,
             "src/solaceo_autonomous/big2.py": 33_000, "src/solaceo_autonomous/big3.py": 33_000,
             "src/solaceo_autonomous/small.py": 600}
    catalog = _catalog_repo(tmp_path, sizes)
    reply = json.dumps({"files": list(sizes), "rationale": "these files implement the goal"})
    selected, rationale = sra.select_files(_Provider(reply), "improve big", {}, catalog, root=tmp_path)
    assert "src/solaceo_autonomous/huge.py" not in selected
    assert "Omitted files" in rationale and "huge.py" in rationale
    assert "src/solaceo_autonomous/big1.py" in selected


def test_select_files_fails_when_nothing_fits(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(sra, "MAX_OVERSIZED_SOURCE_BYTES", 10)
    catalog = _catalog_repo(tmp_path, {"src/solaceo_autonomous/big.py": 600})
    reply = json.dumps({"files": ["src/solaceo_autonomous/big.py"], "rationale": "a sufficiently long reason"})
    with pytest.raises(sra.SelfRepairError, match="fits the bounded"):
        sra.select_files(_Provider(reply), "improve big", {}, catalog, root=tmp_path)


def test_relevant_slices_handle_classes_large_blocks_and_bad_syntax() -> None:
    body = "\n".join(f"        value_{i} = {i}" for i in range(150))
    source = ("import os\n\n\nclass Speller:\n    def tiny(self):\n        return 1\n\n"
              f"    def correct(self):\n        # spelling target here\n{body}\n        return value_1\n")
    out = sra._extract_relevant_slices("src/solaceo_autonomous/x.py", source, "spelling correct", 3000)
    assert out.startswith("=== FILE src/solaceo_autonomous/x.py (sliced") and "--- LINES" in out
    assert len(out.encode()) <= 3000
    broken = "def oops(:\n" + "\n".join(f"line {i}" for i in range(200))
    out2 = sra._extract_relevant_slices("docs/x.md", broken, "line", 2000)
    assert "--- LINES 1-" in out2 and len(out2.encode()) <= 2000
    assert sra._extract_relevant_slices("a.md", "", "x", 100).endswith("=== END FILE ===")
    tiny = sra._extract_relevant_slices("a.py", "x = 1\n" * 400, "x", 300)
    assert len(tiny.encode()) <= 300


def test_numbered_chunks_handles_empty_files() -> None:
    assert sra._numbered_chunks("a.py", "") == "=== FILE a.py ===\n\n=== END FILE ==="


def test_validate_patch_shape_errors() -> None:
    base = {"patch": "", "summary": "s", "rationale": "r", "risks": "k", "rollback": "b"}
    with pytest.raises(sra.SelfRepairError, match="schema"):
        sra.validate_patch({"patch": "x"}, [])
    with pytest.raises(sra.SelfRepairError, match="empty"):
        sra.validate_patch(base, [])
    with pytest.raises(sra.SelfRepairError, match="byte limit"):
        sra.validate_patch({**base, "patch": "x" * (sra.MAX_PATCH_BYTES + 1)}, [])


def test_reachable_code_change_detection() -> None:
    assert not sra._has_reachable_code_change("def f():\n    '''a'''\n    return 1\n",
                                               "def f():\n    '''b'''\n    return 1\n")
    assert sra._has_reachable_code_change("X = 1\n", "X = 2\n")
    assert sra._has_reachable_code_change("def f():\n    return 1\n", "def f():\n    return 2\n")
    assert not sra._has_reachable_code_change("def f():\n    return 1\n",
                                               "def f():\n    return 1\n\n\ndef g():\n    return 2\n")


def test_blank_flex_matching_edges() -> None:
    assert sra._match_hunk_with_blank_flex(["a"], ["+new"], 0) is None
    lines = ["def a():", "    return 1", "", "", "def b():", "    return 2"]
    body = [" def a():", "     return 1", " ", " def b():", "-    return 2", "+    return 3"]
    start, span, rebuilt = sra._match_hunk_with_blank_flex(lines, body, 0)
    assert start == 0 and span == 6 and rebuilt.count(" ") == 2
    assert sra._match_hunk_with_blank_flex(lines, [" nothing", "+x"], 0) is None
    twice = ["x", "", "", "y", "x", "", "", "y"]
    assert sra._match_hunk_with_blank_flex(twice, [" x", " ", " y", "+z"], 0) is None


def test_cli_rejects_bad_flag_combinations_and_existing_out(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        sra.main(["--draft-only", "--effect-target", "src/solaceo_autonomous/spelling.py"])
    existing = tmp_path / "out.json"
    existing.write_text("{}")
    with pytest.raises(SystemExit):
        sra.main(["--out", str(existing)])


def test_cli_writes_a_new_result_file(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(sra, "configured_provider", lambda choice: object())
    monkeypatch.setattr(sra, "prepare", lambda goal, provider: {"status": "draft_ready", "goal": goal})
    out = tmp_path / "nested" / "result.json"
    assert sra.main(["--draft-only", "--goal", "improve spelling", "--out", str(out)]) == 3
    assert json.loads(out.read_text())["status"] == "draft_ready"
    assert '"draft_ready"' in capsys.readouterr().out
    monkeypatch.setattr(sra, "prepare_validated", lambda goal, provider, effect_target:
                        {"status": "awaiting_owner_approval"})
    assert sra.main([]) == 0


def test_cli_reports_provider_errors(monkeypatch) -> None:
    def boom(choice):
        raise sra.SelfRepairError("no provider")
    monkeypatch.setattr(sra, "configured_provider", boom)
    with pytest.raises(SystemExit):
        sra.main([])


def _edits(*items, **extra):
    return {"edits": [dict(zip(("path", "old_text", "new_text"), it)) for it in items],
            "summary": "s", "rationale": "r", "risks": "k", "rollback": "b", **extra}


def test_compile_edits_validation(tmp_path: Path) -> None:
    rel = "src/solaceo_autonomous/alpha.py"
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_text("a = 1\nb = 1\n")
    sel = [rel]
    with pytest.raises(sra.SelfRepairError, match="schema"):
        sra._compile_edits_to_patch(tmp_path, {"edits": []}, sel)
    with pytest.raises(sra.SelfRepairError, match="1 to 10"):
        sra._compile_edits_to_patch(tmp_path, _edits(), sel)
    bad_item = _edits((rel, "a", "b"))
    bad_item["edits"][0]["extra"] = 1
    with pytest.raises(sra.SelfRepairError, match="path, old_text"):
        sra._compile_edits_to_patch(tmp_path, bad_item, sel)
    with pytest.raises(sra.SelfRepairError, match="must be strings"):
        sra._compile_edits_to_patch(tmp_path, _edits((rel, 1, "b")), sel)
    with pytest.raises(sra.SelfRepairError, match="protected"):
        sra._compile_edits_to_patch(tmp_path, _edits(("docs/governance/x.md", "a", "b")), sel)
    with pytest.raises(sra.SelfRepairError, match="selected files"):
        sra._compile_edits_to_patch(tmp_path, _edits(("src/solaceo_autonomous/zz1.py", "", "x"),
                                                     ("src/solaceo_autonomous/zz2.py", "", "y")), sel)
    assert "1 times" not in (sra._compile_edits_to_patch(tmp_path, _edits((rel, "= 1", "= 2")), sel)[1] or "")
    assert "matched 2 times" in sra._compile_edits_to_patch(tmp_path, _edits((rel, "= 1", "= 2")), sel)[1]
    assert "non-empty old_text" in sra._compile_edits_to_patch(tmp_path, _edits((rel, "a = 1", "a = 1")), sel)[1]
    new = "src/solaceo_autonomous/brand_new_mod.py"
    assert "single edit" in sra._compile_edits_to_patch(tmp_path, _edits((new, "x", "y")), sel)[1]
    patch, err = sra._compile_edits_to_patch(tmp_path, _edits((new, "", "VALUE = 3")), sel)
    assert err is None and "new file mode" in patch["patch"] and patch["patch"].endswith("+VALUE = 3\n")
    patch, err = sra._compile_edits_to_patch(tmp_path, _edits((rel, "a = 1", "a = 2")), sel)
    assert err is None and "-a = 1" in patch["patch"]


def test_compile_edits_rejects_symlinks(tmp_path: Path) -> None:
    rel = "src/solaceo_autonomous/alpha.py"
    target = tmp_path / "real.py"
    target.write_text("a = 1\n")
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).symlink_to(target)
    with pytest.raises(sra.SelfRepairError, match="symlink"):
        sra._compile_edits_to_patch(tmp_path, _edits((rel, "a = 1", "a = 2")), [rel])


def test_realign_hunk_headers_edges(tmp_path: Path) -> None:
    rel = "src/solaceo_autonomous/alpha.py"
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_text("def a():\n    return 1\n\n\ndef b():\n    return 2\n")
    head = f"diff --git a/{rel} b/{rel}\n--- a/{rel}\n+++ b/{rel}\n"
    good = head + "@@ -9,2 +9,2 @@\n def b():\n-    return 2\n+    return 3\n"
    fixed = sra._realign_hunk_headers(tmp_path, good)
    assert fixed is not None and "@@ -5,2 +5,2 @@" in fixed
    exact = head + "@@ -5,2 +5,2 @@\n def b():\n-    return 2\n+    return 3\n"
    assert sra._realign_hunk_headers(tmp_path, exact) is None  # nothing to change
    renamed = f"diff --git a/{rel} b/x.py\n--- a/{rel}\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n"
    assert sra._realign_hunk_headers(tmp_path, renamed) is None
    missing = "diff --git a/nope.py b/nope.py\n--- a/nope.py\n+++ b/nope.py\n@@ -1 +1 @@\n-a\n+b\n"
    assert sra._realign_hunk_headers(tmp_path, missing) is None
    garbage = head + "@@ -1,1 +1,1 @@\n?? not a diff line\n"
    assert sra._realign_hunk_headers(tmp_path, garbage) is None
    unmatched = head + "@@ -1,1 +1,1 @@\n-nothing like this\n+x\n"
    assert sra._realign_hunk_headers(tmp_path, unmatched) is None
    collapsed = head + "@@ -1,6 +1,6 @@\n def a():\n     return 1\n\n def b():\n-    return 2\n+    return 3\n"
    assert sra._realign_hunk_headers(tmp_path, collapsed) is not None
    created = f"diff --git a/{rel} b/{rel}\n--- /dev/null\n+++ b/{rel}\n@@ -0,0 +1 @@\n+x\n"
    assert sra._realign_hunk_headers(tmp_path, created) is None


def test_candidate_catalog_lists_only_allowed_paths(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_ok.py").write_text("")
    (tmp_path / "tests" / "test_policy_x.py").write_text("")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "NOTES.md").write_text("# Title\nbody\n## Part\n")
    monkeypatch.setattr(sra, "build_self_model", lambda: {"knowledge_index": {"python_modules": {
        "src/solaceo_autonomous/spelling.py": {"top_level_symbols": ["correct"]},
        "src/solaceo_autonomous/policy_engine.py": {"top_level_symbols": ["x"]}}}})
    catalog = sra.candidate_catalog(tmp_path)
    assert catalog == {"src/solaceo_autonomous/spelling.py": ["correct"], "tests/test_ok.py": [],
                       "docs/NOTES.md": ["Title", "Part"]}

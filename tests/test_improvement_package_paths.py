"""Patch path and diff-shape rules of improvement_package (pure checks, nothing is applied)."""
from __future__ import annotations

from pathlib import Path

import pytest

from solaceo_autonomous import improvement_package as ip


@pytest.mark.parametrize("path", [
    "", "a\\b", "src/ünïcode.py", "/src/x.py", "src/../x.py", "README.md", "scripts/x.py",
    "src/solaceo_sandbox/x.py", "src/solaceo_autonomous/kernel_x.py", "src/solaceo_autonomous/.env.local",
    "src/solaceo_autonomous/my_policy.py", "docs/governance/x.md", "docs/reports/x.md",
    "src/solaceo_autonomous/datasets/x.jsonl", "src/solaceo_autonomous/runs/x.json",
])
def test_rejected_paths(tmp_path: Path, path: str) -> None:
    with pytest.raises(ip.ImprovementPackageError):
        ip._validate_path(tmp_path, path)


def test_allowed_path_and_symlink_refusal(tmp_path: Path) -> None:
    assert ip._validate_path(tmp_path, "src/solaceo_autonomous/spelling.py") == "src/solaceo_autonomous/spelling.py"
    (tmp_path / "docs").mkdir()
    (tmp_path / "real").mkdir()
    (tmp_path / "docs" / "linked").symlink_to(tmp_path / "real")
    with pytest.raises(ip.ImprovementPackageError, match="symlink"):
        ip._validate_path(tmp_path, "docs/linked/notes.md")


P = "src/solaceo_autonomous/spelling.py"
HEAD = f"diff --git a/{P} b/{P}\n--- a/{P}\n+++ b/{P}\n"


@pytest.mark.parametrize("patch, message", [
    ("", "between 1 byte"),
    ("x\x00", "NUL"),
    (HEAD + "@@ -1 +1 @@\n-a\n+b\nGIT binary patch\n", "Binary"),
    (f"diff --git a/{P} b/other.py\n", "Renames"),
    (HEAD + "rename from x\n", "Renames and copies"),
    (HEAD + "old mode 100644\n", "mode changes"),
    (HEAD + "new file mode 100755\n", "non-executable file additions"),
    (HEAD + "deleted file mode 100755\n", "non-executable file deletions"),
    ("random preamble\n" + HEAD, "standard Git"),
    (f"diff --git a/{P} b/{P}\n--- a/x\n", "source header"),
    (f"diff --git a/{P} b/{P}\n--- a/{P}\n+++ b/x\n", "destination header"),
    (f"diff --git a/{P} b/{P}\n--- a/{P}\n" + HEAD, "must have --- and"),
    (f"diff --git a/{P} b/{P}\n--- a/{P}\n", "must have --- and"),
    (HEAD + "@@ -1 +1 @@\n-a\n+b\n" + HEAD + "@@ -1 +1 @@\n-a\n+b\n", "unique permitted"),
    (HEAD, "no file-content"),
])
def test_patch_shape_rules(tmp_path: Path, patch: str, message: str) -> None:
    with pytest.raises(ip.ImprovementPackageError, match=message):
        ip._patch_paths(tmp_path, patch)


def test_target_hashes(tmp_path: Path) -> None:
    (tmp_path / "f.txt").write_text("x")
    (tmp_path / "d").mkdir()
    (tmp_path / "l.txt").symlink_to(tmp_path / "f.txt")
    assert ip._target_file_hashes(tmp_path, ["missing.txt"]) == {"missing.txt": None}
    with pytest.raises(ip.ImprovementPackageError, match="not a regular file"):
        ip._target_file_hashes(tmp_path, ["d"])
    with pytest.raises(ip.ImprovementPackageError, match="symlink"):
        ip._target_file_hashes(tmp_path, ["l.txt"])
    with pytest.raises(ip.ImprovementPackageError, match="differs"):
        ip._verify_target_file_hashes(tmp_path, {"f.txt": "0" * 64})


def test_package_object_and_git_guards(tmp_path: Path) -> None:
    with pytest.raises(ip.ImprovementPackageError, match="JSON object"):
        ip._validate_package([], tmp_path)
    with pytest.raises(ip.ImprovementPackageError, match="Git command failed"):
        ip._git(tmp_path, ["rev-parse", "HEAD"])
    with pytest.raises(ip.ImprovementPackageError, match="schema validation"):
        ip._schema_validate({"patch": "x"})


def test_cli_create_input_guards(tmp_path: Path, capsys) -> None:
    patch = tmp_path / "p.diff"
    meta = tmp_path / "m.json"
    val = tmp_path / "v.json"
    args = ["create", "--patch", str(patch), "--metadata", str(meta), "--validation", str(val), "--repo", str(tmp_path)]
    assert ip.main(args) == 2
    assert "regular file" in capsys.readouterr().err
    patch.write_text(HEAD + "@@ -1 +1 @@\n-a\n+b\n")
    meta.write_text("{bad")
    val.write_text("{}")
    assert ip.main(args) == 2
    assert "Could not read create inputs" in capsys.readouterr().err

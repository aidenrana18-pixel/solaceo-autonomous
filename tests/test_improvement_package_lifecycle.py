"""Additional offline contract coverage for package creation and validation."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from solaceo_autonomous import improvement_package as ip


PATCH = (
    "diff --git a/src/solaceo_autonomous/sample.py b/src/solaceo_autonomous/sample.py\n"
    "--- a/src/solaceo_autonomous/sample.py\n"
    "+++ b/src/solaceo_autonomous/sample.py\n"
    "@@ -1 +1 @@\n"
    "-VALUE = 1\n"
    "+VALUE = 2\n"
)


def _metadata() -> dict[str, object]:
    return {
        "summary": "A valid isolated package summary.",
        "rationale": "This fixture exercises package metadata normalization.",
        "evidence": ["Synthetic fixture evidence"],
        "risks": ["The fixture changes one temporary file."],
        "rollback": "Restore the original fixture source line.",
    }


def _validation() -> dict[str, object]:
    digest = "a" * 64
    return {
        "status": "passed",
        "checks": [{"name": "unit check", "status": "passed", "details": "Passed."}],
        "archive_sha256": digest,
        "base_sha256": digest,
    }


def _valid_diff(path: str = "src/solaceo_autonomous/sample.py") -> str:
    return (
        f"diff --git a/{path} b/{path}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        "@@ -1 +1 @@\n-old\n+new\n"
    )


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda value: value.pop("rollback"), "exactly summary, rationale, evidence, risks, and rollback"),
        (lambda value: value.update(extra="no"), "exactly summary, rationale, evidence, risks, and rollback"),
        (lambda value: value.update(summary="short"), "summary must contain"),
        (lambda value: value.update(rationale="tiny"), "rationale must contain"),
        (lambda value: value.update(rollback="brief"), "rollback must contain"),
        (lambda value: value.update(evidence="not a list"), "evidence must be a list"),
        (lambda value: value.update(evidence=["  "]), "evidence contains an invalid entry"),
        (lambda value: value.update(evidence=["e" * 1001]), "evidence contains an invalid entry"),
        (lambda value: value.update(evidence=["e"] * 101), "evidence must be a list"),
        (lambda value: value.update(risks=[]), "risks must be a list"),
        (lambda value: value.update(risks=[""]), "risks contains an invalid entry"),
        (lambda value: value.update(risks=["r" * 2001]), "risks contains an invalid entry"),
    ],
)
def test_metadata_contract_rejects_malformed_fields(change, message: str) -> None:
    metadata = _metadata()
    change(metadata)

    with pytest.raises(ip.ImprovementPackageError, match=message):
        ip._validate_metadata(metadata)


def test_metadata_contract_strips_accepted_text() -> None:
    metadata = _metadata()
    metadata["summary"] = "  A valid isolated package summary.  "
    metadata["evidence"] = ["  Synthetic fixture evidence  "]
    metadata["risks"] = ["  The fixture changes one temporary file.  "]

    clean = ip._validate_metadata(metadata)

    assert clean["summary"] == "A valid isolated package summary."
    assert clean["evidence"] == ["Synthetic fixture evidence"]
    assert clean["risks"] == ["The fixture changes one temporary file."]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda value: value.pop("checks"), "include status and checks"),
        (lambda value: value.update(extra="field"), "unsupported fields"),
        (lambda value: value.update(status="unknown"), "status must be passed, failed, or not_run"),
        (lambda value: value.update(checks="not a list"), "checks must be a list"),
        (lambda value: value.update(checks=[{"name": "n", "status": "passed"}]), "requires name, status, and details"),
        (lambda value: value.update(checks=[{"name": " ", "status": "passed", "details": "ok"}]), "check name is invalid"),
        (lambda value: value.update(checks=[{"name": "n", "status": "unknown", "details": "ok"}]), "check status is invalid"),
        (lambda value: value.update(checks=[{"name": "n", "status": "passed", "details": 3}]), "check details are invalid"),
        (lambda value: value.update(checks=[{"name": "n", "status": "passed", "details": "d" * 2001}]), "check details are invalid"),
        (lambda value: value.update(status="passed", checks=[]), "must list at least one passed check"),
        (
            lambda value: value.update(status="passed", checks=[{"name": "n", "status": "failed", "details": "no"}]),
            "cannot pass when any listed check did not pass",
        ),
        (lambda value: value.update(runner=3), "validation runner is invalid"),
        (lambda value: value.update(run_id="x" * 129), "validation run_id is invalid"),
        (lambda value: value.update(report_sha256="F" * 64), "validation report_sha256 is invalid"),
        (lambda value: value.update(archive_sha256="not-a-digest"), "validation archive_sha256 is invalid"),
        (lambda value: value.pop("base_sha256"), "must bind both archive_sha256 and base_sha256"),
    ],
)
def test_validation_contract_rejects_inconsistent_or_malformed_reports(change, message: str) -> None:
    validation = _validation()
    change(validation)

    with pytest.raises(ip.ImprovementPackageError, match=message):
        ip._validate_validation(validation)


def test_validation_contract_preserves_optional_provenance_fields() -> None:
    validation = _validation()
    validation.update(runner="  isolated-runner  ", run_id=" run-42 ", report_sha256="b" * 64)

    clean = ip._validate_validation(validation)

    assert clean["runner"] == "  isolated-runner  "
    assert clean["run_id"] == " run-42 "
    assert clean["report_sha256"] == "b" * 64


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ("", "between 1 byte"),
        ("GIT binary patch", "Binary or NUL-containing"),
        ("Binary files a/src/x.py and b/src/x.py differ", "Binary or NUL-containing"),
        ("\x00", "Binary or NUL-containing"),
        ("not a git diff", "standard Git unified-diff format"),
        (_valid_diff().replace("diff --git a/src/solaceo_autonomous/sample.py b/src/solaceo_autonomous/sample.py", "diff --git a/src/solaceo_autonomous/sample.py b/src/elsewhere.py"), "Renames, quoted paths"),
        (_valid_diff().replace("--- a/src/solaceo_autonomous/sample.py", "--- a/src/elsewhere.py"), "Diff source header"),
        (_valid_diff().replace("+++ b/src/solaceo_autonomous/sample.py", "+++ b/src/elsewhere.py"), "Diff destination header"),
        (_valid_diff().replace("@@ -1 +1 @@\n-old\n+new\n", "-old\n+new\n"), "no file-content or file-add/delete"),
        (_valid_diff() + _valid_diff(), "1 to 200 unique permitted files"),
        (_valid_diff().replace("diff --git", "diff --git", 1).replace("--- a/src/solaceo_autonomous/sample.py\n", "rename from sample.py\n--- a/src/solaceo_autonomous/sample.py\n"), "Renames and copies"),
        (_valid_diff().replace("--- a/src/solaceo_autonomous/sample.py\n", "old mode 100644\n--- a/src/solaceo_autonomous/sample.py\n"), "File mode changes"),
        (_valid_diff().replace("--- a/src/solaceo_autonomous/sample.py\n", "new file mode 100755\n--- a/src/solaceo_autonomous/sample.py\n"), "Only regular non-executable file additions"),
    ],
)
def test_patch_parser_rejects_malformed_or_unsupported_diff_forms(
    tmp_path: Path, patch: str, message: str,
) -> None:
    with pytest.raises(ip.ImprovementPackageError, match=message):
        ip._patch_paths(tmp_path, patch)


def test_patch_parser_rejects_symlink_path_components(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    external = tmp_path / "external"
    external.mkdir()
    (src / "solaceo_autonomous").symlink_to(external, target_is_directory=True)

    with pytest.raises(ip.ImprovementPackageError, match="traverses a symlink"):
        ip._patch_paths(tmp_path, PATCH)


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("../outside.py", "simple ASCII path characters|normalized repository-relative"),
        ("src/../outside.py", "normalized repository-relative"),
        ("src\\sample.py", "Patch path is invalid"),
        ("README.md", "under src/, docs/, or tests/"),
    ],
)
def test_path_validator_rejects_non_normalized_or_out_of_scope_paths(
    tmp_path: Path, path: str, message: str,
) -> None:
    with pytest.raises(ip.ImprovementPackageError, match=message):
        ip._validate_path(tmp_path, path)


def test_repo_root_rejects_symlinks_nested_directories_and_non_git_directories(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    link = tmp_path / "plain-link"
    link.symlink_to(plain, target_is_directory=True)

    with pytest.raises(ip.ImprovementPackageError, match="real directory, not a symlink"):
        ip._repo_root(link)
    with pytest.raises(ip.ImprovementPackageError, match="Git command failed"):
        ip._repo_root(plain)

    repo = tmp_path / "repo"
    nested = repo / "nested"
    nested.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    assert ip._repo_root(repo) == repo.resolve()
    with pytest.raises(ip.ImprovementPackageError, match="must be the Git worktree root"):
        ip._repo_root(nested)


def test_source_snapshot_ignores_generated_data_but_refuses_symlinks(tmp_path: Path) -> None:
    (tmp_path / "src" / "solaceo_autonomous").mkdir(parents=True)
    sample = tmp_path / "src" / "solaceo_autonomous" / "sample.py"
    sample.write_text("VALUE = 1\n", encoding="utf-8")
    dataset_dir = tmp_path / "src" / "solaceo_autonomous" / "datasets"
    dataset_dir.mkdir()
    generated = dataset_dir / "ignored.jsonl"
    generated.write_text("one\n", encoding="utf-8")

    first = ip._source_snapshot_sha256(tmp_path)
    generated.write_text("two\n", encoding="utf-8")
    assert ip._source_snapshot_sha256(tmp_path) == first
    sample.write_text("VALUE = 2\n", encoding="utf-8")
    assert ip._source_snapshot_sha256(tmp_path) != first

    link = tmp_path / "docs"
    link.mkdir()
    (link / "external.md").symlink_to(sample)
    with pytest.raises(ip.ImprovementPackageError, match="Source snapshot contains a symlink"):
        ip._source_snapshot_sha256(tmp_path)


def test_validate_reports_stale_source_archive_as_not_applicable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Package creation itself is exercised in the companion package gate contract.
    # Here use a tiny initialized Git repo so the source archive comparison can be
    # varied independently from the stored package digest and touched-file hashes.
    repo = tmp_path / "repo"
    target = repo / "src" / "solaceo_autonomous" / "sample.py"
    target.parent.mkdir(parents=True)
    target.write_text("VALUE = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Package Test"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "fixture"], cwd=repo, check=True)
    target.write_text("VALUE = 2\n", encoding="utf-8")
    patch = subprocess.run(
        ["git", "diff", "--", "src/solaceo_autonomous/sample.py"], cwd=repo,
        check=True, capture_output=True, text=True,
    ).stdout
    target.write_text("VALUE = 1\n", encoding="utf-8")
    source_hash = ip._source_snapshot_sha256(repo)
    archive_hash = "c" * 64
    monkeypatch.setattr(ip, "_current_candidate_archive_sha256", lambda _root: archive_hash)
    created = ip.create_package(
        repo,
        patch,
        _metadata(),
        {
            "status": "passed",
            "checks": [{"name": "fixture", "status": "passed", "details": "ok"}],
            "archive_sha256": archive_hash,
            "base_sha256": source_hash,
        },
    )
    package_path = Path(str(created["package_path"]))
    monkeypatch.setattr(ip, "_current_candidate_archive_sha256", lambda _root: "d" * 64)

    report = ip.validate_package(repo, package_path)

    assert report["valid"] is True
    assert report["source_archive_is_current"] is False
    assert report["applicable"] is False


def test_not_run_validation_creates_review_only_package_without_approval_readiness(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    target = repo / "src" / "solaceo_autonomous" / "sample.py"
    target.parent.mkdir(parents=True)
    target.write_text("old\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Package Test"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "fixture"], cwd=repo, check=True)
    target.write_text("new\n", encoding="utf-8")
    patch = subprocess.run(
        ["git", "diff", "--", "src/solaceo_autonomous/sample.py"], cwd=repo,
        check=True, capture_output=True, text=True,
    ).stdout
    target.write_text("old\n", encoding="utf-8")

    created = ip.create_package(
        repo, patch, _metadata(), {"status": "not_run", "checks": []}
    )
    report = ip.validate_package(repo, Path(str(created["package_path"])))

    assert report["valid"] is True
    assert report["approval_ready"] is False
    assert report["applicable"] is False
    assert report["source_snapshot_sha256"] == ip._source_snapshot_sha256(repo)

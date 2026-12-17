"""Contract tests for explicit improvement package approval in disposable repos."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from solaceo_autonomous import improvement_package as ip


def _git(repo_root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=repo_root, check=True,
        capture_output=True, text=True,
    )
    return result.stdout


def _repo(tmp_path: Path) -> tuple[Path, Path]:
    """Make a tiny Git checkout whose only package target is a temporary source file."""
    repo_root = tmp_path / "package-gate-repo"
    target = repo_root / "src" / "solaceo_autonomous" / "sample.py"
    target.parent.mkdir(parents=True)
    target.write_text("VALUE = 1\n", encoding="utf-8")
    (repo_root / "README.md").write_text("Disposable package gate fixture.\n", encoding="utf-8")
    _git(repo_root, "init", "-q")
    _git(repo_root, "config", "user.email", "fixture@example.invalid")
    _git(repo_root, "config", "user.name", "Package Gate Fixture")
    _git(repo_root, "add", "README.md", "src/solaceo_autonomous/sample.py")
    _git(repo_root, "commit", "-m", "initial package gate fixture")
    return repo_root, target


def _patch(
    repo_root: Path,
    target: Path,
    changed_text: str = "VALUE = 2\n",
    relative_path: str = "src/solaceo_autonomous/sample.py",
) -> str:
    target.write_text(changed_text, encoding="utf-8")
    patch_text = _git(repo_root, "diff", "--", relative_path)
    target.write_text("VALUE = 1\n", encoding="utf-8")
    return patch_text


def _metadata() -> dict[str, object]:
    return {
        "summary": "A verified sample package change.",
        "rationale": "This fixture exercises the explicit approval boundary.",
        "evidence": ["Synthetic fixture evidence"],
        "risks": ["One temporary source file changes."],
        "rollback": "Restore the original source line.",
    }


def _validation(repo_root: Path) -> dict[str, object]:
    return {
        "status": "passed",
        "checks": [{"name": "fixture check", "status": "passed", "details": "Passed."}],
        "archive_sha256": ip._current_candidate_archive_sha256(repo_root),
        "base_sha256": ip._source_snapshot_sha256(repo_root),
    }


def _create(repo_root: Path, target: Path) -> tuple[Path, dict[str, object]]:
    created = ip.create_package(repo_root, _patch(repo_root, target), _metadata(), _validation(repo_root))
    package_path = Path(str(created["package_path"]))
    package = json.loads(package_path.read_text(encoding="utf-8"))
    return package_path, package


def test_exact_digest_package_validates_and_applies_in_disposable_repo(tmp_path: Path) -> None:
    repo_root, target = _repo(tmp_path)
    package_path, package = _create(repo_root, target)

    before = ip.validate_package(repo_root, package_path)
    assert before["valid"] is True
    assert before["applicable"] is True
    assert before["patch_sha256"] == package["patch_sha256"]
    assert before["package_sha256"] == package["package_sha256"]

    applied = ip.apply_package(repo_root, package_path, str(package["patch_sha256"]))

    assert applied["applied"] is True
    assert target.read_text(encoding="utf-8") == "VALUE = 2\n"
    approval_path = Path(str(applied["approval_record"]))
    approval = json.loads(approval_path.read_text(encoding="utf-8"))
    assert approval["package_id"] == package["package_id"]
    assert approval["package_sha256"] == package["package_sha256"]
    assert approval["patch_sha256"] == package["patch_sha256"]
    assert approval["approved_digest"] == package["patch_sha256"]
    assert approval["apply_status"] == "approved_and_applied"
    assert approval["committed"] is False
    assert approval["pushed"] is False
    assert approval["deployed"] is False


def test_wrong_approval_digest_refuses_without_applying(tmp_path: Path) -> None:
    repo_root, target = _repo(tmp_path)
    package_path, package = _create(repo_root, target)
    wrong_digest = "0" * 64
    assert wrong_digest != package["patch_sha256"]

    with pytest.raises(ip.ImprovementPackageError, match="Approval digest does not match"):
        ip.apply_package(repo_root, package_path, wrong_digest)

    assert target.read_text(encoding="utf-8") == "VALUE = 1\n"
    assert not (repo_root / ip.APPROVAL_DIR_NAME).exists()


def test_stale_base_refuses_even_with_exact_patch_digest(tmp_path: Path) -> None:
    repo_root, target = _repo(tmp_path)
    package_path, package = _create(repo_root, target)
    (repo_root / "README.md").write_text("A later commit makes this package stale.\n", encoding="utf-8")
    _git(repo_root, "add", "README.md")
    _git(repo_root, "commit", "-m", "advance base after package creation")

    with pytest.raises(ip.ImprovementPackageError, match="HEAD changed since this package was created"):
        ip.apply_package(repo_root, package_path, str(package["patch_sha256"]))

    assert target.read_text(encoding="utf-8") == "VALUE = 1\n"
    assert not (repo_root / ip.APPROVAL_DIR_NAME).exists()


def test_failed_validation_cannot_be_applied(tmp_path: Path) -> None:
    repo_root, target = _repo(tmp_path)
    validation = _validation(repo_root)
    validation["status"] = "failed"
    validation["checks"] = [{"name": "fixture check", "status": "failed", "details": "Failed."}]
    created = ip.create_package(repo_root, _patch(repo_root, target), _metadata(), validation)
    package_path = Path(str(created["package_path"]))

    with pytest.raises(ip.ImprovementPackageError, match="Only packages with passed validation"):
        ip.apply_package(repo_root, package_path, str(created["patch_sha256"]))

    assert target.read_text(encoding="utf-8") == "VALUE = 1\n"
    assert not (repo_root / ip.APPROVAL_DIR_NAME).exists()


def test_existing_approval_record_blocks_duplicate_application(tmp_path: Path) -> None:
    repo_root, target = _repo(tmp_path)
    package_path, package = _create(repo_root, target)
    ip.apply_package(repo_root, package_path, str(package["patch_sha256"]))

    # Restore the exact reviewed base in this disposable repository so the duplicate
    # record check is reached without changing HEAD or the archived source snapshot.
    target.write_text("VALUE = 1\n", encoding="utf-8")
    with pytest.raises(ip.ImprovementPackageError, match="Approval record already exists"):
        ip.apply_package(repo_root, package_path, str(package["patch_sha256"]))


def test_broken_symlink_approval_record_blocks_duplicate_application(tmp_path: Path) -> None:
    repo_root, target = _repo(tmp_path)
    package_path, package = _create(repo_root, target)
    approvals = repo_root / ip.APPROVAL_DIR_NAME
    approvals.mkdir(mode=0o700)
    (approvals / f"{package['package_id']}.json").symlink_to(tmp_path / "missing-approval.json")

    with pytest.raises(ip.ImprovementPackageError, match="Approval record already exists"):
        ip.apply_package(repo_root, package_path, str(package["patch_sha256"]))

    assert target.read_text(encoding="utf-8") == "VALUE = 1\n"
    assert list(approvals.glob(".incoming-*")) == []


@pytest.mark.parametrize(
    ("tamper", "message"),
    [
        ("patch_text", "Patch digest does not match"),
        ("package_contents", "Package digest does not match"),
        ("malformed_hash", "Package schema validation failed"),
        ("missing_schema_field", "Package schema validation failed"),
    ],
)
def test_validate_rejects_tampered_package_hashes_and_schema(
    tmp_path: Path, tamper: str, message: str,
) -> None:
    repo_root, target = _repo(tmp_path)
    package_path, package = _create(repo_root, target)
    if tamper == "patch_text":
        package["patch"] += "# changed after packaging\n"
    elif tamper == "package_contents":
        package["summary"] = "Tampered package content after hashing."
    elif tamper == "malformed_hash":
        package["patch_sha256"] = "not-a-sha256"
    else:
        package.pop("changed_paths")
    package_path.write_text(json.dumps(package), encoding="utf-8")

    with pytest.raises(ip.ImprovementPackageError, match=message):
        ip.validate_package(repo_root, package_path)


@pytest.mark.parametrize("raw_package", ["{truncated", "[]", "null"])
def test_validate_rejects_non_json_or_non_object_package_input(
    tmp_path: Path, raw_package: str,
) -> None:
    repo_root, _target = _repo(tmp_path)
    package_path = tmp_path / "bad-package.json"
    package_path.write_text(raw_package, encoding="utf-8")

    with pytest.raises(ip.ImprovementPackageError, match="valid UTF-8 JSON|JSON object"):
        ip.validate_package(repo_root, package_path)


def test_validate_marks_changed_target_hash_as_not_applicable_and_apply_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_root, target = _repo(tmp_path)
    package_path, package = _create(repo_root, target)
    target.write_text("VALUE = 3\n", encoding="utf-8")

    report = ip.validate_package(repo_root, package_path)
    assert report["valid"] is True
    assert report["applicable"] is False
    assert report["targets_match_archived_snapshot"] is False

    # Keep the archive precondition fixed so this test specifically reaches the
    # touched-file hash guard in apply_package.
    monkeypatch.setattr(
        ip, "_current_candidate_archive_sha256",
        lambda _root: str(package["candidate_archive_sha256"]),
    )
    with pytest.raises(ip.ImprovementPackageError, match="Touched file differs"):
        ip.apply_package(repo_root, package_path, str(package["patch_sha256"]))

    assert target.read_text(encoding="utf-8") == "VALUE = 3\n"
    assert not (repo_root / ip.APPROVAL_DIR_NAME).exists()


def test_validate_rejects_package_symlink(tmp_path: Path) -> None:
    repo_root, target = _repo(tmp_path)
    package_path, _package = _create(repo_root, target)
    package_link = tmp_path / "package-link.json"
    package_link.symlink_to(package_path)

    with pytest.raises(ip.ImprovementPackageError, match="regular file under the 4.5 MiB limit"):
        ip.validate_package(repo_root, package_link)


@pytest.mark.parametrize("approval_dir_kind", ["symlink", "permissions"])
def test_apply_rejects_unsafe_approval_directory(
    tmp_path: Path, approval_dir_kind: str,
) -> None:
    repo_root, target = _repo(tmp_path)
    package_path, package = _create(repo_root, target)
    approvals = repo_root / ip.APPROVAL_DIR_NAME
    if approval_dir_kind == "symlink":
        external_approvals = tmp_path / "external-approvals"
        external_approvals.mkdir(mode=0o700)
        approvals.symlink_to(external_approvals, target_is_directory=True)
        expected = "cannot be a symlink"
    else:
        approvals.mkdir(mode=0o700)
        approvals.chmod(0o755)
        expected = "permissions must exclude"

    with pytest.raises(ip.ImprovementPackageError, match=expected):
        ip.apply_package(repo_root, package_path, str(package["patch_sha256"]))

    assert target.read_text(encoding="utf-8") == "VALUE = 1\n"


def test_create_rejects_insecure_package_directory_permissions(tmp_path: Path) -> None:
    repo_root, target = _repo(tmp_path)
    package_dir = repo_root / "improvement_packages"
    package_dir.mkdir(mode=0o700)
    package_dir.chmod(0o755)

    with pytest.raises(ip.ImprovementPackageError, match="Package directory permissions"):
        ip.create_package(
            repo_root,
            _patch(repo_root, target),
            _metadata(),
            _validation(repo_root),
        )

    assert list(package_dir.iterdir()) == []


def test_apply_patch_failure_removes_temporary_approval_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_root, target = _repo(tmp_path)
    package_path, package = _create(repo_root, target)
    real_run = subprocess.run

    def fail_actual_apply(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        if args[:3] == ["git", "apply", "--whitespace=error"]:
            return subprocess.CompletedProcess(args, 1, b"", b"simulated apply refusal")
        return real_run(args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(ip.subprocess, "run", fail_actual_apply)

    with pytest.raises(ip.ImprovementPackageError, match="Patch application failed: simulated apply refusal"):
        ip.apply_package(repo_root, package_path, str(package["patch_sha256"]))

    approvals = repo_root / ip.APPROVAL_DIR_NAME
    assert target.read_text(encoding="utf-8") == "VALUE = 1\n"
    assert not (approvals / f"{package['package_id']}.json").exists()
    assert list(approvals.iterdir()) == []


def test_package_cli_validate_and_apply_dispatch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo_root, target = _repo(tmp_path)
    package_path, package = _create(repo_root, target)

    validate_code = ip.main(["validate", str(package_path), "--repo", str(repo_root)])
    validation_output = json.loads(capsys.readouterr().out)
    assert validate_code == 0
    assert validation_output["valid"] is True
    assert validation_output["applicable"] is True

    apply_code = ip.main([
        "apply", str(package_path), "--approve-sha256", str(package["patch_sha256"]),
        "--repo", str(repo_root),
    ])
    apply_output = json.loads(capsys.readouterr().out)
    assert apply_code == 0
    assert apply_output["applied"] is True
    assert target.read_text(encoding="utf-8") == "VALUE = 2\n"


def test_protected_path_is_rejected_while_creating_package(tmp_path: Path) -> None:
    repo_root, _target = _repo(tmp_path)
    protected_target = repo_root / "src" / "solaceo_autonomous" / "agent_brain.py"
    protected_target.write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo_root, "add", "src/solaceo_autonomous/agent_brain.py")
    _git(repo_root, "commit", "-m", "add protected fixture target")
    patch_text = _patch(
        repo_root,
        protected_target,
        "VALUE = 2\n",
        "src/solaceo_autonomous/agent_brain.py",
    )

    with pytest.raises(ip.ImprovementPackageError, match="protected"):
        ip.create_package(repo_root, patch_text, _metadata(), _validation(repo_root))

    assert protected_target.read_text(encoding="utf-8") == "VALUE = 1\n"
    assert not (repo_root / "improvement_packages").exists()

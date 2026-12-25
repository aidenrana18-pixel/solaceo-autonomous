"""Taking an adopted change back: rehearsed before it is applied, exact afterwards, refused when it would hide other work."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from solaceo_autonomous import improvement_package as ip

FILE = "src/solaceo_autonomous/sample.py"
PATCH = (f"diff --git a/{FILE} b/{FILE}\n--- a/{FILE}\n+++ b/{FILE}\n@@ -1 +1 @@\n-VALUE = 1\n+VALUE = 2\n"
         "diff --git a/docs/new.md b/docs/new.md\nnew file mode 100644\n--- /dev/null\n+++ b/docs/new.md\n@@ -0,0 +1 @@\n+Two.\n")


@pytest.fixture
def adopted(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "repo"
    (root / FILE).parent.mkdir(parents=True)
    (root / "docs").mkdir()
    (root / FILE).write_text("VALUE = 1\n")
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "start"]):
        subprocess.run(["git", *args], cwd=root, check=True)
    made = ip.create_package(root, PATCH, {"summary": "A small change to a sample.", "rationale": "It shows that rollback works.", "evidence": [], "risks": ["None known."],
                                           "rollback": "Use the rollback command."},
                             {"status": "passed", "checks": [{"name": "c", "status": "passed", "details": ""}], "base_sha256": "a" * 64,
                              "archive_sha256": ip._current_candidate_archive_sha256(root)})
    path = Path(made["package_path"])
    with pytest.raises(ip.ImprovementPackageError, match="was not applied here"):
        ip.rollback_package(root, path)
    ip.apply_package(root, path, made["patch_sha256"])
    assert (root / FILE).read_text() == "VALUE = 2\n" and (root / "docs/new.md").exists()
    return root, path


def test_rollback_gives_the_original_files_once(adopted: tuple[Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    root, path = adopted
    assert ip.main(["rollback", str(path), "--repo", str(root)]) == 0
    assert json.loads(capsys.readouterr().out)["rolled_back"] is True
    assert (root / FILE).read_text() == "VALUE = 1\n" and not (root / "docs/new.md").exists()
    with pytest.raises(ip.ImprovementPackageError, match="already been rolled back"):
        ip.rollback_package(root, path)


def test_rollback_does_not_run_over_later_work(adopted: tuple[Path, Path]) -> None:
    root, path = adopted
    (root / FILE).write_text("VALUE = 2\nOTHER = 3\n")
    with pytest.raises(ip.ImprovementPackageError, match="changed since"):
        ip.rollback_package(root, path)
    assert (root / FILE).read_text() == "VALUE = 2\nOTHER = 3\n"


@pytest.mark.parametrize(("change", "words"), [({"package_sha256": "0" * 64}, "another package"), ({"applied_file_hashes": None}, "changed since")])
def test_rollback_needs_the_record_of_this_package(adopted: tuple[Path, Path], change: dict, words: str) -> None:
    root, path = adopted
    record = next((root / ip.APPROVAL_DIR_NAME).glob("*.json"))
    record.write_text(json.dumps(json.loads(record.read_text()) | change))
    with pytest.raises(ip.ImprovementPackageError, match=words):
        ip.rollback_package(root, path)
    record.write_text("{}")
    with pytest.raises(ip.ImprovementPackageError, match="unreadable"):
        ip.rollback_package(root, path)


def test_a_rollback_that_fails_in_rehearsal_stops_the_adoption(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "repo"
    (root / FILE).parent.mkdir(parents=True)
    (root / FILE).write_text("VALUE = 1\n")
    real = ip._git

    def forgets(folder: Path, args: list[str], **more: object) -> object:
        return real(folder, ["status"]) if "-R" in args else real(folder, args, **more)  # type: ignore[arg-type]
    monkeypatch.setattr(ip, "_git", forgets)
    with pytest.raises(ip.ImprovementPackageError, match="did not give back"):
        ip.rehearse_rollback(root, PATCH.encode(), [FILE, "docs/new.md"])
    assert (root / FILE).read_text() == "VALUE = 1\n"

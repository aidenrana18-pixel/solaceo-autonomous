"""Safe workflow contracts for source snapshots and remote self-repair validation."""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from solaceo_autonomous import improvement_package
from solaceo_autonomous import self_repair_agent as repair


def _archive_members(snapshot: bytes) -> set[str]:
    with zipfile.ZipFile(io.BytesIO(snapshot)) as archive:
        return set(archive.namelist())


def _tiny_snapshot() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("src/solaceo_autonomous/sample.py", "VALUE = 1\n")
    return buffer.getvalue()


def _validation_report(archive_sha: str, patch_sha: str, *, passed: bool = True) -> dict:
    step_ok = {"ok": True, "returncode": 0, "timed_out": False, "stdout": "ok", "stderr": ""}
    pytest_step = dict(step_ok)
    if not passed:
        pytest_step.update(ok=False, returncode=1, stderr="one test failed")
    return {
        "archive_sha256": archive_sha,
        "patch_sha256": patch_sha,
        "base_sha256": "c" * 64,
        "ok": passed,
        "errors": [] if passed else ["pytest failed"],
        "patch_check": dict(step_ok),
        "patch_apply": dict(step_ok),
        "validations": {"compileall": dict(step_ok), "pytest": pytest_step},
    }


def test_source_archive_includes_safe_inputs_and_filters_private_or_held_back_data(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("Fixture README\n", encoding="utf-8")
    (tmp_path / "src" / "solaceo_autonomous").mkdir(parents=True)
    (tmp_path / "src" / "solaceo_autonomous" / "sample.py").write_text("VALUE = 1\n", encoding="utf-8")
    (tmp_path / "src" / "solaceo_autonomous" / "improvement_packages").mkdir()
    (tmp_path / "src" / "solaceo_autonomous" / "improvement_packages" / "candidate.json").write_text("{}", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ordinary.md").write_text("Visible docs\n", encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "solaceo-loop.env").write_text("SOLACEO_DATASET=dev\n", encoding="utf-8")
    (tmp_path / "config" / "other.env").write_text("SAFE=value\n", encoding="utf-8")
    (tmp_path / "benchmarks" / "results").mkdir(parents=True)
    (tmp_path / "benchmarks" / "results" / "visible_dev.json").write_text("{}", encoding="utf-8")
    (tmp_path / "benchmarks").mkdir(exist_ok=True)
    (tmp_path / "benchmarks" / "ordinary_dev.json").write_text("{}", encoding="utf-8")
    (tmp_path / "scripts" / ".pytest_cache").mkdir(parents=True)
    (tmp_path / "scripts" / ".pytest_cache" / "cache.bin").write_bytes(b"excluded")

    snapshot, digest = repair.build_source_archive(tmp_path)

    members = _archive_members(snapshot)
    assert "README.md" in members
    assert "src/solaceo_autonomous/sample.py" in members
    assert "docs/ordinary.md" in members
    assert "config/solaceo-loop.env" in members
    assert "benchmarks/ordinary_dev.json" in members
    assert "src/solaceo_autonomous/improvement_packages/candidate.json" not in members
    assert "config/other.env" not in members
    assert "benchmarks/results/visible_dev.json" not in members
    assert "scripts/.pytest_cache/cache.bin" not in members
    assert digest == hashlib.sha256(snapshot).hexdigest()


@pytest.mark.parametrize(
    ("limit_name", "limit", "file_count", "file_bytes", "expected_message"),
    [
        ("MAX_ARCHIVE_UNCOMPRESSED_BYTES", 3, 1, 8, "uncompressed size limit"),
        ("MAX_ARCHIVE_FILES", 1, 2, 1, "too many files"),
        ("MAX_ARCHIVE_BYTES", 1, 1, 8, "snapshot exceeds the Modal input limit"),
    ],
)
def test_source_archive_enforces_size_and_file_count_limits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    limit_name: str,
    limit: int,
    file_count: int,
    file_bytes: int,
    expected_message: str,
) -> None:
    source = tmp_path / "src" / "solaceo_autonomous"
    source.mkdir(parents=True)
    for index in range(file_count):
        (source / f"module_{index}.py").write_bytes(b"x" * file_bytes)
    monkeypatch.setattr(repair, limit_name, limit)

    with pytest.raises(repair.SelfRepairError, match=expected_message):
        repair.build_source_archive(tmp_path)


@pytest.mark.parametrize("link_kind", ["root", "nested"])
def test_source_archive_rejects_symlinks(tmp_path: Path, link_kind: str) -> None:
    source = tmp_path / "src" / "solaceo_autonomous"
    source.mkdir(parents=True)
    (source / "module.py").write_text("VALUE = 1\n", encoding="utf-8")
    target = tmp_path / "docs-real"
    target.mkdir()
    (target / "ordinary.md").write_text("docs\n", encoding="utf-8")
    if link_kind == "root":
        link = tmp_path / "docs"
        link.symlink_to(target, target_is_directory=True)
    else:
        nested_link = source / "linked.py"
        try:
            nested_link.symlink_to(source / "module.py")
        except (NotImplementedError, OSError) as exc:
            pytest.skip(f"symlinks are unavailable: {type(exc).__name__}")

    if link_kind == "root":
        with pytest.raises(repair.SelfRepairError, match="root is a symlink"):
            repair.build_source_archive(tmp_path)
    else:
        with pytest.raises(repair.SelfRepairError, match="Source snapshot contains a symlink"):
            repair.build_source_archive(tmp_path)


@pytest.mark.parametrize("unsafe_name", ["../escape.py", "/absolute.py", "src\\escape.py", "src//empty.py"])
def test_archive_tree_digest_refuses_unsafe_archive_paths(unsafe_name: str) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(unsafe_name, "content")

    with pytest.raises(repair.SelfRepairError, match="unsafe path"):
        repair._archive_tree_sha256(buffer.getvalue())


def test_validation_record_requires_every_gate_and_binds_report_digest() -> None:
    report = _validation_report("a" * 64, "b" * 64)

    record = repair._validation_record(report)

    encoded = json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    assert record["status"] == "passed"
    assert record["report_sha256"] == hashlib.sha256(encoded).hexdigest()
    assert record["archive_sha256"] == report["archive_sha256"]
    assert record["base_sha256"] == report["base_sha256"]
    assert {item["name"] for item in record["checks"]} == {
        "git_apply_check", "git_apply", "compileall", "pytest"
    }


def test_validation_record_fails_on_any_missing_or_failed_gate() -> None:
    failed = repair._validation_record(_validation_report("a" * 64, "b" * 64, passed=False))
    incomplete_report = _validation_report("a" * 64, "b" * 64)
    incomplete_report["validations"] = {"compileall": incomplete_report["validations"]["compileall"]}
    incomplete = repair._validation_record(incomplete_report)

    assert failed["status"] == "failed"
    assert next(item for item in failed["checks"] if item["name"] == "pytest")["status"] == "failed"
    assert incomplete["status"] == "failed"


class _TemporaryDirectoryUnderTmp:
    def __init__(self, path: Path):
        self.path = path

    def __enter__(self) -> str:
        self.path.mkdir(parents=True, exist_ok=True)
        return str(self.path)

    def __exit__(self, *_exc: object) -> None:
        return None


@pytest.mark.parametrize(
    ("tamper_field", "expected_message"),
    [
        ("archive_sha256", "submitted source archive"),
        ("patch_sha256", "candidate patch"),
        ("base_sha256", "source-tree digest"),
    ],
)
def test_modal_report_must_bind_archive_patch_and_tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tamper_field: str,
    expected_message: str,
) -> None:
    runner = tmp_path / "scripts" / "modal" / "solaceo_self_repair_runner.py"
    runner.parent.mkdir(parents=True)
    runner.write_text("# fixture runner path\n", encoding="utf-8")
    temporary_root = tmp_path / "modal-temp"
    monkeypatch.setattr(repair.tempfile, "TemporaryDirectory", lambda **_kwargs: _TemporaryDirectoryUnderTmp(temporary_root))
    snapshot = _tiny_snapshot()
    patch = "fixture patch text"
    report = _validation_report(hashlib.sha256(snapshot).hexdigest(), hashlib.sha256(patch.encode()).hexdigest())
    if tamper_field == "base_sha256":
        report[tamper_field] = "d" * 64
    else:
        report[tamper_field] = "0" * 64

    def fake_subprocess_run(command: list[str], *, cwd: Path, **_kwargs: object) -> SimpleNamespace:
        assert cwd == tmp_path
        out_path = Path(command[command.index("--out") + 1])
        assert out_path.is_relative_to(tmp_path)
        json_out = json.dumps(report)
        out_path.write_text(json_out, encoding="utf-8")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(repair.subprocess, "run", fake_subprocess_run)

    with pytest.raises(repair.SelfRepairError, match=expected_message):
        repair.validate_on_modal(snapshot, patch, root=tmp_path)


def test_modal_validation_accepts_report_bound_to_submitted_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = tmp_path / "scripts" / "modal" / "solaceo_self_repair_runner.py"
    runner.parent.mkdir(parents=True)
    runner.write_text("# fixture runner path\n", encoding="utf-8")
    temporary_root = tmp_path / "modal-temp"
    monkeypatch.setattr(repair.tempfile, "TemporaryDirectory", lambda **_kwargs: _TemporaryDirectoryUnderTmp(temporary_root))
    snapshot = _tiny_snapshot()
    patch = "fixture patch text"
    report = _validation_report(hashlib.sha256(snapshot).hexdigest(), hashlib.sha256(patch.encode()).hexdigest())
    report["base_sha256"] = repair._archive_tree_sha256(snapshot)

    def fake_subprocess_run(command: list[str], *, cwd: Path, **_kwargs: object) -> SimpleNamespace:
        assert cwd == tmp_path
        source_path = Path(command[command.index("--source-archive") + 1])
        patch_path = Path(command[command.index("--patch-file") + 1])
        out_path = Path(command[command.index("--out") + 1])
        assert source_path.is_relative_to(tmp_path)
        assert patch_path.is_relative_to(tmp_path)
        assert out_path.is_relative_to(tmp_path)
        assert source_path.read_bytes() == snapshot
        assert patch_path.read_text(encoding="utf-8") == patch
        out_path.write_text(json.dumps(report), encoding="utf-8")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(repair.subprocess, "run", fake_subprocess_run)

    actual = repair.validate_on_modal(snapshot, patch, root=tmp_path)

    assert actual["archive_sha256"] == hashlib.sha256(snapshot).hexdigest()
    assert actual["patch_sha256"] == hashlib.sha256(patch.encode()).hexdigest()
    assert actual["base_sha256"] == repair._archive_tree_sha256(snapshot)
    assert actual["runner"] == "Modal restricted function, outbound network blocked"


class _FakeProvider:
    provider_id = "fixture-provider"


def _patch_workflow(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, outcomes: list[bool]) -> dict[str, list]:
    state: dict[str, list] = {"drafts": [], "feedback": [], "modal": [], "packages": []}
    model = {"evidence": {"scorecard_sha256": "scorecard-digest"}, "program_level_priority": {"goal": "Improve a fixture"}}
    monkeypatch.setattr(repair, "build_self_model", lambda: model)
    monkeypatch.setattr(repair, "candidate_catalog", lambda _root: [{"path": "src/solaceo_autonomous/sample.py"}])
    monkeypatch.setattr(repair, "select_files", lambda *_args: (["src/solaceo_autonomous/sample.py"], "Fixture selection."))
    monkeypatch.setattr(repair, "build_source_archive", lambda _root: (b"fixture archive", "archive-digest"))

    def draft(_provider, _target, _model, files, _rationale, root, *, feedback=""):
        number = len(state["drafts"]) + 1
        state["feedback"].append(feedback)
        state["drafts"].append({"files": files, "root": root})
        return {
            "patch": f"candidate patch {number}",
            "patch_sha256": f"patch-digest-{number}",
            "summary": "A fixture candidate summary.",
            "rationale": "A fixture candidate rationale.",
            "risks": "A fixture risk.",
            "rollback": "Restore the fixture source file.",
        }

    def validate(_snapshot: bytes, patch_text: str, *, root: Path):
        number = len(state["modal"]) + 1
        passed = outcomes[number - 1]
        state["modal"].append({"patch": patch_text, "root": root})
        return _validation_report("archive-digest", f"patch-digest-{number}", passed=passed)

    def create_package(root, patch_text, metadata, validation):
        state["packages"].append({"root": root, "patch": patch_text, "metadata": metadata, "validation": validation})
        return {"package_id": "fixture-package", "status": "awaiting_owner_approval"}

    monkeypatch.setattr(repair, "draft_patch", draft)
    monkeypatch.setattr(repair, "validate_on_modal", validate)
    monkeypatch.setattr(improvement_package, "create_package", create_package)
    return state


def test_prepare_validated_retries_failed_candidate_then_stages_verified_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _patch_workflow(monkeypatch, tmp_path, [False, True])

    result = repair.prepare_validated("Improve a fixture", provider=_FakeProvider(), root=tmp_path, max_attempts=2)

    assert result["status"] == "awaiting_owner_approval"
    assert result["approval_required_to_apply"] is True
    assert result["package"]["package_id"] == "fixture-package"
    assert [item["validation_status"] for item in result["attempts"]] == ["failed", "passed"]
    assert state["feedback"][0] == ""
    assert "prior patch failed" in state["feedback"][1]
    assert len(state["packages"]) == 1
    assert state["packages"][0]["validation"]["status"] == "passed"
    assert state["packages"][0]["root"] == tmp_path
    assert state["drafts"][0]["files"] == state["drafts"][1]["files"]


def test_prepare_validated_rejects_after_retry_without_creating_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _patch_workflow(monkeypatch, tmp_path, [False, False])

    result = repair.prepare_validated("Improve a fixture", provider=_FakeProvider(), root=tmp_path, max_attempts=2)

    assert result["status"] == "candidate_rejected"
    assert result["approval_required_to_apply"] is False
    assert result["validation"]["status"] == "failed"
    assert [item["validation_status"] for item in result["attempts"]] == ["failed", "failed"]
    assert len(state["drafts"]) == 2
    assert len(state["packages"]) == 0


@pytest.mark.parametrize("contradiction", [
    {"returncode": 1}, {"returncode": False}, {"timed_out": True},
    {"ok": False}, {"ok": "true"}, {"returncode": None},
])
def test_validation_rejects_contradictory_check_status(contradiction):
    report = _validation_report("a" * 64, "b" * 64)
    report["validations"]["pytest"].update(contradiction)
    normalized = repair._validation_record(report)
    assert normalized["status"] == "failed"
    assert any(c["name"] == "pytest" and c["status"] == "failed" for c in normalized["checks"])


def test_cli_failure_overrides_successful_worker_report():
    report = _validation_report("a" * 64, "b" * 64)
    report["modal_cli_returncode"] = 1
    assert repair._validation_record(report)["status"] == "failed"


@pytest.mark.parametrize("case", ["bad_retry", "bad_header", "skip_git"])
def test_patch_draft_checks_each_proposal_before_dispatch(tmp_path, monkeypatch, case):
    path = "src/solaceo_autonomous/sample.py"
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    target.write_text("VALUE = 1\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(repair, "planner_context", lambda model: {})

    def respond(_provider, prompt, _schema, *, max_tokens):
        calls.append(prompt)
        header = "src/solaceo_autonomous/another.py" if case == "bad_header" else path
        return {
            "patch": (f"diff --git a/{header} b/{header}\n--- a/{path}\n+++ b/{path}\n"
                      "@@ -1 +1 @@\n-OLD = 0\n+VALUE = 2\n"),
            "summary": "Set the new fixture value.",
            "rationale": "Exercise the syntax gate.",
            "risks": "Temporary test data only.",
            "rollback": "Restore the original value.",
        }

    monkeypatch.setattr(repair, "_json", respond)
    args = (object(), "Update a fixture value.", {}, [path], "The selected fixture.", tmp_path)
    if case == "skip_git":
        result = repair.draft_patch(*args, local_preflight=False)
        assert result["changed_paths"] == [path]
    elif case == "bad_header":
        with pytest.raises(repair.SelfRepairError, match="package checks"):
            repair.draft_patch(*args, local_preflight=False)
    else:
        with pytest.raises(repair.SelfRepairError, match="Corrected patch failed local preflight"):
            repair.draft_patch(*args)
        assert "LOCAL_PREFLIGHT_ERROR" in calls[-1]
    assert len(calls) == (2 if case == "bad_retry" else 1)
    assert target.read_text(encoding="utf-8") == "VALUE = 1\n"


@pytest.mark.parametrize("passed", [True, False])
def test_durable_receipt_distinguishes_shared_provider_spend_from_cycle_cost(tmp_path, monkeypatch, passed):
    state = _patch_workflow(monkeypatch, tmp_path, [passed])

    class SharedProvider(_FakeProvider):
        def budget_report(self):
            return {"spent_usd": 0.11 + 0.02 * len(state["drafts"])}

    result = repair.prepare_validated_durable(
        "Improve a fixture", provider=SharedProvider(), root=tmp_path,
        task_id="brain-shared-budget", state_dir=tmp_path / "tasks", max_attempts=1,
    )
    assert result["cycle_spent_usd"] == 0.02
    assert result["claude_api_usage"]["spent_usd"] == pytest.approx(0.13)
    checkpoint = repair.durable_runtime.load_task("brain-shared-budget", state_dir=tmp_path / "tasks")
    assert checkpoint["context"]["finalize_or_retry"]["cycle_spent_usd"] == 0.02


@pytest.mark.parametrize("replacement,accepted", [
    ("value=1  # docs", False),
    ('"""new description"""\nvalue = 1', False),
    ("value = 2", True),
])
def test_effect_preflight_requires_changed_code(tmp_path, replacement, accepted):
    import difflib

    target = "src/solaceo_autonomous/sample.py"
    path = tmp_path / target
    path.parent.mkdir(parents=True)
    path.write_text("value = 1\n")
    diff = "".join(difflib.unified_diff(
        path.read_text().splitlines(True), (replacement + "\n").splitlines(True),
        fromfile="a/" + target, tofile="b/" + target,
    ))
    patch = {"changed_paths": [target], "patch": diff}
    error = repair._local_patch_preflight(tmp_path, patch, effect_target=target)
    assert (error is None) is accepted
    assert path.read_text() == "value = 1\n"


@pytest.mark.parametrize("target", [
    "tests/test_example.py", "src/solaceo_autonomous/agent_brain.py",
    "src/solaceo_autonomous/../escape.py", "src/solaceo_autonomous/missing.py",
])
def test_bad_target_blocked_before_any_provider_call(tmp_path, target, monkeypatch):
    monkeypatch.setattr(repair, "build_self_model", lambda: pytest.fail("started research"))
    with pytest.raises(repair.SelfRepairError, match="effect target"):
        repair.prepare_validated(root=tmp_path, effect_target=target)


def test_test_only_candidate_stops_before_modal(tmp_path, monkeypatch):
    target = "src/solaceo_autonomous/sample.py"
    source = tmp_path / target
    source.parent.mkdir(parents=True)
    source.write_text("value = 1\n")
    test = "tests/test_example.py"
    (tmp_path / "tests").mkdir()
    (tmp_path / test).write_text("assert True\n")
    patch = (f"diff --git a/{test} b/{test}\n--- a/{test}\n+++ b/{test}\n"
             "@@ -1 +1 @@\n-assert True\n+assert 1\n")
    monkeypatch.setattr(repair, "build_self_model", lambda: {})
    monkeypatch.setattr(repair, "candidate_catalog", lambda root: {})
    monkeypatch.setattr(repair, "select_files", lambda *a: ([test], "Fixture selection."))
    monkeypatch.setattr(repair, "planner_context", lambda model: {})
    monkeypatch.setattr(repair, "build_source_archive", lambda root: (b"", "hash"))
    monkeypatch.setattr(repair, "validate_on_modal", lambda *a, **kw: pytest.fail("sent to Modal"))
    prompts = []

    def propose(provider, prompt, schema, **kwargs):
        prompts.append(prompt)
        return dict(patch=patch, summary="Change one test.", rationale="Exercise fixture.",
                    rollback="Restore the fixture.", risks="No metric improvement.")

    monkeypatch.setattr(repair, "_json", propose)
    with pytest.raises(repair.SelfRepairError, match="Missing required source"):
        repair.prepare_validated("Improve the fixture", provider=_FakeProvider(),
                                 root=tmp_path, effect_target=target)
    assert len(prompts) == 2
    assert "Missing required source" in prompts[-1]


def test_effect_preflight_rejects_unreferenced_dead_function(tmp_path):
    import difflib

    target = "src/solaceo_autonomous/sample.py"
    path = tmp_path / target
    path.parent.mkdir(parents=True)
    before = "def solve(x):\n    return x + 1\n"
    after = "def solve(x):\n    return x + 1\n\n\ndef unused_helper():\n    return 99\n"
    path.write_text(before)
    diff = "".join(difflib.unified_diff(
        before.splitlines(True), after.splitlines(True),
        fromfile="a/" + target, tofile="b/" + target,
    ))
    error = repair._local_patch_preflight(tmp_path, {"changed_paths": [target], "patch": diff}, effect_target=target)
    assert error is not None
    assert "No reachable executable code" in error


def test_source_context_renders_line_anchors_on_small_files(tmp_path):
    target = "src/solaceo_autonomous/small.py"
    path = tmp_path / target
    path.parent.mkdir(parents=True)
    path.write_text("\n".join(f"line_{i} = {i}" for i in range(1, 65)) + "\n")
    rendered = repair.source_context(tmp_path, [target], goal="Check small.py")
    assert "(total_lines=64;" in rendered
    assert "--- LINES 1-60 ---" in rendered
    assert "--- LINES 61-64 ---" in rendered


def test_prepare_validated_durable_enforces_effect_target_before_modal(tmp_path, monkeypatch):
    target = "src/solaceo_autonomous/sample.py"
    (tmp_path / "src/solaceo_autonomous").mkdir(parents=True)
    (tmp_path / target).write_text("value = 1\n")
    test = "tests/test_example.py"
    (tmp_path / "tests").mkdir()
    (tmp_path / test).write_text("assert True\n")
    patch = (f"diff --git a/{test} b/{test}\n--- a/{test}\n+++ b/{test}\n"
             "@@ -1 +1 @@\n-assert True\n+assert 1\n")
    monkeypatch.setattr(repair, "build_self_model", lambda: {})
    monkeypatch.setattr(repair, "candidate_catalog", lambda root: {})
    monkeypatch.setattr(repair, "select_files", lambda *a: ([test], "Fixture selection."))
    monkeypatch.setattr(repair, "planner_context", lambda model: {})
    monkeypatch.setattr(repair, "build_source_archive", lambda root: (b"", "hash"))
    monkeypatch.setattr(repair, "validate_on_modal", lambda *a, **kw: pytest.fail("sent to Modal"))
    monkeypatch.setattr(repair, "_json", lambda *a, **kw: dict(
        patch=patch, summary="Change one test.", rationale="Exercise fixture.",
        rollback="Restore the fixture.", risks="No metric improvement.",
    ))
    with pytest.raises(repair.SelfRepairError, match="Missing required source"):
        repair.prepare_validated_durable(
            "Improve the fixture",
            task_id="repair-effect-durable",
            provider=_FakeProvider(),
            root=tmp_path,
            state_dir=tmp_path / "tasks",
            effect_target=target,
        )


def test_draft_patch_realigns_unique_miscounted_hunk_headers(tmp_path, monkeypatch):
    target = "src/solaceo_autonomous/sample.py"
    path = tmp_path / target
    path.parent.mkdir(parents=True)
    path.write_text("a = 1\nb = 2\nc = 3\nd = 4\ne = 5\n", encoding="utf-8")
    monkeypatch.setattr(repair, "planner_context", lambda _m: {})

    miscounted = (
        f"diff --git a/{target} b/{target}\n"
        f"--- a/{target}\n"
        f"+++ b/{target}\n"
        "@@ -99,3 +99,3 @@\n"
        " c = 3\n"
        "-d = 4\n"
        "+d = 40\n"
        " e = 5\n"
    )
    monkeypatch.setattr(repair, "_json", lambda *a, **kw: {
        "patch": miscounted,
        "summary": "Update d constant in sample module.",
        "rationale": "Adjust constant d from 4 to 40.",
        "risks": "Minimal isolated constant change.",
        "rollback": "Revert d back to 4.",
    })
    out = repair.draft_patch(object(), "Change d to 40", {}, [target], "Sample only.", root=tmp_path, effect_target=target)
    assert "@@ -3,3 +3,3 @@" in out["patch"]
    assert out["changed_paths"] == [target]


def test_draft_patch_realigns_collapsed_pep8_blank_lines(tmp_path, monkeypatch):
    target = "src/solaceo_autonomous/sample.py"
    path = tmp_path / target
    path.parent.mkdir(parents=True)
    path.write_text("CONST = 1\n\n\ndef fn():\n    return CONST\n", encoding="utf-8")
    monkeypatch.setattr(repair, "planner_context", lambda _m: {})

    collapsed = (
        f"diff --git a/{target} b/{target}\n"
        f"--- a/{target}\n"
        f"+++ b/{target}\n"
        "@@ -2,3 +2,4 @@\n"
        " \n"
        " def fn():\n"
        "-    return CONST\n"
        "+    return CONST + 1\n"
    )
    monkeypatch.setattr(repair, "_json", lambda *a, **kw: {
        "patch": collapsed,
        "summary": "Increment fn return value in sample.",
        "rationale": "Return CONST + 1 from fn.",
        "risks": "Minimal isolated return change.",
        "rollback": "Restore return CONST.",
    })
    out = repair.draft_patch(object(), "Increment fn return", {}, [target], "Sample only.", root=tmp_path, effect_target=target)
    assert "@@ -3,3 +3,3 @@" in out["patch"] or "@@ -2,4 +2,4 @@" in out["patch"]
    assert repair._local_patch_preflight(tmp_path, out, effect_target=target) is None


def test_draft_patch_compiles_structured_edits_into_exact_diff(tmp_path, monkeypatch):
    target = "src/solaceo_autonomous/sample.py"
    test = "tests/test_sample.py"
    (tmp_path / "src/solaceo_autonomous").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / target).write_text("CONST = 1\n\n\ndef fn():\n    return CONST\n", encoding="utf-8")
    (tmp_path / test).write_text("def test_fn():\n    assert True\n", encoding="utf-8")
    monkeypatch.setattr(repair, "planner_context", lambda _m: {})
    monkeypatch.setattr(repair, "_json", lambda *a, **kw: {
        "summary": "Increment fn return and verify it.",
        "rationale": "Exact search-and-replace edits avoid diff header errors.",
        "risks": "Minimal isolated return change.",
        "rollback": "Restore return CONST.",
        "edits": [
            {"path": target, "old_text": "def fn():\n    return CONST", "new_text": "def fn():\n    return CONST + 1"},
            {"path": test, "old_text": "    assert True", "new_text": "    assert 2 == 2"},
        ],
    })
    out = repair.draft_patch(object(), "Increment fn return", {}, [target, test], "Sample only.", root=tmp_path, effect_target=target)
    assert out["changed_paths"] == [target, test]
    assert repair._local_patch_preflight(tmp_path, out, effect_target=target) is None

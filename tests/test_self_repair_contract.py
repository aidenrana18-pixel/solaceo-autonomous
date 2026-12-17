"""Offline contracts for bounded self-repair proposal construction."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from solaceo_autonomous import self_repair_agent as repair
from solaceo_autonomous.research_planner import PlannerError


def _patch_value(patch: str, **overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "patch": patch,
        "summary": "A clear fixture summary.",
        "rationale": "A focused fixture rationale.",
        "risks": "No material runtime risk is expected.",
        "rollback": "Restore the selected fixture file.",
    }
    value.update(overrides)
    return value


def _diff(path: str, *, old: str = "VALUE = 1", new: str = "VALUE = 2") -> str:
    return (
        f"diff --git a/{path} b/{path}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        "@@ -1 +1 @@\n"
        f"-{old}\n"
        f"+{new}\n"
    )


def test_configured_provider_routes_and_wraps_configuration_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    claude = object()
    local = object()
    monkeypatch.setattr(repair, "_setting", lambda name: "test-key" if name == "ANTHROPIC_API_KEY" else None)
    monkeypatch.setattr(repair.ClaudeCodingProvider, "from_project_config", lambda: claude)
    monkeypatch.setattr(repair.OllamaProposalProvider, "from_project_config", lambda: local)

    assert repair.configured_provider("claude") is claude
    assert repair.configured_provider("auto") is claude
    assert repair.configured_provider("local") is local
    with pytest.raises(repair.SelfRepairError, match="Provider must be auto"):
        repair.configured_provider("remote")

    def claude_failure() -> None:
        raise PlannerError("Claude settings are incomplete")

    monkeypatch.setattr(repair.ClaudeCodingProvider, "from_project_config", claude_failure)
    with pytest.raises(repair.SelfRepairError, match="Claude settings are incomplete"):
        repair.configured_provider("claude")

    monkeypatch.setattr(repair, "_setting", lambda _name: None)
    def local_failure() -> None:
        raise PlannerError("Local proposal service is unavailable")

    monkeypatch.setattr(repair.OllamaProposalProvider, "from_project_config", local_failure)
    with pytest.raises(repair.SelfRepairError, match="Local proposal service is unavailable"):
        repair.configured_provider("auto")


@pytest.mark.parametrize(
    ("raw", "message"),
    [("not json", "valid JSON"), ("[]", "JSON object")],
)
def test_json_provider_response_must_be_a_json_object(raw: str, message: str) -> None:
    class Provider:
        def complete_json_text(self, *_args: Any, **_kwargs: Any) -> str:
            return raw

    with pytest.raises(repair.SelfRepairError, match=message):
        repair._json(Provider(), "prompt", {}, max_tokens=5)


def test_select_files_bounds_catalog_and_reports_unusable_large_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good_rel = "src/solaceo_autonomous/selected.py"
    huge_rel = "src/solaceo_autonomous/huge.py"
    (tmp_path / good_rel).parent.mkdir(parents=True)
    (tmp_path / good_rel).write_text("VALUE = 1\n", encoding="utf-8")
    (tmp_path / huge_rel).write_bytes(b"x" * (repair.MAX_OVERSIZED_SOURCE_BYTES + 1))
    monkeypatch.setattr(repair, "planner_context", lambda _model: {"compact": True})

    class Provider:
        def complete_json_text(self, prompt: str, schema: dict[str, Any], **kwargs: Any) -> str:
            assert "GOAL=" in prompt
            assert good_rel in schema["properties"]["files"]["items"]["enum"]
            assert kwargs["max_tokens"] == 1600
            return json.dumps({"files": [huge_rel, good_rel], "rationale": "Both files match the target."})

    selected, rationale = repair.select_files(
        Provider(), "improve selected module", {}, {good_rel: [], huge_rel: []}, root=tmp_path
    )
    assert selected == [good_rel]
    assert "Omitted files" in rationale and huge_rel in rationale


@pytest.mark.parametrize(
    ("relative", "contents", "expected"),
    [
        ("../escape.py", None, "unavailable or outside"),
        ("src/solaceo_autonomous/missing.py", None, "unavailable or outside"),
        ("src/solaceo_autonomous/binary.py", b"\xff", "not UTF-8"),
    ],
)
def test_source_context_refuses_unavailable_or_non_text_files(
    tmp_path: Path, relative: str, contents: bytes | None, expected: str
) -> None:
    if contents is not None:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
    with pytest.raises(repair.SelfRepairError, match=expected):
        repair.source_context(tmp_path, [relative])


def test_source_context_refuses_symlinks_and_sources_over_the_absolute_limit(
    tmp_path: Path,
) -> None:
    rel = "src/solaceo_autonomous/source.py"
    source = tmp_path / rel
    source.parent.mkdir(parents=True)
    elsewhere = tmp_path / "elsewhere.py"
    elsewhere.write_text("VALUE = 1\n", encoding="utf-8")
    try:
        source.symlink_to(elsewhere)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symlinks are unavailable: {type(exc).__name__}")
    with pytest.raises(repair.SelfRepairError, match="unavailable or outside"):
        repair.source_context(tmp_path, [rel])

    source.unlink()
    source.write_bytes(b"x" * (repair.MAX_OVERSIZED_SOURCE_BYTES + 1))
    with pytest.raises(repair.SelfRepairError, match="exceeds"):
        repair.source_context(tmp_path, [rel])


def test_relevant_slices_handle_empty_and_unparseable_inputs_with_a_byte_limit() -> None:
    empty = repair._extract_relevant_slices("src/empty.py", "", "find topic", 200)
    assert empty == "=== FILE src/empty.py ===\n\n=== END FILE ==="

    text = "\n".join(f"invalid syntax topic_{index}" for index in range(300))
    sliced = repair._extract_relevant_slices("src/broken.py", text, "topic_250", 700)
    assert "(sliced; total_lines=300" in sliced
    assert len(sliced.encode("utf-8")) <= 700


def test_validate_patch_accepts_one_new_neighbor_file_and_binds_digest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    selected = "src/solaceo_autonomous/example.py"
    added = "src/solaceo_autonomous/new_fixture_repair_test.py"
    assert not (repair.REPO_ROOT / added).exists()
    monkeypatch.setattr(repair, "REPO_ROOT", tmp_path)
    patch = (
        f"diff --git a/{added} b/{added}\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        f"+++ b/{added}\n"
        "@@ -0,0 +1 @@\n"
        "+VALUE = 2\n"
    )
    value = _patch_value(patch.rstrip("\n"))

    result = repair.validate_patch(value, [selected])

    assert result["patch"].endswith("\n")
    assert result["changed_paths"] == [added]
    assert result["patch_sha256"] == hashlib.sha256(result["patch"].encode()).hexdigest()


@pytest.mark.parametrize(
    ("value", "selected", "message"),
    [
        ({"patch": "x"}, ["src/solaceo_autonomous/a.py"], "fields do not match"),
        (_patch_value(""), ["src/solaceo_autonomous/a.py"], "Patch is empty"),
        (_patch_value("--- a/src/solaceo_autonomous/a.py\n+++ b/src/solaceo_autonomous/a.py\n"), ["src/solaceo_autonomous/a.py"], "hunk headers"),
        (_patch_value("--- /tmp/a.py\n+++ /tmp/a.py\n@@ -1 +1 @@\n"), ["src/solaceo_autonomous/a.py"], "malformed file path"),
        (_patch_value("--- a/src/solaceo_autonomous/settings.py\n+++ b/src/solaceo_autonomous/settings.py\n@@ -1 +1 @@\n"), ["src/solaceo_autonomous/settings.py"], "protected or unsupported"),
        (_patch_value(_diff("src/solaceo_autonomous/a.py"), summary=" "), ["src/solaceo_autonomous/a.py"], "Invalid summary"),
    ],
)
def test_validate_patch_rejects_invalid_schema_paths_or_metadata(
    value: dict[str, Any], selected: list[str], message: str
) -> None:
    with pytest.raises(repair.SelfRepairError, match=message):
        repair.validate_patch(value, selected)


def test_validate_patch_refuses_too_many_targets_and_unrelated_new_file() -> None:
    paths = [f"src/solaceo_autonomous/generated_{index}.py" for index in range(6)]
    patch = "".join(_diff(path) for path in paths)
    with pytest.raises(repair.SelfRepairError, match="must touch selected files"):
        repair.validate_patch(_patch_value(patch), paths[:1])

    unrelated = "tests/new_unrelated_fixture.py"
    with pytest.raises(repair.SelfRepairError, match="must touch selected files"):
        repair.validate_patch(_patch_value(_diff(unrelated)), ["src/solaceo_autonomous/a.py"])


def test_local_patch_preflight_reports_check_and_apply_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rel = "src/solaceo_autonomous/preflight.py"
    source = tmp_path / rel
    source.parent.mkdir(parents=True)
    source.write_text("VALUE = 1\n", encoding="utf-8")
    patch_data = {"changed_paths": [rel], "patch": _diff(rel)}
    responses = [SimpleNamespace(returncode=1, stderr="check rejected", stdout="")]
    monkeypatch.setattr(repair.subprocess, "run", lambda *_args, **_kwargs: responses.pop(0))
    assert repair._local_patch_preflight(tmp_path, patch_data) == "check rejected"

    responses.extend([
        SimpleNamespace(returncode=0, stderr="", stdout=""),
        SimpleNamespace(returncode=1, stderr="apply rejected", stdout=""),
    ])
    assert repair._local_patch_preflight(tmp_path, patch_data) == "apply rejected"


def test_prepare_rejects_short_explicit_goal_before_provider_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(repair, "build_self_model", lambda: {
        "program_level_priority": {"goal": "Long enough default objective"},
        "evidence": {"scorecard_sha256": "0" * 64},
    })
    with pytest.raises(repair.SelfRepairError, match="Goal must be 12 to 1000 characters"):
        repair.prepare("too short")

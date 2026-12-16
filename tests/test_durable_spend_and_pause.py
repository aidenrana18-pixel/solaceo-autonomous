"""Tests for durable actual spend reconciliation, cooperative pause, typed cards, and Modal record signing."""
from __future__ import annotations

import hashlib
import io
import json
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import pytest

from solaceo_autonomous import durable_runtime as dr
from solaceo_autonomous import improvement_package as ip
from solaceo_autonomous import self_repair_agent as sra


def test_actual_cost_reconciliation_updates_budget_and_strips_reserved_key(tmp_path: Path) -> None:
    state_dir = tmp_path / "tasks"
    calls: list[str] = []

    def step_one(_ctx: dict[str, Any]) -> dict[str, Any]:
        calls.append("step1")
        return {"value": 1, "_durable_actual_cost_usd": 0.07}

    def step_two(ctx: dict[str, Any]) -> dict[str, Any]:
        calls.append("step2")
        assert "_durable_actual_cost_usd" not in ctx["step1"]
        return {"value": 2, "_durable_actual_cost_usd": 0.03}

    def step_three(_ctx: dict[str, Any]) -> dict[str, Any]:
        calls.append("step3")
        return {"value": 3}

    steps = [
        dr.DurableStep("step1", step_one, idempotency_key="k1", idempotent=False, estimated_cost_usd=0.05),
        dr.DurableStep("step2", step_two, idempotency_key="k2", idempotent=False, estimated_cost_usd=0.02),
        dr.DurableStep("step3", step_three, idempotency_key="k3", idempotent=False, estimated_cost_usd=0.0),
    ]
    dr.create_task("task-spend-001", "Reconcile actual step spend", ["step1", "step2", "step3"], max_cost_usd=0.10, state_dir=state_dir)
    result = dr.run_durable_plan("task-spend-001", steps, state_dir=state_dir)

    assert calls == ["step1", "step2"]
    assert result["status"] == "failed"
    assert result["next_action"] == "stop:cost_limit_exceeded"
    assert result["budget"]["spent_usd"] == 0.10
    assert result["context"]["step1"] == {"value": 1}
    assert result["context"]["step2"] == {"value": 2}
    assert "_durable_actual_cost_usd" not in result["idempotency_results"]["k1"]
    assert "_durable_actual_cost_usd" not in result["idempotency_results"]["k2"]
    assert result["trace"][0]["estimated_cost_usd"] == 0.05
    assert result["trace"][0]["actual_cost_usd"] == 0.07
    assert result["trace"][1]["estimated_cost_usd"] == 0.02
    assert result["trace"][1]["actual_cost_usd"] == 0.03


def test_actual_cost_reconciliation_lower_than_estimate_and_invalid_cost_rejected(tmp_path: Path) -> None:
    state_dir = tmp_path / "tasks"
    dr.create_task("task-spend-lower", "Lower actual than estimate", ["s1", "s2"], max_cost_usd=0.08, state_dir=state_dir)
    steps = [
        dr.DurableStep("s1", lambda _c: {"ok": 1, "_durable_actual_cost_usd": 0.02}, estimated_cost_usd=0.06),
        dr.DurableStep("s2", lambda _c: {"ok": 2, "_durable_actual_cost_usd": 0.01}, estimated_cost_usd=0.05),
    ]
    res = dr.run_durable_plan("task-spend-lower", steps, state_dir=state_dir)
    assert res["status"] == "completed"
    assert res["budget"]["spent_usd"] == 0.03

    for idx, bad_val in enumerate([-0.01, float("nan"), float("inf"), True, "0.05"]):
        tid = f"task-bad-cost-{idx}"
        dr.create_task(tid, "Reject invalid actual cost", ["bad"], max_cost_usd=0.50, state_dir=state_dir)
        bad_res = dr.run_durable_plan(
            tid,
            [dr.DurableStep("bad", lambda _c, val=bad_val: {"_durable_actual_cost_usd": val}, estimated_cost_usd=0.04)],
            state_dir=state_dir,
        )
        assert bad_res["status"] == "failed"
        assert "actual cost" in (bad_res["last_error"] or "")
        assert bad_res["budget"]["spent_usd"] == 0.04


def test_request_pause_interrupts_running_task_and_enables_can_resume(tmp_path: Path) -> None:
    state_dir = tmp_path / "tasks"
    counts = {"s1": 0, "s2": 0}

    # 1. Pending task paused immediately
    pending = dr.create_task(
        "brain-pending-pause",
        "Pause pending brain task",
        ["step1", "step2"],
        assumptions=["a1"],
        stop_conditions=["budget_exceeded"],
        state_dir=state_dir,
    )
    assert pending["pause_requested"] is False
    paused_pending = dr.request_pause("brain-pending-pause", state_dir=state_dir)
    assert paused_pending["status"] == "interrupted"
    assert paused_pending["pause_requested"] is False
    assert paused_pending["next_action"] == "resume:step1"

    # Non-brain interrupted task has can_resume=False
    dr.create_task("other-pending-pause", "Non-brain task", ["step1"], state_dir=state_dir)
    dr.request_pause("other-pending-pause", state_dir=state_dir)

    # 2. Running task paused during step 1 finishes step 1 then interrupts before step 2
    def step1(_ctx: dict[str, Any]) -> dict[str, Any]:
        counts["s1"] += 1
        req = dr.request_pause("brain-running-pause", state_dir=state_dir)
        assert req["pause_requested"] is True
        assert req["status"] == "running"
        return {"step": 1}

    def step2(_ctx: dict[str, Any]) -> dict[str, Any]:
        counts["s2"] += 1
        return {"step": 2}

    steps = [
        dr.DurableStep("step1", step1, idempotency_key="k1", idempotent=False, estimated_cost_usd=0.01),
        dr.DurableStep("step2", step2, idempotency_key="k2", idempotent=False, estimated_cost_usd=0.01),
    ]
    dr.create_task("brain-running-pause", "Pause running brain task", ["step1", "step2"], state_dir=state_dir)
    mid = dr.run_durable_plan("brain-running-pause", steps, state_dir=state_dir)
    assert mid["status"] == "interrupted"
    assert mid["pause_requested"] is False
    assert mid["cursor"] == 1
    assert mid["next_action"] == "resume:step2"
    assert mid["context"]["step1"] == {"step": 1}
    assert counts == {"s1": 1, "s2": 0}

    rows = {row["task_id"]: row for row in dr.list_tasks(state_dir=state_dir)}
    assert set(rows["brain-running-pause"]) >= {
        "task_id", "goal", "status", "cursor", "plan_length", "updated_utc",
        "assumptions", "plan", "current_step", "next_action", "stop_conditions",
        "budget", "evidence", "last_error", "can_resume",
    }
    assert rows["brain-pending-pause"]["assumptions"] == ["a1"]
    assert rows["brain-pending-pause"]["stop_conditions"] == ["budget_exceeded"]
    assert rows["brain-running-pause"]["plan"] == ["step1", "step2"]
    assert rows["brain-running-pause"]["current_step"] == "step1"
    assert rows["brain-running-pause"]["next_action"] == "resume:step2"
    assert rows["brain-running-pause"]["budget"]["steps_taken"] == 1
    assert rows["brain-running-pause"]["budget"]["spent_usd"] == 0.01
    assert len(rows["brain-running-pause"]["evidence"]) == 1
    assert rows["brain-running-pause"]["last_error"] is None
    assert rows["brain-running-pause"]["can_resume"] is True
    assert rows["brain-pending-pause"]["can_resume"] is True
    assert rows["other-pending-pause"]["can_resume"] is False

    # Resume runs only step 2 and clears can_resume
    done = dr.run_durable_plan("brain-running-pause", steps, state_dir=state_dir)
    assert done["status"] == "completed"
    assert done["pause_requested"] is False
    assert counts == {"s1": 1, "s2": 1}
    assert dr.request_pause("brain-running-pause", state_dir=state_dir) == done
    rows_after = {row["task_id"]: row for row in dr.list_tasks(state_dir=state_dir)}
    assert rows_after["brain-running-pause"]["can_resume"] is False


def test_request_pause_preserves_attempt_reserved_non_idempotent_reconciliation(tmp_path: Path) -> None:
    state_dir = tmp_path / "tasks"
    tid = "brain-crash-pause"
    dr.create_task(tid, "Crash after pause request", ["write"], state_dir=state_dir)

    def crashing_write(_ctx: dict[str, Any]) -> dict[str, Any]:
        dr.request_pause(tid, state_dir=state_dir)
        raise KeyboardInterrupt("crash mid-write")

    step = dr.DurableStep("write", crashing_write, idempotent=False)
    with pytest.raises(KeyboardInterrupt):
        dr.run_durable_plan(tid, [step], state_dir=state_dir)

    crashed = dr.load_task(tid, state_dir=state_dir)
    assert crashed["status"] == "running"
    assert crashed["pause_requested"] is True
    assert crashed["trace"][-1]["status"] == "attempt_reserved"

    # Calling request_pause again on crashed task keeps status="running" (never false interrupted)
    assert dr.request_pause(tid, state_dir=state_dir)["status"] == "running"

    # Resuming clears pause_requested and still fails safely for reconciliation
    resumed = dr.run_durable_plan(tid, [step], state_dir=state_dir)
    assert resumed["status"] == "failed"
    assert resumed["pause_requested"] is False
    assert resumed["next_action"] == "stop:reconcile:write"


def test_prepare_validated_durable_records_spend_pauses_and_signs_modal_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from solaceo_autonomous import run_provenance

    # Disposable git repo so improvement_package.create_package runs for real
    repo = tmp_path / "repo"
    sample = repo / "src" / "solaceo_autonomous" / "sample.py"
    sample.parent.mkdir(parents=True)
    sample.write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "README.md").write_text("Fixture repo\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Spend Pause Test"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True)

    # Place .provenance.key both in runtime_state/ and inside src/ to ensure archive exclusion
    (repo / "runtime_state").mkdir()
    key_path = repo / "runtime_state" / ".provenance.key"
    (repo / "src" / "solaceo_autonomous" / ".provenance.key").write_text("leaked-key", encoding="utf-8")
    (repo / "src" / "runtime_state").mkdir()
    (repo / "src" / "runtime_state" / "state.json").write_text("{}", encoding="utf-8")
    monkeypatch.delenv("SOLACEO_PROVENANCE_KEY", raising=False)
    monkeypatch.setattr(run_provenance, "DEFAULT_KEY_PATH", key_path)

    archive_bytes, archive_sha = sra.build_source_archive(repo)
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
        names = set(zf.namelist())
    assert "src/solaceo_autonomous/sample.py" in names
    assert all(".provenance.key" not in name and "runtime_state" not in name for name in names)

    base_sha = sra._archive_tree_sha256(archive_bytes)
    patch_text = (
        "diff --git a/src/solaceo_autonomous/sample.py b/src/solaceo_autonomous/sample.py\n"
        "--- a/src/solaceo_autonomous/sample.py\n"
        "+++ b/src/solaceo_autonomous/sample.py\n"
        "@@ -1 +1 @@\n"
        "-VALUE = 1\n"
        "+VALUE = 2\n"
    )
    patch_sha = hashlib.sha256(patch_text.encode("utf-8")).hexdigest()

    monkeypatch.setattr(
        sra,
        "build_self_model",
        lambda: {"evidence": {"scorecard_sha256": "e" * 64}, "program_level_priority": {"goal": "Improve sample value safely"}},
    )
    monkeypatch.setattr(sra, "candidate_catalog", lambda _root=None: {"src/solaceo_autonomous/sample.py": ["VALUE"]})

    class FakeProvider:
        provider_id = "anthropic-claude:claude-haiku-5-5"

        def __init__(self) -> None:
            self.spent = 0.0

        def budget_report(self) -> dict[str, Any]:
            return {"spent_usd": self.spent, "limit_usd": 5.0}

    provider = FakeProvider()

    def fake_select(_prov: Any, _goal: str, _model: dict[str, Any], _cat: dict[str, Any]) -> tuple[list[str], str]:
        provider.spent = round(provider.spent + 0.015, 8)
        return ["src/solaceo_autonomous/sample.py"], "Matches sample value improvement."

    def fake_draft(_prov: Any, _goal: str, _model: dict[str, Any], _files: list[str], _rat: str, _root: Path, feedback: str = "") -> dict[str, Any]:
        del feedback
        provider.spent = round(provider.spent + 0.035, 8)
        return {
            "patch": patch_text,
            "patch_sha256": patch_sha,
            "summary": "Update VALUE constant in sample module.",
            "rationale": "Improves sample constant cleanly.",
            "risks": "Minimal isolated fixture edit.",
            "rollback": "Revert sample.py to VALUE = 1.",
        }

    ok_step = {"ok": True, "returncode": 0, "timed_out": False, "stdout": "ok", "stderr": ""}

    def fake_modal(snapshot: bytes, patch: str, *, root: Path) -> dict[str, Any]:
        assert root == repo
        assert hashlib.sha256(snapshot).hexdigest() == archive_sha
        assert patch == patch_text
        return {
            "archive_sha256": archive_sha,
            "patch_sha256": patch_sha,
            "base_sha256": base_sha,
            "ok": True,
            "errors": [],
            "runner": "Modal restricted function, outbound network blocked",
            "patch_check": dict(ok_step),
            "patch_apply": dict(ok_step),
            "validations": {"compileall": dict(ok_step), "pytest": dict(ok_step)},
        }

    monkeypatch.setattr(sra, "select_files", fake_select)
    monkeypatch.setattr(sra, "draft_patch", fake_draft)
    monkeypatch.setattr(sra, "validate_on_modal", fake_modal)

    state_dir = tmp_path / "tasks"
    tid = "brain-spend-pause-001"

    paused = sra.prepare_validated_durable(
        "Improve sample value safely",
        task_id=tid,
        provider=provider,
        root=repo,
        state_dir=state_dir,
        stop_after_steps=1,
    )
    assert paused["status"] == "interrupted"
    assert paused["durable_task_id"] == tid
    assert paused["next_action"] == "resume:draft_and_validate_1"
    assert paused["cycle_spent_usd"] == 0.015

    mid_state = dr.load_task(tid, state_dir=state_dir)
    assert mid_state["budget"]["spent_usd"] == 0.015
    assert "_durable_actual_cost_usd" not in mid_state["context"]["select_files"]

    resumed = sra.prepare_validated_durable(
        "Improve sample value safely",
        task_id=tid,
        provider=provider,
        root=repo,
        state_dir=state_dir,
    )
    assert resumed["status"] == "awaiting_owner_approval"
    assert resumed["durable_task_id"] == tid
    pkg_path = Path(resumed["package"]["package_path"])
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    assert run_provenance.verify_payload(pkg["validation"], key_path=key_path) == "verified"

    validated_pkg = ip.validate_package(repo, pkg_path)
    assert validated_pkg["valid"] is True
    assert validated_pkg["applicable"] is True

    final_state = dr.load_task(tid, state_dir=state_dir)
    assert final_state["budget"]["spent_usd"] == 0.05
    assert final_state["trace"][0]["actual_cost_usd"] == 0.015
    assert final_state["trace"][1]["actual_cost_usd"] == 0.035
    assert final_state["trace"][2]["actual_cost_usd"] == 0.0
    for res_val in final_state["idempotency_results"].values():
        assert "_durable_actual_cost_usd" not in res_val


def test_prepare_validated_durable_reconciles_retry_spend_on_rejected_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from solaceo_autonomous import run_provenance

    key_path = tmp_path / ".provenance.key"
    monkeypatch.delenv("SOLACEO_PROVENANCE_KEY", raising=False)
    monkeypatch.setattr(run_provenance, "DEFAULT_KEY_PATH", key_path)
    monkeypatch.setattr(
        sra,
        "build_self_model",
        lambda: {"evidence": {"scorecard_sha256": "f" * 64}, "program_level_priority": {"goal": "Improve rejected sample safely"}},
    )
    monkeypatch.setattr(sra, "candidate_catalog", lambda _root=None: {"src/solaceo_autonomous/sample.py": ["VALUE"]})
    monkeypatch.setattr(sra, "build_source_archive", lambda _root: (b"zip", "a" * 64))

    class RetrySpendProvider:
        provider_id = "anthropic-claude:claude-haiku-5-5"

        def __init__(self) -> None:
            self.spent = 0.0

        def budget_report(self) -> dict[str, Any]:
            return {"spent_usd": self.spent, "limit_usd": 5.0}

    provider = RetrySpendProvider()
    draft_idx = 0

    def fake_select(*_args: Any) -> tuple[list[str], str]:
        provider.spent = round(provider.spent + 0.01, 8)
        return ["src/solaceo_autonomous/sample.py"], "Select sample file for testing."

    def fake_draft(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        nonlocal draft_idx
        draft_idx += 1
        provider.spent = round(provider.spent + 0.02, 8)
        return {
            "patch": f"patch-{draft_idx}",
            "patch_sha256": f"{draft_idx}" * 64,
            "summary": "Update VALUE constant.",
            "rationale": "Test retry spend reconciliation.",
            "risks": "Minimal fixture change.",
            "rollback": "Revert sample.py.",
        }

    step_fail = {"ok": False, "returncode": 1, "timed_out": False, "stdout": "", "stderr": "fail"}
    step_ok = {"ok": True, "returncode": 0, "timed_out": False, "stdout": "ok", "stderr": ""}

    def fake_modal(_snap: bytes, _patch: str, *, root: Path) -> dict[str, Any]:
        del root
        return {
            "archive_sha256": "a" * 64,
            "patch_sha256": f"{draft_idx}" * 64,
            "base_sha256": "b" * 64,
            "ok": False,
            "errors": ["pytest failed"],
            "patch_check": dict(step_ok),
            "patch_apply": dict(step_ok),
            "validations": {"compileall": dict(step_ok), "pytest": dict(step_fail)},
        }

    monkeypatch.setattr(sra, "select_files", fake_select)
    monkeypatch.setattr(sra, "draft_patch", fake_draft)
    monkeypatch.setattr(sra, "validate_on_modal", fake_modal)

    state_dir = tmp_path / "tasks"
    tid = "brain-rejected-spend-001"
    out = sra.prepare_validated_durable(
        "Improve rejected sample safely",
        task_id=tid,
        provider=provider,
        root=tmp_path,
        state_dir=state_dir,
        max_attempts=2,
    )
    assert out["status"] == "candidate_rejected"
    assert out["cycle_spent_usd"] == 0.05
    assert run_provenance.verify_payload(out["validation"], key_path=key_path) == "verified"

    state = dr.load_task(tid, state_dir=state_dir)
    assert state["budget"]["spent_usd"] == 0.05
    assert [row["actual_cost_usd"] for row in state["trace"]] == [0.01, 0.02, 0.02]

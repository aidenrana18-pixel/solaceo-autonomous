"""Tests for Wave 3 Task 4: signed goal selection, brain task pause/resume, 9-stage loop, and Modal dev eval."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import types
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from solaceo_autonomous import (
    agent_brain as brain,
    durable_runtime as dr,
    general_benchmark as gb,
    grounded_memory as gm,
    improvement_loop as loop,
    run_provenance as rp,
    self_repair_agent as sra,
    skill_review,
)
from solaceo_autonomous.general_benchmark_stats import build_general_report


def _dev_report(
    suite_file: str,
    *,
    agent_id: str = "candidate-agent",
    failures: tuple[int, ...] = (),
    failure_tag: str = "wrong_answer",
    confidence: float | None = 1.0,
    tool_calls: int = 3,
    created_utc: str | None = None,
) -> dict[str, Any]:
    suite, raw, exposure = gb.load_suite(gb.BENCHMARK_DIR / suite_file)
    episodes = []
    for index, task in enumerate(suite["tasks"]):
        success = index not in failures
        episodes.append({
            **{k: task[k] for k in ("task_id", "dimension", "family", "generator_id")},
            "success": success,
            "failure_tags": [] if success else [failure_tag],
            "tool_calls": tool_calls,
            "invalid_calls": 0,
            "constraint_violations": 0,
            "confidence": confidence,
            "brier_error": (confidence - float(success)) ** 2 if confidence is not None else None,
        })
    rep = build_general_report(
        suite=suite,
        suite_bytes=raw,
        episodes=episodes,
        agent_id=agent_id,
        claim_level="model_agent_evaluation",
        exposure_status=exposure,
        evaluator_paths=gb.EVALUATOR_FILES,
    )
    if created_utc is not None:
        rep["created_utc"] = created_utc
    return rep


def _setup_provenance_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    key_path = tmp_path / "runtime_state" / ".provenance.key"
    monkeypatch.delenv("SOLACEO_PROVENANCE_KEY", raising=False)
    monkeypatch.setattr(rp, "DEFAULT_KEY_PATH", key_path)
    return key_path


def test_goal_selection_ignores_unsigned_when_required_and_prefers_v2_over_v1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_provenance_key(tmp_path, monkeypatch)
    res_dir = tmp_path / "results"
    res_dir.mkdir()
    now = datetime.now(timezone.utc)

    # 1. Unsigned v1 failure + tampered signed frontier report
    unsigned_v1 = _dev_report(
        "general_suite_evidence_dev_v1.json",
        agent_id="agent-v1",
        failures=(0, 1),
        failure_tag="wrong_answer",
        created_utc=now.isoformat(),
    )
    tampered = rp.sign_payload(
        _dev_report(
            "general_suite_frontier_dev_v1.json",
            agent_id="tampered-agent",
            failures=(0,),
            failure_tag="tampered_fail",
            created_utc=now.isoformat(),
        )
    )
    tampered["agent_id"] = "forged-agent"

    (res_dir / "evidence_v1.json").write_text(
        json.dumps({"reports": {"v1": unsigned_v1}}), encoding="utf-8"
    )
    (res_dir / "tampered.json").write_text(
        json.dumps({"reports": {"t": tampered}}), encoding="utf-8"
    )

    # require_signature=True ignores unsigned and tampered -> default fallback goal
    goal_req, _reason_req = brain._goal_from_benchmark_evidence(res_dir, require_signature=True)
    assert goal_req == brain._DEFAULT_BENCHMARK_GOAL
    assert "tampered_fail" not in goal_req
    assert "wrong_answer" not in goal_req

    # require_signature=False still rejects tampered, reads unsigned v1
    goal_unreq, _ = brain._goal_from_benchmark_evidence(res_dir, require_signature=False)
    assert "wrong_answer" in goal_unreq
    assert "tampered_fail" not in goal_unreq

    # 2. Signed v1 (failing) + signed v2 (clean passing): v2 supersedes v1!
    signed_v1 = rp.sign_payload(
        _dev_report(
            "general_suite_evidence_dev_v1.json",
            agent_id="agent-v1",
            failures=(0, 1),
            failure_tag="legacy_v1_bug",
            created_utc=(now - timedelta(hours=1)).isoformat(),
        )
    )
    signed_v2_pass = rp.sign_payload(
        _dev_report(
            "general_suite_evidence_dev_v2.json",
            agent_id="agent-v2",
            failures=(),
            confidence=1.0,
            tool_calls=4,
            created_utc=now.isoformat(),
        )
    )
    (res_dir / "evidence_v1.json").write_text(
        json.dumps({"reports": {"v1": signed_v1}}), encoding="utf-8"
    )
    (res_dir / "evidence_v2.json").write_text(
        json.dumps({"reports": {"v2": signed_v2_pass}}), encoding="utf-8"
    )

    superseded_goal, _ = brain._goal_from_benchmark_evidence(res_dir, require_signature=True)
    assert superseded_goal == brain._DEFAULT_BENCHMARK_GOAL
    assert "legacy_v1_bug" not in superseded_goal
    assert "solaceo-general-capability-evidence-dev " not in superseded_goal

    # build_decision(require_signature=True, use_benchmark_evidence=True) falls back cleanly
    # to self_model["program_level_priority"]["goal"] when no signed dev report has a signal.
    fake_model = {
        "architecture": {
            "self_repair_components": {
                "candidate_agent": True,
                "restricted_modal_runner": True,
                "owner_approval_package": True,
                "passing_package_currently_discoverable": False,
                "passed_candidate_packages": [],
            }
        },
        "program_level_priority": {"goal": "Self-model fallback program priority goal."},
    }
    monkeypatch.setattr(brain, "build_self_model", lambda: fake_model)
    monkeypatch.setattr(brain, "_pending_packages", lambda _m: [])
    monkeypatch.setattr(brain, "REPO_ROOT", tmp_path)
    (tmp_path / "benchmarks").mkdir(exist_ok=True)
    # Place results under tmp_path / benchmarks / results
    monkeypatch.setattr(
        brain,
        "_goal_from_benchmark_evidence",
        lambda require_signature=False, _orig=brain._goal_from_benchmark_evidence: _orig(
            res_dir, require_signature=require_signature
        ),
    )

    fallback_decision = brain.build_decision(require_signature=True, use_benchmark_evidence=True)
    assert fallback_decision["status"] == "ready_to_work"
    assert fallback_decision["goal"] == "Self-model fallback program priority goal."

    # When signed v2 has a calibration gap, it IS selected even with passing_package=False
    signed_v2_cal = rp.sign_payload(
        _dev_report(
            "general_suite_evidence_dev_v2.json",
            agent_id="agent-v2",
            failures=(),
            confidence=0.80,
            tool_calls=4,
            created_utc=(now + timedelta(minutes=1)).isoformat(),
        )
    )
    (res_dir / "evidence_v2.json").write_text(
        json.dumps({"reports": {"v2": signed_v2_cal}}), encoding="utf-8"
    )
    targeted_decision = brain.build_decision(require_signature=True, use_benchmark_evidence=True)
    assert "solaceo-general-capability-evidence-dev-v2" in targeted_decision["goal"]
    assert "abs_calibration_gap" in targeted_decision["goal"]
    assert "legacy_v1_bug" not in targeted_decision["goal"]


def test_signed_target_guides_goals_and_review_without_baseline_shopping(tmp_path, monkeypatch):
    _setup_provenance_key(tmp_path, monkeypatch)
    for suite in ("general_suite_evidence_dev_v2.json", "general_suite_hard_v2_dev_v1.json"):
        raw = rp.sign_payload(_dev_report(suite, agent_id=brain.RAW_AGENT_ID))
        weak = rp.sign_payload(_dev_report(suite, agent_id="specialist", failures=(0, 1)))
        unified = rp.sign_payload(_dev_report(suite, agent_id=brain.UNIFIED_AGENT_ID))
        # Misleading display names must not change the signed identity.
        bundle = rp.sign_payload({"reports": {"unified": weak, "control": raw, "other": unified}})
        (tmp_path / suite).write_text(json.dumps(bundle))

    goal, _ = brain._goal_from_benchmark_evidence(tmp_path, require_signature=True)
    assert goal == brain._DEFAULT_BENCHMARK_GOAL
    review = loop._read_only_skill_review(tmp_path)
    assert review["decision"] == "ineligible"
    assert review["evidence"][0]["baseline_wins"] == review["evidence"][0]["tasks"]

    failing = rp.sign_payload(_dev_report(
        suite, agent_id=brain.UNIFIED_AGENT_ID, failures=(1,), failure_tag="target_failure",
    ))
    (tmp_path / suite).write_text(json.dumps(rp.sign_payload({"reports": {"a": weak, "b": failing}})))
    goal, _ = brain._goal_from_benchmark_evidence(tmp_path, require_signature=True)
    assert "target_failure" in goal
    assert loop._read_only_skill_review(tmp_path)["decision"] == "skipped"


def test_receipts_follow_exact_owner_decisions(tmp_path, monkeypatch):
    package = {"package_id": "improvement-20261217T120000Z-0123456789ab",
               "patch_sha256": "a" * 64, "package_sha256": "b" * 64}
    state = {"updated_utc": "2026-12-17T12:00:00Z", "status": "completed",
             "context": {"finalize_or_retry": {"status": "awaiting_owner_approval", "package": package}}}
    monkeypatch.setattr(brain, "APPROVAL_DIR", tmp_path)
    monkeypatch.setattr(brain.durable_runtime, "load_task", lambda _: state)

    def status():
        rows = brain.improvement_history([{"task_id": "brain-test"}])
        assert "private reason" not in str(rows)
        return rows[0]["status"]

    assert status() == "awaiting_owner_approval"
    applied = tmp_path / (package["package_id"] + ".json")
    rejected = tmp_path / (package["package_id"] + ".rejected.json")
    rejected.write_text(json.dumps({"package_id": package["package_id"], "status": "rejected_by_owner",
                                    "reason": "private reason"}))
    rejected.chmod(0o600)
    assert status() == "rejected_by_owner"
    record = {**package, "schema_version": "solaceo-improvement-approval-v1",
              "approval_method": "explicit_cli_patch_sha256",
              "apply_status": "approved_and_applied", "approved_digest": package["patch_sha256"]}
    applied.write_text(json.dumps(record))
    applied.chmod(0o600)
    assert status() == "decision_unverified"
    rejected.unlink()
    assert status() == "approved_and_applied"
    applied.write_text(json.dumps({**record, "approved_digest": "0" * 64}))
    assert status() == "decision_unverified"
    applied.write_text("corrupt")
    assert status() == "decision_unverified"


def test_pause_and_resume_brain_task_preserves_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_provenance_key(tmp_path, monkeypatch)
    state_dir = tmp_path / "tasks"
    mem_path = tmp_path / "memory.jsonl"

    orig_load = dr.load_task
    orig_list = dr.list_tasks
    orig_pause = dr.request_pause
    orig_record = gm.record_memory
    monkeypatch.setattr(dr, "load_task", lambda tid, *, state_dir=state_dir: orig_load(tid, state_dir=state_dir))
    monkeypatch.setattr(dr, "list_tasks", lambda *, state_dir=state_dir: orig_list(state_dir=state_dir))
    monkeypatch.setattr(dr, "request_pause", lambda tid, *, state_dir=state_dir: orig_pause(tid, state_dir=state_dir))
    monkeypatch.setattr(gm, "DEFAULT_MEMORY_PATH", mem_path)
    monkeypatch.setattr(
        gm,
        "record_memory",
        lambda **kw: orig_record(**{**kw, "memory_path": kw.get("memory_path", mem_path)}),
    )
    monkeypatch.setattr(brain, "pending_approval_details", lambda: [])

    # 1. Non-brain-* and non-interrupted rejections
    with pytest.raises(ValueError, match="brain-"):
        brain.pause_brain_task("repair-001")
    with pytest.raises(ValueError, match="brain-"):
        brain.resume_brain_task("repair-001")

    dr.create_task("brain-pending-01", "Pending brain task goal", ["step1"], state_dir=state_dir)
    with pytest.raises(ValueError, match="not 'interrupted'"):
        brain.resume_brain_task("brain-pending-01")

    # Cooperative pause transitions pending brain-* task to interrupted & can_resume=True
    paused = brain.pause_brain_task("brain-pending-01")
    assert paused["status"] == "interrupted"
    telemetry = brain.brain_telemetry()
    assert set(telemetry) == {"approvals", "tasks", "memory", "improvement_history"}
    assert telemetry["tasks"][0]["can_resume"] is True

    # 2. Real step-1 durable checkpoint -> pause -> resume lifecycle
    repo = tmp_path / "repo"
    sample = repo / "src" / "solaceo_autonomous" / "sample.py"
    sample.parent.mkdir(parents=True)
    sample.write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "README.md").write_text("Fixture\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Resume Test"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True)

    tid = "brain-20261216T000001000000Z-abcdef"
    counts = {"select": 0, "draft": 0, "modal": 0}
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
        lambda: {"evidence": {"scorecard_sha256": "a" * 64}, "program_level_priority": {"goal": "Improve sample cleanly"}},
    )
    monkeypatch.setattr(sra, "candidate_catalog", lambda _root=None: {"src/solaceo_autonomous/sample.py": ["VALUE"]})

    def fake_select(*_args: Any) -> tuple[list[str], str]:
        counts["select"] += 1
        return ["src/solaceo_autonomous/sample.py"], "Selected sample."

    def fake_draft(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        counts["draft"] += 1
        return {
            "patch": patch_text,
            "patch_sha256": patch_sha,
            "summary": "Update VALUE cleanly.",
            "rationale": "Resumed cycle patch rationale.",
            "risks": "Minimal isolated edit.",
            "rollback": "git checkout -- src/solaceo_autonomous/sample.py",
        }

    ok_step = {"ok": True, "returncode": 0, "timed_out": False, "stdout": "ok", "stderr": ""}

    def fake_modal(snapshot: bytes, _patch: str, *, root: Path) -> dict[str, Any]:
        counts["modal"] += 1
        return {
            "archive_sha256": hashlib.sha256(snapshot).hexdigest(),
            "patch_sha256": patch_sha,
            "base_sha256": sra._archive_tree_sha256(snapshot),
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

    class DummyProvider:
        provider_id = "local-ollama"

        def health(self) -> dict[str, bool]:
            return {"model_available": True}

    paused_run = sra.prepare_validated_durable(
        "Improve sample cleanly",
        task_id=tid,
        provider=DummyProvider(),
        root=repo,
        state_dir=state_dir,
        stop_after_steps=1,
    )
    assert paused_run["status"] == "interrupted"
    assert counts == {"select": 1, "draft": 0, "modal": 0}

    # Direct and resumed work must honor the same stop switch before contacting a provider.
    with monkeypatch.context() as stopped:
        stopped.setattr(brain, "kill_switch_engaged", lambda: True)
        stopped.setattr(brain, "prepare_validated_durable", lambda *a, **k: pytest.fail("ran work"))
        decision = {"action": "prepare_and_validate_candidate", "goal": "Test stop switch"}
        assert brain.execute_one_cycle(decision, provider=object())["reason"] == "kill_switch_engaged"
        assert brain.resume_brain_task(tid, provider=object())["status"] == "stopped"
        assert dr.load_task(tid, state_dir=state_dir)["status"] == "interrupted"

    # Ollama unavailable blocks resume without disturbing interrupted checkpoint
    class UnavailableOllama:
        @classmethod
        def from_project_config(cls) -> "UnavailableOllama":
            return cls()

        def health(self) -> dict[str, bool]:
            return {"model_available": False}

    monkeypatch.setattr(brain, "OllamaProposalProvider", UnavailableOllama)
    blocked = brain.resume_brain_task(tid, provider_choice="local")
    assert blocked["status"] == "blocked_model_unavailable"
    assert dr.load_task(tid, state_dir=state_dir)["status"] == "interrupted"

    # API-key redaction + failure memory logging on resume error
    secret = "sk-ant-secret-resume-leak-test"
    monkeypatch.setattr(brain, "_setting", lambda name, default="": secret if name == "ANTHROPIC_API_KEY" else default)

    class ClaudeFailProvider:
        def budget_report(self) -> dict[str, Any]:
            return {"spent_usd": 0.02, "calls": 1}

    orig_prepare_durable = sra.prepare_validated_durable
    monkeypatch.setattr(
        brain,
        "prepare_validated_durable",
        lambda *_a, **_kw: (_ for _ in ()).throw(ValueError(f"boom {secret}")),
    )
    failed_resume = brain.resume_brain_task(tid, provider_choice="claude", provider=ClaudeFailProvider())
    assert failed_resume["status"] == "work_failed"
    assert "[redacted]" in failed_resume["reason"]
    assert secret not in failed_resume["reason"]
    assert failed_resume["claude_api_usage"] == {"spent_usd": 0.02, "calls": 1}

    # Successful resume reuses completed select_files step and records episode
    monkeypatch.setattr(
        brain,
        "prepare_validated_durable",
        lambda goal, *, task_id, provider: orig_prepare_durable(
            goal, task_id=task_id, provider=provider, root=repo, state_dir=state_dir
        ),
    )
    resumed = brain.resume_brain_task(tid, provider_choice="local", provider=DummyProvider())
    assert resumed["status"] == "awaiting_owner_approval"
    assert resumed["resumed"] is True
    assert resumed["durable_task_id"] == tid
    assert counts == {"select": 1, "draft": 1, "modal": 1}

    mem_entries = gm._load_entries(mem_path)
    assert any(
        e["kind"] == "episode"
        and e["provenance"] == f"runtime_state/tasks/{tid}.json"
        and "resumed" in e["claim"]
        for e in mem_entries
    )
    assert all(secret not in json.dumps(e) for e in mem_entries)
    assert set(brain.brain_telemetry()) == {"approvals", "tasks", "memory", "improvement_history"}


def test_improvement_loop_runs_research_evaluate_learn_and_stops_for_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_provenance_key(tmp_path, monkeypatch)
    mem_path = tmp_path / "memory.jsonl"
    pub_fact = gm.record_memory(
        kind="fact",
        topic_key="benchmark/frontier-note",
        claim="Evidence synthesis tasks require inspecting all records before deciding.",
        provenance="benchmarks/results/frontier.json",
        scope="research_public",
        memory_path=mem_path,
    )
    # Private memory must NOT leak into public research_context
    gm.record_memory(
        kind="failure",
        topic_key="downstream/private-note",
        claim="Internal downstream note about evidence synthesis tasks.",
        provenance="docs/scorecard.json",
        scope="research_internal",
        memory_path=mem_path,
    )
    pub_skill = gm.synthesize_skill(
        skill_name="evidence-inspection",
        checklist="Inspect records and verify provenance before submitting.",
        provenance="skill-review:fixture",
        scope="research_public",
        memory_path=mem_path,
    )
    mem_bytes_before = mem_path.read_bytes()

    # Build >=2 disjoint signed dev suites with an improving (base, cand) pair
    # plus an unsigned pair that must be ignored.
    res_dir = tmp_path / "benchmarks" / "results"
    res_dir.mkdir(parents=True)
    now = datetime.now(timezone.utc)
    pair1_base = rp.sign_payload(_dev_report("general_suite_frontier_dev_v1.json", agent_id="base", failures=(0,), created_utc=now.isoformat()))
    pair1_cand = rp.sign_payload(_dev_report("general_suite_frontier_dev_v1.json", agent_id="cand", failures=(), created_utc=now.isoformat()))
    pair2_base = rp.sign_payload(_dev_report("general_suite_evidence_dev_v1.json", agent_id="base", failures=(0,), created_utc=now.isoformat()))
    pair2_cand = rp.sign_payload(_dev_report("general_suite_evidence_dev_v1.json", agent_id="cand", failures=(), created_utc=now.isoformat()))
    unsigned_extra = _dev_report("general_suite_hard_dev_v1.json", agent_id="unsigned", failures=(0,), created_utc=now.isoformat())

    (res_dir / "pair1.json").write_text(json.dumps({"reports": {"b": pair1_base, "c": pair1_cand}}), encoding="utf-8")
    (res_dir / "pair2.json").write_text(json.dumps({"reports": {"b": pair2_base, "c": pair2_cand}}), encoding="utf-8")
    (res_dir / "unsigned.json").write_text(json.dumps({"reports": {"u": unsigned_extra}}), encoding="utf-8")

    # Point runner + repo fixtures onto tmp_path
    runner = tmp_path / "scripts" / "modal" / "solaceo_self_repair_runner.py"
    runner.parent.mkdir(parents=True)
    runner.write_text("# stub runner path\n", encoding="utf-8")
    (tmp_path / "src" / "solaceo_autonomous").mkdir(parents=True)
    (tmp_path / "src" / "solaceo_autonomous" / "sample.py").write_text("VALUE = 1\n", encoding="utf-8")

    monkeypatch.setattr(brain, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(loop, "kill_switch_engaged", lambda: False)
    monkeypatch.setattr(
        loop,
        "configured_provider",
        lambda choice: types.SimpleNamespace(
            provider_id=choice,
            budget_report=lambda: {"spent_usd": 0.03, "calls": 2},
        ),
    )
    orig_retrieve = gm.retrieve_memories
    monkeypatch.setattr(
        gm,
        "retrieve_memories",
        lambda q, allowed_scopes=None, limit=10, **_kw: orig_retrieve(
            q, allowed_scopes=allowed_scopes, limit=limit, memory_path=mem_path
        ),
    )
    monkeypatch.setattr(
        gm,
        "retrieve_skills",
        lambda q, limit=5, **_kw: orig_retrieve(
            q, allowed_scopes={"research_public"}, kinds={"skill"}, active_only=True, limit=limit, memory_path=mem_path
        ),
    )

    seen_decision_kwargs: list[dict[str, Any]] = []

    def fake_build_decision(*, goal: str | None = None, require_signature: bool = False, use_benchmark_evidence: bool | None = None) -> dict[str, Any]:
        seen_decision_kwargs.append({
            "goal": goal,
            "require_signature": require_signature,
            "use_benchmark_evidence": use_benchmark_evidence,
        })
        return {
            "status": "ready_to_work",
            "action": "prepare_and_validate_candidate",
            "reason": "Signed development benchmark gap.",
            "goal": goal or "Improve evidence inspection and provenance.",
            "packages": [],
        }

    patch_text = (
        "diff --git a/src/solaceo_autonomous/sample.py b/src/solaceo_autonomous/sample.py\n"
        "--- a/src/solaceo_autonomous/sample.py\n"
        "+++ b/src/solaceo_autonomous/sample.py\n"
        "@@ -1 +1 @@\n"
        "-VALUE = 1\n"
        "+VALUE = 2\n"
    )
    monkeypatch.setattr(loop.brain, "build_decision", fake_build_decision)
    monkeypatch.setattr(
        loop.brain,
        "execute_one_cycle",
        lambda decision, provider=None: {
            **decision,
            "status": "awaiting_owner_approval",
            "durable_task_id": "brain-loop-test-001",
            "result": {
                "status": "awaiting_owner_approval",
                "package": {"package_id": "improvement-20261216-001", "patch": patch_text},
                "summary": "Bounded fix ready for owner approval.",
                "risks": "Minimal isolated edit.",
                "attempts": [{"attempt": 1}],
            },
        },
    )

    requested = "benchmarks/general_capability/general_suite_evidence_dev_v2.json"
    modal_commands: list[list[str]] = []

    def fake_modal_run(command: list[str], *, cwd: Path, **_kw: Any) -> subprocess.CompletedProcess[str]:
        assert cwd == tmp_path
        modal_commands.append(command)
        src_zip = Path(command[command.index("--source-archive") + 1]).read_bytes()
        patch_val = Path(command[command.index("--patch-file") + 1]).read_text(encoding="utf-8")
        out_path = Path(command[command.index("--out") + 1])
        out_path.write_text(
            json.dumps({
                "ok": True,
                "archive_sha256": hashlib.sha256(src_zip).hexdigest(),
                "patch_sha256": hashlib.sha256(patch_val.encode("utf-8")).hexdigest(),
                "base_sha256": sra._archive_tree_sha256(src_zip),
                "dev_evaluation": {
                    "ok": True,
                    "returncode": 0,
                    "suite": requested,
                },
            }),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0, stdout="ok", stderr="")

    monkeypatch.setattr(loop.subprocess, "run", fake_modal_run)
    orig_review = skill_review.review_evidence_skill
    seen_review_calls: list[dict[str, Any]] = []

    def spy_review(comparisons: Any, **kwargs: Any) -> dict[str, Any]:
        seen_review_calls.append({"count": len(comparisons), **kwargs})
        assert kwargs.get("activate") is False
        assert kwargs.get("require_signature") is True
        return orig_review(comparisons, **kwargs)

    monkeypatch.setattr(loop.skill_review, "review_evidence_skill", spy_review)

    result = loop.run_loop(provider_choice="local", max_cycles=2, evaluate_dev=True, evaluate_suite=requested)

    # 1. Observe/Identify used signed evidence
    assert seen_decision_kwargs == [{
        "goal": None,
        "require_signature": True,
        "use_benchmark_evidence": True,
    }]
    # 2. Research attached bounded public memory + skills (excluding research_internal)
    assert pub_fact["memory_id"] in result["research_context"]["memory_ids"]
    assert pub_skill["topic_key"] in result["research_context"]["skill_topics"]
    assert result["research_context"]["count"] >= 2
    assert all("private-note" not in topic for topic in result["research_context"]["skill_topics"])

    # 3. Modal --evaluate-dev ran deterministically (never host, never held_back)
    assert len(modal_commands) == 1
    assert "--evaluate-dev" in modal_commands[0]
    assert modal_commands[0][modal_commands[0].index("--evaluate-suite") + 1] == requested
    assert all("held_back" not in arg for arg in modal_commands[0])
    assert result["evaluation"]["status"] == "passed"
    assert result["evaluation"]["ok"] is True

    # 4. Read-only Learn ran skill_review(..., activate=False) and NEVER mutated memory.jsonl
    assert len(seen_review_calls) == 1
    assert result["skill_review"]["decision"] == "eligible"
    assert mem_path.read_bytes() == mem_bytes_before

    # 5. Request Approval halt + 9 stages + applied=False
    assert result["status"] == "awaiting_owner_approval"
    assert result["applied"] is False
    assert result["package"]["package_id"] == "improvement-20261216-001"
    assert result["summary"] == "Bounded fix ready for owner approval."
    assert result["risks"] == "Minimal isolated edit."
    assert result["provider_usage"] == {"spent_usd": 0.03, "calls": 2}
    assert set(result["stages"]) == {
        "observe", "identify", "research", "plan", "implement",
        "test", "evaluate", "learn", "request_approval",
    }
    assert result["stages"]["request_approval"]["applied"] is False

    # 6. Insufficient signed pairs returns skipped cleanly
    (res_dir / "pair2.json").unlink()
    skipped_res = loop.run_loop(provider_choice="local", max_cycles=1, evaluate_dev=False)
    assert skipped_res["skill_review"] == {"decision": "skipped", "reason": "insufficient_signed_pairs"}
    assert skipped_res["evaluation"] == {"status": "skipped", "reason": "evaluate_dev_disabled"}

    # 7. Rejects --evaluate-dev with held_back suites (Python & CLI)
    with pytest.raises(ValueError, match="prohibits held-back"):
        loop.run_loop(
            evaluate_dev=True,
            evaluate_suite="benchmarks/general_capability/general_suite_held_back_v1.json",
        )
    with pytest.raises(SystemExit) as cli_exc:
        loop.main([
            "--execute", "--evaluate-dev", "--evaluate-suite",
            "benchmarks/general_capability/general_suite_held_back_v1.json",
        ])
    assert cli_exc.value.code == 2
    with pytest.raises(SystemExit) as no_exec_exc:
        loop.main(["--evaluate-dev"])
    assert no_exec_exc.value.code == 2


def test_modal_self_repair_runner_evaluate_dev_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Stub `modal` when not installed in local venv so the runner module loads and is verified directly.
    if "modal" not in sys.modules:
        class _FakeImage:
            @classmethod
            def debian_slim(cls, **_kw: Any) -> "_FakeImage":
                return cls()

            def apt_install(self, *_a: Any) -> "_FakeImage":
                return self

            def pip_install(self, *_a: Any) -> "_FakeImage":
                return self

        class _FakeRemoteFn:
            def __init__(self, fn: Any) -> None:
                self._fn = fn
                self.remote = fn
                self.local = fn

            def __call__(self, *args: Any, **kwargs: Any) -> Any:
                return self._fn(*args, **kwargs)

        class _FakeApp:
            def __init__(self, **_kw: Any) -> None:
                pass

            def function(self, **_kw: Any):
                return lambda fn: _FakeRemoteFn(fn)

            def local_entrypoint(self):
                return lambda fn: fn

        fake_modal = types.SimpleNamespace(Image=_FakeImage, App=_FakeApp)
        monkeypatch.setitem(sys.modules, "modal", fake_modal)

    runner_path = (
        Path(__file__).resolve().parents[1] / "scripts" / "modal" / "solaceo_self_repair_runner.py"
    )
    spec = importlib.util.spec_from_file_location("solaceo_self_repair_runner_test", runner_path)
    assert spec is not None and spec.loader is not None
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)

    # Create a tiny valid snapshot archive containing a dev suite and sample module
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("src/solaceo_autonomous/sample.py", "VALUE = 1\n")
        other = "benchmarks/general_capability/general_suite_evidence_dev_v2.json"
        entries = []
        for name in (runner.DEV_EVAL_SUITE, other):
            raw = json.dumps({"suite_id": Path(name).stem, "split": "development"}).encode()
            zf.writestr(name, raw)
            entries.append({**json.loads(raw), "path": name, "sha256": hashlib.sha256(raw).hexdigest()})
        zf.writestr("benchmarks/general_capability/manifest.json", json.dumps({"suites": entries}))
        zf.writestr("benchmarks/general_capability/unregistered.json", raw)
    snapshot = buf.getvalue()
    patch = (
        "diff --git a/src/solaceo_autonomous/sample.py b/src/solaceo_autonomous/sample.py\n"
        "--- a/src/solaceo_autonomous/sample.py\n"
        "+++ b/src/solaceo_autonomous/sample.py\n"
        "@@ -1 +1 @@\n"
        "-VALUE = 1\n"
        "+VALUE = 2\n"
    )

    seen_calls: list[tuple[tuple[str, ...], dict[str, str]]] = []

    def fake_run_process(argv: tuple[str, ...], _cwd: Path, env: dict[str, str], timeout: int = 600) -> dict[str, Any]:
        del timeout
        seen_calls.append((argv, dict(env)))
        return {
            "argv": list(argv),
            "returncode": 0,
            "timed_out": False,
            "stdout": "ok",
            "stderr": "",
        }

    monkeypatch.setattr(runner, "_run_process", fake_run_process)

    # evaluate_dev=False: does NOT run general_benchmark
    base_res = runner.validate_candidate(snapshot, patch, evaluate_dev=False)
    assert base_res["ok"] is True
    assert "dev_evaluation" not in base_res
    assert not any("general_benchmark" in " ".join(argv) for argv, _ in seen_calls)

    # evaluate_dev=True: runs general_benchmark --run-baselines on dev_v1 with zero secrets
    seen_calls.clear()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-should-not-enter-modal-env")
    eval_res = runner.validate_candidate(snapshot, patch, evaluate_dev=True)
    assert eval_res["ok"] is True
    assert eval_res["dev_evaluation"]["ok"] is True
    assert eval_res["dev_evaluation"]["suite"] == "benchmarks/general_capability/general_suite_dev_v1.json"
    eval_calls = [(argv, env) for argv, env in seen_calls if "general_benchmark" in " ".join(argv)]
    assert len(eval_calls) == 1
    eval_argv, eval_env = eval_calls[0]
    assert list(eval_argv[1:]) == [
        "-m",
        "solaceo_autonomous.general_benchmark",
        "--run-baselines",
        "--suite",
        "benchmarks/general_capability/general_suite_dev_v1.json",
    ]
    assert "ANTHROPIC_API_KEY" not in eval_env
    assert "SOLACEO_PROVENANCE_KEY" not in eval_env

    # CLI main(..., evaluate_dev=True) forwards evaluate_dev and writes JSON
    src_file = tmp_path / "src.zip"
    patch_file = tmp_path / "cand.diff"
    out_file = tmp_path / "out.json"
    src_file.write_bytes(snapshot)
    patch_file.write_text(patch, encoding="utf-8")
    runner.main(str(src_file), str(patch_file), str(out_file), evaluate_dev=True, evaluate_suite=other)
    written = json.loads(out_file.read_text(encoding="utf-8"))
    assert written["ok"] is True
    assert written["dev_evaluation"]["ok"] is True
    assert written["dev_evaluation"]["suite"] == other
    assert seen_calls[-1][0][-2:] == ("--suite", other)
    for invalid in ("../bad.json", "benchmarks/general_capability/../bad.json",
                    "benchmarks/general_capability/held_back.json",
                    "benchmarks/general_capability/unregistered.json"):
        seen_calls.clear()
        rejected = runner.validate_candidate(snapshot, patch, evaluate_dev=True, evaluate_suite=invalid)
        assert rejected["ok"] is False
        assert not seen_calls

    # When pytest fails, evaluate_dev skips running general_benchmark
    def fail_pytest(argv: tuple[str, ...], _cwd: Path, env: dict[str, str], timeout: int = 600) -> dict[str, Any]:
        del timeout, env
        is_pytest = "pytest" in argv
        return {"argv": list(argv), "returncode": 1 if is_pytest else 0, "timed_out": False, "stdout": "", "stderr": ""}

    monkeypatch.setattr(runner, "_run_process", fail_pytest)
    skipped_eval = runner.validate_candidate(snapshot, patch, evaluate_dev=True)
    assert skipped_eval["ok"] is False
    assert skipped_eval["dev_evaluation"]["skipped"] is True

    # When dev_evaluation fails, overall ok flips False
    def fail_eval(argv: tuple[str, ...], _cwd: Path, env: dict[str, str], timeout: int = 600) -> dict[str, Any]:
        del timeout, env
        is_bench = "general_benchmark" in " ".join(argv)
        return {"argv": list(argv), "returncode": 1 if is_bench else 0, "timed_out": False, "stdout": "", "stderr": "fail"}

    monkeypatch.setattr(runner, "_run_process", fail_eval)
    failed_eval = runner.validate_candidate(snapshot, patch, evaluate_dev=True)
    assert failed_eval["ok"] is False
    assert failed_eval["dev_evaluation"]["ok"] is False

    # Non-development suite inside snapshot is refused
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("src/solaceo_autonomous/sample.py", "VALUE = 1\n")
        zf.writestr(
            "benchmarks/general_capability/general_suite_dev_v1.json",
            json.dumps({"suite_id": "forged", "split": "held_back"}),
        )
    monkeypatch.setattr(runner, "_run_process", fake_run_process)
    refused = runner.validate_candidate(bad_buf.getvalue(), patch, evaluate_dev=True)
    assert refused["ok"] is False
    assert refused["dev_evaluation"]["ok"] is False


def test_improvement_loop_cli_and_package_path_evaluation_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(loop, "kill_switch_engaged", lambda: False)
    monkeypatch.setattr(brain, "REPO_ROOT", tmp_path)

    # Preview mode uses signed evidence path cleanly
    monkeypatch.setattr(
        loop.brain,
        "build_decision",
        lambda **kw: {
            "status": "ready_to_work",
            "action": "prepare_and_validate_candidate",
            "goal": "Signed preview goal check.",
            "seen_kwargs": kw,
        },
    )
    assert loop.main([]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["preview"] is True
    assert preview["seen_kwargs"] == {
        "goal": None,
        "require_signature": True,
        "use_benchmark_evidence": True,
    }

    # History mode
    monkeypatch.setattr(loop.brain.durable_runtime, "list_tasks", lambda: [])
    assert loop.main(["--history"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "history", "cycles": []}

    # _evaluate_candidate_dev reads patch from package_path and catches digest mismatch
    pkg_file = tmp_path / "pkg.json"
    patch_text = (
        "diff --git a/src/solaceo_autonomous/sample.py b/src/solaceo_autonomous/sample.py\n"
        "--- a/src/solaceo_autonomous/sample.py\n"
        "+++ b/src/solaceo_autonomous/sample.py\n"
        "@@ -1 +1 @@\n"
        "-VALUE = 1\n"
        "+VALUE = 2\n"
    )
    pkg_file.write_text(json.dumps({"patch": patch_text}), encoding="utf-8")
    (tmp_path / "src" / "solaceo_autonomous").mkdir(parents=True)
    (tmp_path / "src" / "solaceo_autonomous" / "sample.py").write_text("VALUE = 1\n", encoding="utf-8")
    runner = tmp_path / "scripts" / "modal" / "solaceo_self_repair_runner.py"
    runner.parent.mkdir(parents=True)
    runner.write_text("# stub\n", encoding="utf-8")

    def mismatch_modal(command: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        out_path = Path(command[command.index("--out") + 1])
        out_path.write_text(
            json.dumps({"ok": True, "archive_sha256": "0" * 64, "patch_sha256": "0" * 64, "base_sha256": "0" * 64}),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(loop.subprocess, "run", mismatch_modal)
    mismatch_res = loop._evaluate_candidate_dev({"package_path": str(pkg_file)}, root=tmp_path)
    assert mismatch_res["status"] == "failed"
    assert "does not match" in mismatch_res["reason"]

    def wrong_suite(command: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        snapshot = Path(command[command.index("--source-archive") + 1]).read_bytes()
        Path(command[command.index("--out") + 1]).write_text(json.dumps({
            "ok": True, "archive_sha256": hashlib.sha256(snapshot).hexdigest(),
            "base_sha256": loop._archive_tree_sha256(snapshot),
            "patch_sha256": hashlib.sha256(patch_text.encode()).hexdigest(),
            "dev_evaluation": {"ok": True, "suite": "other.json"},
        }))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(loop.subprocess, "run", wrong_suite)
    rejected = loop._evaluate_candidate_dev({"package_path": str(pkg_file)}, root=tmp_path)
    assert rejected["ok"] is False and "suite" in rejected["reason"]

    # Main --execute --evaluate-dev passes evaluate_dev=True to run_loop
    seen_args: dict[str, Any] = {}

    def fake_run_loop(**kw: Any) -> dict[str, Any]:
        seen_args.update(kw)
        return {"status": "awaiting_owner_approval", "applied": False}

    monkeypatch.setattr(loop, "run_loop", fake_run_loop)
    assert loop.main(["--execute", "--evaluate-dev", "--goal", "Test evaluate dev CLI forwarding."]) == 0
    assert seen_args["evaluate_dev"] is True
    assert json.loads(capsys.readouterr().out)["applied"] is False

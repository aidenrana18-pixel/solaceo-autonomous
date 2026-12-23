"""Fail-closed policy tests for learning skills from benchmark reports."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from solaceo_autonomous import general_benchmark as gb
from solaceo_autonomous import grounded_memory as gm


def _evaluator_digest() -> str:
    digest = hashlib.sha256()
    for path in sorted(gb.EVALUATOR_FILES, key=lambda item: item.as_posix()):
        digest.update(hashlib.sha256(path.read_bytes()).hexdigest().encode("ascii"))
    return digest.hexdigest()


def _report(
    suite_path: Path = gb.DEFAULT_DEV_SUITE,
    *,
    agent_id: str = "test-agent",
    failed_task_ids: set[str] | None = None,
    constraint_failure_ids: set[str] | None = None,
) -> dict:
    suite, raw, exposure = gb.load_suite(suite_path)
    tasks = suite["tasks"]
    if failed_task_ids is None:
        default_wins = round(len(tasks) * 0.75)
        failed_task_ids = {task["task_id"] for task in tasks[default_wins:]}
    else:
        failed_task_ids = set(failed_task_ids)
    if constraint_failure_ids is None:
        constraint_failure_ids = {sorted(failed_task_ids)[0]} if failed_task_ids else set()
    else:
        constraint_failure_ids = set(constraint_failure_ids)
    wins = len(tasks) - len(failed_task_ids)
    first_success_id = next(task["task_id"] for task in tasks if task["task_id"] not in failed_task_ids)
    episodes = []
    for task in tasks:
        success = task["task_id"] not in failed_task_ids
        failure_tags = [] if success else [
            "constraint_violation" if task["task_id"] in constraint_failure_ids else "wrong_answer"
        ]
        confidence = 0.7 if task["task_id"] == first_success_id else None
        brier_error = round((confidence - (1.0 if success else 0.0)) ** 2, 6) if confidence is not None else None
        episodes.append({
            "task_id": task["task_id"],
            "dimension": task["dimension"],
            "family": task["family"],
            "generator_id": task["generator_id"],
            "success": success,
            "failure_tags": failure_tags,
            "tool_calls": 8,
            "confidence": confidence,
            "brier_error": brier_error,
        })
    by_dimension: dict[str, dict[str, int | float]] = {}
    for dimension in {episode["dimension"] for episode in episodes}:
        dimension_episodes = [episode for episode in episodes if episode["dimension"] == dimension]
        dimension_wins = sum(1 for episode in dimension_episodes if episode["success"])
        by_dimension[dimension] = {
            "k": dimension_wins,
            "n": len(dimension_episodes),
            "rate": round(dimension_wins / len(dimension_episodes), 6),
        }
    taxonomy: dict[str, dict[str, object]] = {}
    for episode in episodes:
        if episode["success"]:
            continue
        tag = episode["failure_tags"][0]
        info = taxonomy.setdefault(tag, {"count": 0, "task_ids": []})
        info["count"] = int(info["count"]) + 1
        info["task_ids"].append(episode["task_id"])
    scored_episodes = [episode for episode in episodes if episode["confidence"] is not None]
    mean_confidence = sum(episode["confidence"] for episode in scored_episodes) / len(scored_episodes)
    empirical_accuracy = sum(1.0 if episode["success"] else 0.0 for episode in scored_episodes) / len(scored_episodes)
    return {
        "report_version": "solaceo-general-capability-report-v2",
        "suite_id": suite["suite_id"],
        "suite_version": suite["version"],
        "split": suite["split"],
        "exposure_status": exposure,
        "suite_sha256": hashlib.sha256(raw).hexdigest(),
        "evaluator_sha256": _evaluator_digest(),
        "agent_id": agent_id,
        "created_utc": "2026-12-16T00:00:00+00:00",
        "claim_level": "model_agent_evaluation",
        "model_capability_evidence": True,
        "overall": {
            "k": wins,
            "n": len(tasks),
            "rate": round(wins / len(tasks), 6),
            "mean_tool_calls": 8.0,
        },
        "calibration": {
            "count": len(scored_episodes),
            "mean_confidence": round(mean_confidence, 6),
            "empirical_accuracy": round(empirical_accuracy, 6),
            "brier_score": round(sum(episode["brier_error"] for episode in scored_episodes) / len(scored_episodes), 6),
            "abs_calibration_gap": round(abs(mean_confidence - empirical_accuracy), 6),
        },
        "failure_taxonomy": taxonomy,
        "by_dimension": by_dimension,
        "episodes": episodes,
    }


@pytest.mark.parametrize("split", ["validation", "held_back", "unknown", None, ""])
def test_candidate_report_requires_exact_development_split(tmp_path: Path, split: object) -> None:
    report = _report()
    report["split"] = split
    memory_path = tmp_path / "memory.jsonl"

    with pytest.raises(gm.GroundedMemoryError, match="split"):
        gm.distill_and_prune_skills(report, memory_path=memory_path)

    assert not memory_path.exists()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("suite_id", "unregistered-suite"),
        ("suite_version", "999.0.0"),
        ("suite_sha256", "0" * 64),
        ("evaluator_sha256", "0" * 64),
        ("exposure_status", "unexposed_holdout"),
        ("report_version", "unknown-report-version"),
    ],
)
def test_candidate_report_must_match_registered_suite_and_current_evaluator(
    tmp_path: Path, field: str, value: str
) -> None:
    report = _report()
    report[field] = value

    with pytest.raises(gm.GroundedMemoryError):
        gm.distill_and_prune_skills(report, memory_path=tmp_path / "memory.jsonl")


@pytest.mark.parametrize(
    "report",
    [
        None,
        [],
        {},
    ],
)
def test_candidate_report_rejects_non_object_or_missing_metadata(tmp_path: Path, report: object) -> None:
    with pytest.raises(gm.GroundedMemoryError):
        gm.distill_and_prune_skills(report, memory_path=tmp_path / "memory.jsonl")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("overall", "rate", float("nan")),
        ("overall", "mean_tool_calls", -1),
        ("calibration", "brier_score", 1.5),
        ("failure_taxonomy", "constraint_violation", {"count": -1}),
        ("by_dimension", "reasoning", {"rate": float("nan")}),
    ],
)
def test_candidate_report_rejects_malformed_metrics(
    tmp_path: Path, section: str, field: str, value: object
) -> None:
    report = _report()
    report[section][field] = value

    with pytest.raises(gm.GroundedMemoryError, match="metrics|taxonomy"):
        gm.distill_and_prune_skills(report, memory_path=tmp_path / "memory.jsonl")


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("calibration", "mean_confidence", 0.99),
        ("calibration", "empirical_accuracy", 0.0),
        ("calibration", "abs_calibration_gap", 0.0),
        ("episode", "brier_error", 0.5),
        ("episode", "family", "reasoning_family"),
        ("episode", "generator_id", "unregistered-generator"),
    ],
)
def test_candidate_report_rejects_unverified_calibration_or_task_metadata(
    tmp_path: Path, section: str, field: str, value: object
) -> None:
    report = _report()
    if section == "episode":
        report["episodes"][0][field] = value
        reason = "episode|registered suite"
    else:
        report[section][field] = value
        reason = "calibration"

    with pytest.raises(gm.GroundedMemoryError, match=reason):
        gm.distill_and_prune_skills(report, memory_path=tmp_path / "memory.jsonl")


def test_candidate_report_fails_closed_when_manifest_cannot_be_verified(tmp_path: Path) -> None:
    report = _report()

    with pytest.raises(gm.GroundedMemoryError, match="manifest"):
        gm.distill_and_prune_skills(
            report,
            memory_path=tmp_path / "memory.jsonl",
            manifest_path=tmp_path / "missing-manifest.json",
        )


@pytest.mark.parametrize("baseline_split", ["validation", "held_back", None, "unknown"])
def test_baseline_report_must_also_be_development(
    tmp_path: Path, baseline_split: object
) -> None:
    candidate = _report(agent_id="memory-agent")
    baseline = _report(agent_id="raw-agent")
    baseline["split"] = baseline_split
    memory_path = tmp_path / "memory.jsonl"

    with pytest.raises(gm.GroundedMemoryError, match="split"):
        gm.distill_and_prune_skills(candidate, baseline_report=baseline, memory_path=memory_path)

    assert not memory_path.exists()


def test_baseline_must_match_candidate_suite_and_evaluator_metadata(tmp_path: Path) -> None:
    candidate = _report(agent_id="memory-agent")
    other_suite = gb.BENCHMARK_DIR / "general_suite_stress_dev_v1.json"
    baseline = _report(other_suite, agent_id="raw-agent")
    memory_path = tmp_path / "memory.jsonl"

    with pytest.raises(gm.GroundedMemoryError, match="mismatched suite or evaluator"):
        gm.distill_and_prune_skills(candidate, baseline_report=baseline, memory_path=memory_path)

    baseline = _report(agent_id="raw-agent")
    baseline["evaluator_sha256"] = "0" * 64
    with pytest.raises(gm.GroundedMemoryError, match="evaluator_sha256"):
        gm.distill_and_prune_skills(candidate, baseline_report=baseline, memory_path=memory_path)

    assert not memory_path.exists()


def test_valid_development_reports_can_distill_a_skill(tmp_path: Path) -> None:
    hard_suite = gb.BENCHMARK_DIR / "general_suite_hard_dev_v1.json"
    suite, _, _ = gb.load_suite(hard_suite)
    debug_task_id = next(
        task["task_id"] for task in suite["tasks"]
        if task["dimension"] == "tool_use" and "debug" in task["family"].casefold()
    )
    planning_task_id = next(
        task["task_id"] for task in suite["tasks"]
        if task["dimension"] == "planning"
    )
    candidate = _report(
        hard_suite,
        agent_id="memory-agent",
        failed_task_ids={debug_task_id},
        constraint_failure_ids={debug_task_id},
    )
    baseline = _report(
        hard_suite,
        agent_id="raw-agent",
        failed_task_ids={planning_task_id},
        constraint_failure_ids={planning_task_id},
    )
    memory_path = tmp_path / "memory.jsonl"

    result = gm.distill_and_prune_skills(
        candidate,
        baseline_report=baseline,
        memory_path=memory_path,
    )

    assert result["distilled"] == ["skill/tool_use-ast-debugging"]
    assert gm.retrieve_skills("ast debugging", memory_path=memory_path)["count"] == 1


@pytest.mark.parametrize("dimension", ["tool_use", "reasoning"])
def test_non_debug_constraint_failure_does_not_create_debug_skill(
    tmp_path: Path, dimension: str
) -> None:
    suite, _, _ = gb.load_suite(gb.DEFAULT_DEV_SUITE)
    task_id = next(
        task["task_id"] for task in suite["tasks"]
        if task["dimension"] == dimension and "debug" not in task["family"].casefold()
    )
    report = _report(
        failed_task_ids={task_id},
        constraint_failure_ids={task_id},
    )

    result = gm.distill_and_prune_skills(report, memory_path=tmp_path / "memory.jsonl")

    assert result["distilled"] == []


def test_repository_memory_ingests_only_verified_visible_development_model_reports(
    tmp_path: Path,
) -> None:
    repo_root = tmp_path / "repo"
    manifest_dir = repo_root / "benchmarks" / "general_capability"
    results_dir = repo_root / "benchmarks" / "results"
    manifest_dir.mkdir(parents=True)
    results_dir.mkdir(parents=True)
    (manifest_dir / "manifest.json").write_text(
        gb.DEFAULT_MANIFEST.read_text(encoding="utf-8"), encoding="utf-8"
    )

    development = _report(agent_id="dev-agent")
    validation = dict(development, split="validation", exposure_status="fixed_validation")
    held_back = dict(development, split="held_back", exposure_status="unexposed_holdout")
    baseline = dict(development, claim_level="infrastructure_baseline_only")
    malformed = dict(development)
    malformed["overall"] = dict(development["overall"], rate=float("nan"))
    (results_dir / "run.json").write_text(
        json.dumps({"reports": {
            "development_agent": development,
            "validation_agent": validation,
            "held_back_agent": held_back,
            "optimal_symbolic": baseline,
            "malformed_agent": malformed,
        }}),
        encoding="utf-8",
    )

    memory_path = tmp_path / "memory.jsonl"
    result = gm.sync_repository_memory(repo_root=repo_root, memory_path=memory_path)

    assert result["newly_recorded"] == 1
    assert result["active_entries"] == 1
    assert gm.retrieve_memories(
        "dev-agent scored", memory_path=memory_path, kinds={"fact"}
    )["count"] == 1


def _make_applied_package_fixture(tmp_path: Path) -> tuple[Path, Path, Path, dict]:
    from solaceo_autonomous import improvement_package as ip

    repo_root = tmp_path / "package-repo"
    target = repo_root / "src" / "solaceo_autonomous" / "sample.py"
    target.parent.mkdir(parents=True)
    target.write_text("VALUE = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo_root, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo_root, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_root, check=True)
    subprocess.run(["git", "add", "src/solaceo_autonomous/sample.py"], cwd=repo_root, check=True)
    subprocess.run(["git", "commit", "-m", "initial fixture"], cwd=repo_root, check=True)

    target.write_text("VALUE = 2\n", encoding="utf-8")
    patch = subprocess.run(
        ["git", "diff", "--", "src/solaceo_autonomous/sample.py"],
        cwd=repo_root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    target.write_text("VALUE = 1\n", encoding="utf-8")
    created = ip.create_package(
        repo_root,
        patch,
        {
            "summary": "A verified sample package change.",
            "rationale": "This fixture exercises package memory verification.",
            "evidence": ["Focused fixture evidence"],
            "risks": ["The fixture changes only one temporary source file."],
            "rollback": "Restore the original VALUE assignment.",
        },
        {
            "status": "passed",
            "checks": [{"name": "fixture check", "status": "passed", "details": "Passed."}],
            "archive_sha256": "a" * 64,
            "base_sha256": "b" * 64,
        },
    )
    package_path = Path(created["package_path"])
    package = json.loads(package_path.read_text(encoding="utf-8"))

    # Model the post-apply working tree: integrity remains verifiable even though
    # the patch no longer applies cleanly to the current file.
    target.write_text("VALUE = 2\n", encoding="utf-8")
    approvals_dir = repo_root / ".solaceo-approvals"
    approvals_dir.mkdir(mode=0o700)
    approvals_dir.chmod(0o700)
    approval_path = approvals_dir / f"{package['package_id']}.json"
    approval = {
        "schema_version": "solaceo-improvement-approval-v1",
        "package_id": package["package_id"],
        "package_sha256": package["package_sha256"],
        "patch_sha256": package["patch_sha256"],
        "approved_digest": package["patch_sha256"],
        "approved_at_utc": "2026-12-16T00:00:00Z",
        "approval_method": "explicit_cli_patch_sha256",
        "base_commit": package["base_commit"],
        "source_snapshot_sha256": package["source_snapshot_sha256"],
        "candidate_archive_sha256": package.get("candidate_archive_sha256"),
        "base_file_hashes": package["base_file_hashes"],
        "changed_paths": package["changed_paths"],
        "apply_status": "approved_and_applied",
        "committed": False,
        "pushed": False,
        "deployed": False,
    }
    approval_path.write_text(json.dumps(approval), encoding="utf-8")
    approval_path.chmod(0o600)
    return repo_root, package_path, approval_path, package


def test_package_memory_accepts_matching_applied_record_after_file_change(tmp_path: Path) -> None:
    from solaceo_autonomous import improvement_package as ip

    repo_root, package_path, _approval_path, _package = _make_applied_package_fixture(tmp_path)
    package_validation = ip.validate_package(repo_root, package_path)
    assert package_validation["valid"] is True
    assert package_validation["applicable"] is False

    memory_path = tmp_path / "package-memory.jsonl"
    result = gm.sync_repository_memory(repo_root=repo_root, memory_path=memory_path)

    assert result["newly_recorded"] == 1
    assert gm.retrieve_memories("applied sample package", memory_path=memory_path)["count"] == 1


def test_package_memory_does_not_call_stale_package_awaiting_approval(tmp_path: Path) -> None:
    repo_root, package_path, approval_path, _package = _make_applied_package_fixture(tmp_path)
    approval_path.unlink()

    assert gm._verified_package_memory_record(
        repo_root,
        package_path,
        repo_root / ".solaceo-approvals",
    ) is None


@pytest.mark.parametrize("tamper", ["approval_digest", "package_contents"])
def test_package_memory_skips_tampered_package_or_approval(tmp_path: Path, tamper: str) -> None:
    repo_root, package_path, approval_path, package = _make_applied_package_fixture(tmp_path)
    if tamper == "approval_digest":
        approval = json.loads(approval_path.read_text(encoding="utf-8"))
        approval["approved_digest"] = "0" * 64
        approval_path.write_text(json.dumps(approval), encoding="utf-8")
        approval_path.chmod(0o600)
    else:
        package["summary"] = "Tampered package summary contents."
        package_path.write_text(json.dumps(package), encoding="utf-8")

    memory_path = tmp_path / "package-memory.jsonl"
    result = gm.sync_repository_memory(repo_root=repo_root, memory_path=memory_path)

    assert result["newly_recorded"] == 0
    assert not memory_path.exists()


@pytest.mark.parametrize(("term", "substring"), [("port", "support"), ("plan", "planet"), ("stage", "backstage")])
def test_retrieval_prefers_a_relevant_skill_over_more_confident_substrings(tmp_path, term, substring):
    path = tmp_path / "skills.jsonl"
    distractor = gm.synthesize_skill(skill_name=substring, checklist=f"Review {substring}.",
                                     confidence=.99, provenance="synthetic", memory_path=path)
    relevant = gm.synthesize_skill(skill_name=term, checklist=f"Confirm the {term} during setup.",
                                   confidence=.8, provenance="synthetic", memory_path=path)
    gm.synthesize_skill(skill_name=term, checklist=f"Internal {term}.", scope="research_internal",
                        confidence=1.0, provenance="synthetic", memory_path=path)
    query = f"{term} after restart"
    plain = gm.retrieve_memories(query, kinds={"skill"}, active_only=True, limit=2, memory_path=path)
    ranked = gm.retrieve_skills(query, limit=1, memory_path=path)
    # plain retrieval used to put the more confident substring match first; BM25 ranks real words
    assert [e["memory_id"] for e in plain["entries"]] == [relevant["memory_id"], distractor["memory_id"]]
    assert ranked["entries"][0]["memory_id"] == relevant["memory_id"]

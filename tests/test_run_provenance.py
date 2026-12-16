"""Tests for HMAC-SHA256 run provenance signing and verification gates."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest

from solaceo_autonomous import (
    candidate_path_policy as policy,
    general_benchmark as gb,
    grounded_memory as gm,
    improvement_package as ip,
    run_provenance as rp,
    skill_review as review,
)
from solaceo_autonomous.general_benchmark_agents import OptimalPolicyBaseline


def _dev_report(
    suite_name: str = "frontier_dev_v1",
    *,
    agent_id: str = "candidate-agent",
    failures: tuple[int, ...] = (),
    confidence: float = 1.0,
) -> dict[str, Any]:
    suite, raw, exposure = gb.load_suite(gb.BENCHMARK_DIR / f"general_suite_{suite_name}.json")
    episodes = []
    for index, task in enumerate(suite["tasks"]):
        success = index not in failures
        episodes.append({
            **{k: task[k] for k in ("task_id", "dimension", "family", "generator_id")},
            "success": success,
            "failure_tags": [] if success else ["wrong_answer"],
            "tool_calls": 3,
            "invalid_calls": 0,
            "constraint_violations": 0,
            "confidence": confidence,
            "brier_error": (confidence - float(success)) ** 2,
        })
    return gb.build_general_report(
        suite=suite,
        suite_bytes=raw,
        episodes=episodes,
        agent_id=agent_id,
        claim_level="model_agent_evaluation",
        exposure_status=exposure,
        evaluator_paths=gb.EVALUATOR_FILES,
    )


def test_sign_and_verify_roundtrip_and_tamper_detection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_path = tmp_path / "runtime_state" / ".provenance.key"
    payload = {"suite_id": "demo", "nested": {"k": 1, "arr": [True, None, "abc"]}}

    assert rp.verify_payload(payload, key_path=key_path) == "unsigned_legacy"
    assert not key_path.exists()

    signed = rp.sign_payload(payload, key_path=key_path)
    assert signed is not payload
    assert "provenance_signature" not in payload
    assert key_path.is_file()
    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600

    sig_env = signed["provenance_signature"]
    assert set(sig_env) == {"algorithm", "key_id", "sig"}
    assert sig_env["algorithm"] == "hmac-sha256"
    assert sig_env["key_id"] == hashlib.sha256(key_path.read_bytes()).hexdigest()[:16]
    assert len(sig_env["sig"]) == 64

    assert rp.verify_payload(signed, key_path=key_path) == "verified"

    tampered = json.loads(json.dumps(signed))
    tampered["nested"]["k"] = 2
    assert rp.verify_payload(tampered, key_path=key_path) == "invalid"

    bad_sig = json.loads(json.dumps(signed))
    bad_sig["provenance_signature"]["sig"] = "0" * 64
    assert rp.verify_payload(bad_sig, key_path=key_path) == "invalid"

    bad_key_id = json.loads(json.dumps(signed))
    bad_key_id["provenance_signature"]["key_id"] = "f" * 16
    assert rp.verify_payload(bad_key_id, key_path=key_path) == "invalid"

    bad_alg = json.loads(json.dumps(signed))
    bad_alg["provenance_signature"]["algorithm"] = "sha256"
    assert rp.verify_payload(bad_alg, key_path=key_path) == "invalid"

    extra_field = json.loads(json.dumps(signed))
    extra_field["provenance_signature"]["extra"] = "nope"
    assert rp.verify_payload(extra_field, key_path=key_path) == "invalid"

    none_sig = dict(payload, provenance_signature=None)
    assert rp.verify_payload(none_sig, key_path=key_path) == "invalid"

    other_key = tmp_path / "other.key"
    assert rp.verify_payload(signed, key_path=other_key) == "invalid"
    assert not other_key.exists()

    rp.sign_payload({"other": 1}, key_path=other_key)
    assert rp.verify_payload(signed, key_path=other_key) == "invalid"

    # Environment variable key isolation (hex and UTF-8)
    monkeypatch.setenv("SOLACEO_PROVENANCE_KEY", "ab" * 32)
    env_signed = rp.sign_payload(payload)
    assert rp.verify_payload(env_signed) == "verified"
    monkeypatch.setenv("SOLACEO_PROVENANCE_KEY", "different-utf8-secret")
    assert rp.verify_payload(env_signed) == "invalid"

    monkeypatch.setenv("SOLACEO_PROVENANCE_KEY", "   ")
    with pytest.raises(rp.ProvenanceError):
        rp.sign_payload(payload)


def test_symlink_key_and_unsafe_material_rejected(tmp_path: Path) -> None:
    real_key = tmp_path / "real.key"
    real_key.write_bytes(b"0123456789abcdef" * 2)
    real_key.chmod(0o600)
    signed = rp.sign_payload({"ok": True}, key_path=real_key)

    link_key = tmp_path / "link.key"
    link_key.symlink_to(real_key)
    with pytest.raises(rp.ProvenanceError, match="symlink"):
        rp.sign_payload({"ok": True}, key_path=link_key)
    with pytest.raises(rp.ProvenanceError, match="symlink"):
        rp.verify_payload(signed, key_path=link_key)

    broken_link = tmp_path / "broken.key"
    broken_link.symlink_to(tmp_path / "does-not-exist.key")
    with pytest.raises(rp.ProvenanceError, match="symlink"):
        rp.sign_payload({"ok": True}, key_path=broken_link)
    with pytest.raises(rp.ProvenanceError, match="symlink"):
        rp.verify_payload(signed, key_path=broken_link)

    real_dir = tmp_path / "real_dir"
    real_dir.mkdir()
    link_dir = tmp_path / "link_dir"
    link_dir.symlink_to(real_dir, target_is_directory=True)
    with pytest.raises(rp.ProvenanceError, match="symlink"):
        rp.sign_payload({"ok": True}, key_path=link_dir / ".provenance.key")

    world_readable = tmp_path / "world.key"
    world_readable.write_bytes(b"0123456789abcdef" * 2)
    world_readable.chmod(0o644)
    with pytest.raises(rp.ProvenanceError, match="permissions"):
        rp.sign_payload({"ok": True}, key_path=world_readable)
    with pytest.raises(rp.ProvenanceError, match="permissions"):
        rp.verify_payload(signed, key_path=world_readable)

    empty_key = tmp_path / "empty.key"
    empty_key.write_bytes(b"")
    empty_key.chmod(0o600)
    with pytest.raises(rp.ProvenanceError):
        rp.sign_payload({"ok": True}, key_path=empty_key)

    with pytest.raises(rp.ProvenanceError):
        rp.sign_payload({"bad": float("nan")}, key_path=real_key)


def test_validate_development_report_signature_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_path = tmp_path / ".provenance.key"
    monkeypatch.delenv("SOLACEO_PROVENANCE_KEY", raising=False)
    monkeypatch.setattr(rp, "DEFAULT_KEY_PATH", key_path)

    unsigned = _dev_report()
    assert gm._validate_development_report(unsigned, role="candidate")["suite_id"] == unsigned["suite_id"]
    with pytest.raises(gm.GroundedMemoryError, match="provenance_signature"):
        gm._validate_development_report(unsigned, role="candidate", require_signature=True)

    with pytest.raises(gm.GroundedMemoryError, match="provenance_signature"):
        gm.distill_and_prune_skills(
            unsigned,
            memory_path=tmp_path / "memory.jsonl",
            require_signature=True,
        )

    signed = rp.sign_payload(unsigned)
    meta = gm._validate_development_report(signed, role="candidate", require_signature=True)
    assert meta["suite_id"] == unsigned["suite_id"]

    tampered = json.loads(json.dumps(signed))
    tampered["agent_id"] = "forged-agent"
    # Tampered signatures must fail EVEN when require_signature=False.
    with pytest.raises(gm.GroundedMemoryError, match="provenance_signature"):
        gm._validate_development_report(tampered, role="candidate", require_signature=False)
    with pytest.raises(gm.GroundedMemoryError, match="provenance_signature"):
        gm._validate_development_report(tampered, role="candidate", require_signature=True)


def test_general_benchmark_signs_individual_reports_and_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_path = tmp_path / ".provenance.key"
    monkeypatch.delenv("SOLACEO_PROVENANCE_KEY", raising=False)
    monkeypatch.setattr(rp, "DEFAULT_KEY_PATH", key_path)

    out_path = tmp_path / "baselines.json"
    code = gb.main(["--run-baselines", "--out", str(out_path)])
    assert code == 0

    bundle = json.loads(out_path.read_text(encoding="utf-8"))
    assert rp.verify_payload(bundle) == "verified"
    assert set(bundle["reports"]) == {"optimal_symbolic", "single_step_ablation", "seeded_random"}
    for report in bundle["reports"].values():
        assert rp.verify_payload(report) == "verified"

    # Also check --run-claude / --run-memory-ablation / --run-specialist-ablation bundle & reports
    class _NamedOptimal(OptimalPolicyBaseline):
        def __init__(self, name: str) -> None:
            super().__init__()
            self.agent_id = name

    monkeypatch.setattr(gb, "ClaudeBenchmarkAgent", lambda **_kw: _NamedOptimal("fake-raw"))
    monkeypatch.setattr(gb, "MemoryPlanClaudeAgent", lambda **_kw: _NamedOptimal("fake-mem"))
    from solaceo_autonomous import specialist_team as st

    monkeypatch.setattr(st, "SpecialistBenchmarkAgent", lambda **_kw: _NamedOptimal("fake-spec"))
    monkeypatch.setattr(st, "UnifiedAdaptiveAgent", lambda **_kw: _NamedOptimal("fake-unified"))
    monkeypatch.setattr(gm, "distill_and_prune_skills", lambda *_a, **_kw: {"distilled": [], "pruned": []})

    for flag, out_name in (
        ("--run-claude", "claude.json"),
        ("--run-memory-ablation", "mem_ablation.json"),
        ("--run-specialist-ablation", "spec_ablation.json"),
    ):
        target = tmp_path / out_name
        assert gb.main([flag, "--out", str(target)]) == 0
        data = json.loads(target.read_text(encoding="utf-8"))
        assert rp.verify_payload(data) == "verified"
        for report in data["reports"].values():
            assert rp.verify_payload(report) == "verified"


def test_skill_review_require_signed_rejects_unsigned_and_accepts_signed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    key_path = tmp_path / ".provenance.key"
    monkeypatch.delenv("SOLACEO_PROVENANCE_KEY", raising=False)
    monkeypatch.setattr(rp, "DEFAULT_KEY_PATH", key_path)

    unsigned_pairs = [
        (_dev_report("frontier_dev_v1", agent_id="base", failures=(0,)),
         _dev_report("frontier_dev_v1", agent_id="cand")),
        (_dev_report("evidence_dev_v1", agent_id="base", failures=(0,)),
         _dev_report("evidence_dev_v1", agent_id="cand")),
    ]
    signed_pairs = [(rp.sign_payload(a), rp.sign_payload(b)) for a, b in unsigned_pairs]

    mem_path = tmp_path / "memory.jsonl"
    assert review.review_evidence_skill(unsigned_pairs, memory_path=mem_path)["decision"] == "eligible"
    assert review.review_evidence_skill(
        unsigned_pairs, require_signature=True, memory_path=mem_path
    )["decision"] == "ineligible"
    assert review.review_evidence_skill(
        signed_pairs, require_signature=True, memory_path=mem_path
    )["decision"] == "eligible"

    tampered_pairs = [
        (signed_pairs[0][0], dict(signed_pairs[0][1], agent_id="tampered-cand")),
        signed_pairs[1],
    ]
    assert review.review_evidence_skill(
        tampered_pairs, require_signature=False, memory_path=mem_path
    )["decision"] == "ineligible"

    # CLI --require-signed flag
    unsigned_args: list[str] = []
    signed_args: list[str] = []
    for idx, ((ub, ua), (sb, sa)) in enumerate(zip(unsigned_pairs, signed_pairs)):
        uf = tmp_path / f"unsigned-{idx}.json"
        sf = tmp_path / f"signed-{idx}.json"
        uf.write_text(json.dumps({"reports": {"before": ub, "after": ua}}), encoding="utf-8")
        sf.write_text(json.dumps({"reports": {"before": sb, "after": sa}}), encoding="utf-8")
        unsigned_args.extend(["--comparison", str(uf), "before", str(uf), "after"])
        signed_args.extend(["--comparison", str(sf), "before", str(sf), "after"])

    assert review.main([*unsigned_args, "--require-signed"], memory_path=mem_path) == 2
    assert json.loads(capsys.readouterr().out)["decision"] == "ineligible"
    assert review.main([*signed_args, "--require-signed"], memory_path=mem_path) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "eligible"


def test_candidate_path_policy_and_package_gate_protect_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert policy.is_protected_candidate_path("src/solaceo_autonomous/run_provenance.py") is True
    assert policy.is_protected_candidate_path("tests/test_run_provenance.py") is True
    assert policy.is_protected_candidate_path("tests/nested/test_run_provenance_extra.py") is True

    for forbidden in (
        "src/solaceo_autonomous/run_provenance.py",
        "tests/test_run_provenance.py",
        "runtime_state/.provenance.key",
        "src/solaceo_autonomous/.provenance.key",
    ):
        with pytest.raises(ip.ImprovementPackageError):
            ip._validate_path(tmp_path, forbidden)

    # _source_snapshot_sha256 excludes .provenance.key even if placed under src/
    (tmp_path / "src" / "solaceo_autonomous").mkdir(parents=True)
    sample = tmp_path / "src" / "solaceo_autonomous" / "sample.py"
    sample.write_text("VALUE = 1\n", encoding="utf-8")
    snap_before = ip._source_snapshot_sha256(tmp_path)
    secret_key = tmp_path / "src" / "solaceo_autonomous" / ".provenance.key"
    secret_key.write_bytes(b"super-secret-bytes")
    assert ip._source_snapshot_sha256(tmp_path) == snap_before

    # validation.provenance_signature accepted by _validate_validation and create_package
    key_path = tmp_path / "keys" / ".provenance.key"
    monkeypatch.setattr(rp, "DEFAULT_KEY_PATH", key_path)
    repo = tmp_path / "repo"
    target = repo / "src" / "solaceo_autonomous" / "sample.py"
    target.parent.mkdir(parents=True)
    target.write_text("VALUE = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True)
    target.write_text("VALUE = 2\n", encoding="utf-8")
    patch = subprocess.run(
        ["git", "diff", "--", "src/solaceo_autonomous/sample.py"],
        cwd=repo, check=True, capture_output=True, text=True,
    ).stdout
    target.write_text("VALUE = 1\n", encoding="utf-8")

    snap_hash = ip._source_snapshot_sha256(repo)
    signed_validation = rp.sign_payload({
        "status": "passed",
        "checks": [{"name": "pytest", "status": "passed", "details": "All passed."}],
        "runner": "modal-isolated-test",
        "archive_sha256": "a" * 64,
        "base_sha256": snap_hash,
    })
    created = ip.create_package(
        repo,
        patch,
        {
            "summary": "Valid signed package fixture.",
            "rationale": "Verifies signed validation envelope passes schema and package creation.",
            "evidence": ["pytest passed"],
            "risks": ["Touches one sample file."],
            "rollback": "git checkout -- src/solaceo_autonomous/sample.py",
        },
        signed_validation,
    )
    pkg = json.loads(Path(created["package_path"]).read_text(encoding="utf-8"))
    assert rp.verify_payload(pkg["validation"]) == "verified"

    bad_validation = dict(signed_validation, provenance_signature={"algorithm": "sha256", "key_id": "a" * 16, "sig": "b" * 64})
    with pytest.raises(ip.ImprovementPackageError, match="provenance_signature"):
        ip._validate_validation(bad_validation)

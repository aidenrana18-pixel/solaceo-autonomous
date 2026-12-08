import json
import shutil
from pathlib import Path

import pytest

from solaceo_autonomous import control_plane as cp
from solaceo_autonomous import cycle, operations, settings

FIXTURES = Path(__file__).parent / "fixtures"
DATASET = "synthetic-conversation-pairs-v1"


@pytest.fixture
def env(workspace, monkeypatch):
    """Workspace with a registered dataset, a test policy and an empty kernel dir."""
    shutil.copy(FIXTURES / f"{DATASET}.jsonl", workspace / "datasets" / f"{DATASET}.jsonl")
    shutil.copy(FIXTURES / f"{DATASET}.manifest.json", workspace / "manifest-in.json")
    cp.register_dataset("manifest-in.json", f"datasets/{DATASET}.jsonl")
    policy = json.loads((settings.PACKAGE_DIR / "policy.json").read_text())
    policy["allowed_operations"].append("baseline_majority_class_v1")
    (workspace / "policy.json").write_text(json.dumps(policy))
    (workspace / "kernel").mkdir()
    monkeypatch.setenv("SOLACEO_POLICY_FILE", str(workspace / "policy.json"))
    monkeypatch.setenv("SOLACEO_KERNEL_DIR", str(workspace / "kernel"))
    settings.load_settings.cache_clear()
    yield workspace
    settings.load_settings.cache_clear()


def test_majority_baseline_scores(tmp_path):
    data = tmp_path / "d.jsonl"
    data.write_text("\n".join(json.dumps({"strategy": s}) for s in ["a", "a", "b", "c"]))
    result = operations.baseline_majority_class_v1(data)
    assert result["metrics"]["accuracy"] == 0.5
    assert result["metrics"]["macro_f1"] == pytest.approx((2 / 3) / 3, abs=1e-6)


def test_full_cycle_records_finding_and_next_cycle_sees_it(env):
    first = cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    assert first["status"] == "completed"
    assert first["stages"]["evaluate"]["recorded_in_knowledge_base"] is True
    assert cp.verify_registry()["valid"] is True

    observation = cycle.observe()
    assert [r["run_id"] for r in observation["completed_runs"]] == [first["run_id"]]
    plan = cycle.BaselinePlanner(DATASET).plan(observation)
    assert plan.proposal["baseline_id"] == first["run_id"]


def test_operation_missing_from_policy_is_blocked(env, monkeypatch):
    monkeypatch.setenv("SOLACEO_POLICY_FILE", str(settings.PACKAGE_DIR / "policy.json"))
    settings.load_settings.cache_clear()
    real_policy = json.loads((settings.PACKAGE_DIR / "policy.json").read_text())
    report = cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    if "baseline_majority_class_v1" in real_policy["allowed_operations"]:
        assert report["status"] == "completed"
    else:
        assert report["status"] == "blocked"
        assert "operation_not_in_policy_allow_list" in report["stages"]["preflight"]["blockers"]
        assert not cp.RUNS.exists() or not any(cp.RUNS.iterdir())


def test_kill_switch_blocks_cycle(env):
    (env / "kernel" / cycle.KILL_SWITCH_NAME).write_text("stop")
    report = cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    assert report["status"] == "blocked"
    assert "kill_switch_engaged" in report["stages"]["preflight"]["blockers"]


def test_unregistered_dataset_is_blocked(env):
    report = cycle.run_cycle(cycle.BaselinePlanner("not-registered-v1"), operator_attests_development_only=True)
    assert "dataset_not_registered" in report["stages"]["preflight"]["blockers"]


def test_missing_operator_attestation_refuses_to_record(env):
    with pytest.raises(cp.PolicyError, match="attestation"):
        cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=False)


def test_settings_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("SOLACEO_EXCHANGE_DIR", str(tmp_path))
    settings.load_settings.cache_clear()
    try:
        assert settings.load_settings().evaluator_public_key == tmp_path / "feed" / "evaluator_ed25519.pub.pem"
    finally:
        settings.load_settings.cache_clear()


def test_settings_file_rejects_unknown_keys(monkeypatch, tmp_path):
    toml = tmp_path / "s.toml"
    toml.write_text('[paths]\nkernal_dir = "/x"\n')
    monkeypatch.setenv("SOLACEO_SETTINGS", str(toml))
    settings.load_settings.cache_clear()
    try:
        with pytest.raises(ValueError, match="Unknown settings"):
            settings.load_settings()
    finally:
        settings.load_settings.cache_clear()

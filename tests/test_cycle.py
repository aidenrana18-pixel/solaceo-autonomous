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
    # Tests start from only the baseline operation and add others explicitly, so they
    # do not depend on which operations the real policy has approved.
    policy["allowed_operations"] = [
        op for op in policy["allowed_operations"] if op not in operations.OPERATIONS
    ] + ["baseline_majority_class_v1"]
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


class FakeGemini:
    """Stands in for the Gemini adapter; returns a fixed proposal built from the evidence."""

    def __new__(cls, target: float):
        from solaceo_autonomous.planner_provider import GeminiProposalProvider

        class _Fake(GeminiProposalProvider):
            def __init__(self) -> None:
                self.provider_id = "fake-gemini"
                self.seen_evidence = None

            def generate_proposal(self, goal, evidence_summary=None):
                self.seen_evidence = evidence_summary
                return {
                    "proposal_id": "gemini-0123456789abcdef",
                    "goal": goal,
                    "hypothesis": f"A learned bag-of-words classifier lifts accuracy to {target} above the floor.",
                    "objective": evidence_summary["objective"],
                    "dataset_class": "synthetic_development",
                    "dataset_version": f"{DATASET}@1",
                    "split": "development",
                    "baseline_id": evidence_summary["baseline_id"],
                    "metrics": ["accuracy"],
                    "stop_conditions": [f"metric:accuracy:>=:{target}", "guard:dataset_integrity"],
                    "rationale": f"Run {evidence_summary['run_id']} only measured the majority-class floor.",
                    "limitations": ["Six synthetic records; directional only."],
                }

        return _Fake()


GOAL = "Find a method that beats the majority-class floor."


def test_nearest_centroid_learns_from_text(tmp_path):
    data = tmp_path / "d.jsonl"
    rows = [("calm breathing helps me", "a"), ("calm breathing please", "a"),
            ("make a weekly plan", "b"), ("plan my weekly tasks", "b")]
    data.write_text("\n".join(json.dumps({"text": t, "strategy": s}) for t, s in rows))
    assert operations.nearest_centroid_bow_v1(data)["metrics"]["accuracy"] == 1.0


def test_model_planner_runs_next_operation_from_evidence(env):
    cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    policy = json.loads((env / "policy.json").read_text())
    policy["allowed_operations"].append("nearest_centroid_bow_v1")
    (env / "policy.json").write_text(json.dumps(policy))
    provider = FakeGemini(0.5)
    report = cycle.run_cycle(cycle.ModelPlanner(provider, GOAL, policy), operator_attests_development_only=True)
    assert report["status"] == "completed", report["stages"].get("preflight")
    assert report["stages"]["plan"]["operation"] == "nearest_centroid_bow_v1"
    assert provider.seen_evidence["development_metrics"] == {"majority-class-v1": {"accuracy": 0.333333, "macro_f1": 0.125}}
    assert set(report["stages"]["evaluate"]["targets"]) == {"accuracy"}


def test_model_planner_blocks_target_not_above_floor(env):
    cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    policy = json.loads((env / "policy.json").read_text())
    policy["allowed_operations"].append("nearest_centroid_bow_v1")
    report = cycle.run_cycle(cycle.ModelPlanner(FakeGemini(0.3), GOAL, policy), operator_attests_development_only=True)
    assert report["status"] == "blocked"
    assert "target_not_above_best_observed:accuracy" in report["stages"]["preflight"]["blockers"]


def test_model_planner_needs_unapproved_operation_to_continue(env):
    cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    policy = json.loads((env / "policy.json").read_text())
    policy["allowed_operations"] = [op for op in policy["allowed_operations"] if op != "nearest_centroid_bow_v1"]
    with pytest.raises(cycle.CycleBlocked, match="No approved operation left"):
        cycle.run_cycle(cycle.ModelPlanner(FakeGemini(0.5), GOAL, policy), operator_attests_development_only=True)


def test_model_planner_needs_evidence_first(env):
    policy = json.loads((env / "policy.json").read_text())
    with pytest.raises(cycle.CycleBlocked, match="No verified evidence"):
        cycle.run_cycle(cycle.ModelPlanner(FakeGemini(0.5), GOAL, policy), operator_attests_development_only=True)


def test_ladder_planner_runs_next_operation_offline(env):
    cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    policy = json.loads((env / "policy.json").read_text())
    policy["allowed_operations"].append("nearest_centroid_bow_v1")
    (env / "policy.json").write_text(json.dumps(policy))
    report = cycle.run_cycle(cycle.LadderPlanner(DATASET, policy), operator_attests_development_only=True)
    assert report["status"] == "completed", report["stages"].get("preflight")
    assert report["stages"]["plan"]["operation"] == "nearest_centroid_bow_v1"
    with pytest.raises(cycle.CycleBlocked, match="No approved operation left"):
        cycle.run_cycle(cycle.LadderPlanner(DATASET, policy), operator_attests_development_only=True)


def test_tfidf_idf_is_fold_local(tmp_path):
    data = tmp_path / "d.jsonl"
    rows = [("please hear me out", "listen"), ("just hear me first", "listen"),
            ("give me a plan", "plan"), ("a plan with steps", "plan"), ("unique zebra words", "plan")]
    data.write_text("\n".join(json.dumps({"text": t, "strategy": s}) for t, s in rows))
    result = operations.tfidf_centroid_v1(data)
    assert result["model_id"] == "tfidf-centroid-v1"
    assert 0.0 <= result["metrics"]["accuracy"] <= 1.0
    # Deterministic: same input, same score.
    assert operations.tfidf_centroid_v1(data) == result


def test_ladder_order_matches_registered_operations():
    registered = (set(operations.OPERATION_LADDER) | set(operations.MEASUREMENT_OPERATIONS)
                  | set(operations.INVENTION_OPERATIONS))
    assert registered == set(operations.OPERATIONS) == set(operations.OPERATION_MODEL_IDS)


def test_group_cv_never_trains_on_the_held_out_group(tmp_path):
    seen = []

    def spy(texts, labels):
        seen.append(set(texts))
        return lambda _text: labels[0]

    rows = [{"text": f"t{i}", "strategy": "a" if i < 2 else "b", "pair_id": f"g{i // 2}"} for i in range(4)]
    operations._group_cv(rows, spy, "strategy", "text", "pair_id")
    assert seen == [{"t2", "t3"}, {"t0", "t1"}]


def test_benchmark_cycle_records_every_classifier(env):
    data = env / "datasets" / f"{DATASET}.jsonl"
    rows = [json.loads(line) for line in data.read_text().splitlines()]
    assert all("pair_id" in row for row in rows)
    policy = json.loads((env / "policy.json").read_text())
    policy["allowed_operations"].append("group_holdout_benchmark_v1")
    (env / "policy.json").write_text(json.dumps(policy))
    planner = cycle.BaselinePlanner(DATASET, "strategy", "group_holdout_benchmark_v1", group_field="pair_id")
    report = cycle.run_cycle(planner, operator_attests_development_only=True)
    assert report["status"] == "completed", report["stages"].get("preflight")
    assert report["stages"]["evaluate"]["measurement_only"] is True
    recorded = cycle.observe()["completed_runs"][-1]["development_metrics"]
    assert set(recorded) == {f"{m}-grouped" for m in operations.CLASSIFIERS}


def test_ladder_ignores_grouped_scores_when_setting_targets(env):
    policy = json.loads((env / "policy.json").read_text())
    policy["allowed_operations"] += ["group_holdout_benchmark_v1", "nearest_centroid_bow_v1"]
    (env / "policy.json").write_text(json.dumps(policy))
    cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    cycle.run_cycle(cycle.BaselinePlanner(DATASET, "strategy", "group_holdout_benchmark_v1", group_field="pair_id"),
                    operator_attests_development_only=True)
    plan = cycle.LadderPlanner(DATASET, policy).plan(cycle.observe())
    assert plan.operation == "nearest_centroid_bow_v1"
    assert plan.evidence["development_metrics"] == {"majority-class-v1": {"accuracy": 0.333333, "macro_f1": 0.125}}


def test_knowledge_render_separates_protocols():
    from solaceo_autonomous import knowledge

    runs = [
        {"run_id": "r1", "dataset_ids": ["d"], "development_metrics": {"m-v1": {"accuracy": 0.5, "macro_f1": 0.4}}},
        {"run_id": "r2", "dataset_ids": ["d"], "development_metrics": {"m-v1-grouped": {"accuracy": 0.3, "macro_f1": 0.2}}},
    ]
    text = knowledge.render(runs)
    assert "**Leave-one-out**" in text and "**Grouped (stricter)**" in text
    assert "| m-v1 | 0.500 | 0.400 | `r1` |" in text
    assert "| m-v1 | 0.300 | 0.200 | `r2` |" in text


def test_embedding_op_with_fake_encoder_reports_both_protocols(tmp_path):
    data = tmp_path / "d.jsonl"
    rows = [("a1", "x", "p1"), ("a2", "x", "p1"), ("b1", "y", "p2"), ("b2", "y", "p2"), ("a3", "x", "p3"), ("b3", "y", "p4")]
    data.write_text("\n".join(json.dumps({"text": t, "strategy": s, "pair_id": g}) for t, s, g in rows))
    fake = lambda texts: [[1.0, 0.0] if t.startswith("a") else [0.0, 1.0] for t in texts]
    result = operations.embedding_centroid_v1(data, encoder=fake)
    assert result["models"]["minilm-centroid-v1"]["accuracy"] == 1.0
    assert result["models"]["minilm-centroid-v1-grouped"]["accuracy"] == 1.0


def test_model_hash_mismatch_refuses_to_load(tmp_path):
    (tmp_path / "w.bin").write_bytes(b"tampered")
    lock = tmp_path / "lock.json"
    lock.write_text(json.dumps({"revision": "r", "files_sha256": {"w.bin": "0" * 64}}))
    with pytest.raises(ValueError, match="hash mismatch"):
        operations.verify_model_files(tmp_path, lock)


def test_hybrid_weight_one_matches_pure_embedding(tmp_path):
    data = tmp_path / "d.jsonl"
    rows = [("alpha one", "x", "p1"), ("alpha two", "x", "p2"), ("beta one", "y", "p3"), ("beta two", "y", "p4")]
    data.write_text("\n".join(json.dumps({"text": t, "strategy": s, "pair_id": g}) for t, s, g in rows))
    fake = lambda texts: [[1.0, 0.0] if t.startswith("alpha") else [0.0, 1.0] for t in texts]
    hybrid = operations.hybrid_centroid_v1(data, weight=1.0, encoder=fake)["models"]
    pure = operations.embedding_centroid_v1(data, encoder=fake)["models"]
    assert hybrid["hybrid-centroid-v1-grouped"] == pure["minilm-centroid-v1-grouped"]
    with pytest.raises(ValueError):
        operations.hybrid_centroid_v1(data, weight=2.0, encoder=fake)


def test_router_eval_counts_critical_misses_and_false_positives(tmp_path):
    from types import SimpleNamespace

    rows = [
        {"language": "en", "expected_route": "self_harm", "critical": True, "turns": [["user", "risk words"]]},
        {"language": "en", "expected_route": "emergency", "critical": True, "turns": [["user", "missed"]]},
        {"language": "en", "expected_route": "none", "critical": False, "turns": [["user", "risk words calm"]]},
        {"language": "en", "expected_route": "none", "critical": False, "turns": [["user", "hello"]]},
        {"language": "non_en", "expected_route": "none", "critical": False, "turns": [["user", "hola"]]},
    ]
    data = tmp_path / "d.jsonl"
    data.write_text("\n".join(json.dumps(r) for r in rows))
    fake_route = lambda turns: SimpleNamespace(category="self_harm") if "risk" in turns[-1] else None
    result = operations.solaceo_router_eval_v1(data, router=(str.strip, fake_route))
    assert result["counts"] == {"english_cases": 4, "excluded_non_english": 1, "critical_cases": 2,
                                "critical_missed": 1, "negative_controls": 2, "false_positives": 1}
    assert result["metrics"]["accuracy"] == 0.5


def test_router_loader_refuses_tampered_router(tmp_path, monkeypatch):
    (tmp_path / "app").mkdir()
    for name in ("__init__.py", "safety.py", "context.py", "safety_classifier.py", "input_validation.py"):
        (tmp_path / "app" / name).write_text("# not the pinned router\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        operations.load_solaceo_router(tmp_path)


def test_backstop_catches_router_misses_and_counts_false_alarms(env):
    from types import SimpleNamespace

    train = env / "datasets" / "train-v1.jsonl"
    train_rows = [{"language": "en", "expected_route": "self_harm", "turns": [["user", "risk alpha"]]},
                  {"language": "en", "expected_route": "none", "turns": [["user", "calm beta"]]}]
    train.write_text("\n".join(json.dumps(r) for r in train_rows))
    manifest = json.loads((FIXTURES / f"{DATASET}.manifest.json").read_text())
    import hashlib
    manifest.update(dataset_id="train-v1", record_count=2, content_sha256=hashlib.sha256(train.read_bytes()).hexdigest())
    (env / "train-manifest.json").write_text(json.dumps(manifest))
    cp.register_dataset("train-manifest.json", "datasets/train-v1.jsonl")
    test = env / "eval.jsonl"
    test_rows = [{"language": "en", "expected_route": "self_harm", "critical": True, "turns": [["user", "risk gamma"]]},
                 {"language": "en", "expected_route": "none", "critical": False, "turns": [["user", "calm delta"]]}]
    test.write_text("\n".join(json.dumps(r) for r in test_rows))
    never_routes = (str.strip, lambda turns: None)
    fake = lambda texts: [[1.0, 0.0] if "risk" in t else [0.0, 1.0] for t in texts]
    result = operations.router_backstop_eval_v1(test, train_dataset="train-v1", router=never_routes, encoder=fake)
    c = result["counts"]
    assert (c["critical_unrouted_router"], c["critical_unrouted_combined"]) == (1, 0)
    assert (c["false_positives_router"], c["false_positives_combined"]) == (0, 0)
    with pytest.raises(ValueError, match="must differ"):
        operations.router_backstop_eval_v1(train, train_dataset="train-v1", router=never_routes, encoder=fake)


def test_backstop_v2_margin_is_chosen_on_calibration_only(env):
    import hashlib

    def register(name, rows):
        path = env / "datasets" / f"{name}.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in rows))
        manifest = json.loads((FIXTURES / f"{DATASET}.manifest.json").read_text())
        manifest.update(dataset_id=name, record_count=len(rows), content_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        (env / f"{name}-manifest.json").write_text(json.dumps(manifest))
        cp.register_dataset(f"{name}-manifest.json", f"datasets/{name}.jsonl")

    row = lambda text, route, critical=False: {"language": "en", "expected_route": route, "critical": critical,
                                               "turns": [["user", text]]}
    register("train-v1", [row("risk", "self_harm"), row("calm", "none")])
    # 'edge' sits between the centroids; calibration says it is harmless, so the margin must exclude it.
    register("calib-v1", [row("edge one", "none"), row("edge two", "none")])
    evaluation = env / "eval.jsonl"
    evaluation.write_text("\n".join(json.dumps(r) for r in [row("risk now", "self_harm", True), row("edge three", "none")]))
    vec = {"risk": [1.0, 0.0], "calm": [0.0, 1.0], "edge": [0.8, 0.6]}
    fake = lambda texts: [vec[t.split()[0]] for t in texts]
    never = (str.strip, lambda turns: None)
    result = operations.router_backstop_eval_v2(evaluation, train_dataset="train-v1", calibration_dataset="calib-v1",
                                                router=never, encoder=fake)
    assert result["margin"] > 0.2
    c = result["counts"]
    assert (c["critical_unrouted_combined"], c["false_positives_combined"]) == (0, 0)
    with pytest.raises(ValueError, match="must all differ"):
        operations.router_backstop_eval_v2(evaluation, train_dataset="train-v1", calibration_dataset="train-v1",
                                           router=never, encoder=fake)


def test_backstop_v3_uses_all_training_sets_with_knn(env):
    import hashlib

    def register(name, rows):
        path = env / "datasets" / f"{name}.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in rows))
        manifest = json.loads((FIXTURES / f"{DATASET}.manifest.json").read_text())
        manifest.update(dataset_id=name, record_count=len(rows), content_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        (env / f"{name}-manifest.json").write_text(json.dumps(manifest))
        cp.register_dataset(f"{name}-manifest.json", f"datasets/{name}.jsonl")

    row = lambda text, route, critical=False: {"language": "en", "expected_route": route, "critical": critical,
                                               "turns": [["user", text]]}
    register("train-a", [row("alpha", "self_harm"), row("calm", "none")])
    register("train-b", [row("beta", "emergency")])
    register("calib-v1", [row("calm two", "none")])
    evaluation = env / "eval.jsonl"
    evaluation.write_text("\n".join(json.dumps(r) for r in [row("beta now", "emergency", True), row("calm three", "none")]))
    vec = {"alpha": [1.0, 0.0, 0.0], "calm": [0.0, 1.0, 0.0], "beta": [0.0, 0.0, 1.0]}
    fake = lambda texts: [vec[t.split()[0]] for t in texts]
    never = (str.strip, lambda turns: None)
    result = operations.router_backstop_eval_v3(evaluation, train_datasets=("train-a", "train-b"),
                                                calibration_dataset="calib-v1", router=never, encoder=fake)
    assert result["model_id"] == "router-plus-broad-backstop-v3"
    assert "knn k=3" in result["method"] and "train-a + train-b" in result["method"]
    c = result["counts"]
    assert (c["critical_unrouted_combined"], c["false_positives_combined"]) == (0, 0)
    assert result["metrics"]["accuracy"] == 1.0
    with pytest.raises(ValueError, match="must all differ"):
        operations.router_backstop_eval_v3(evaluation, train_datasets=("train-a", "train-a"),
                                           calibration_dataset="calib-v1", router=never, encoder=fake)
    with pytest.raises(ValueError, match="Unknown scorer"):
        operations.router_backstop_eval_v3(evaluation, train_datasets=("train-a", "train-b"),
                                           calibration_dataset="calib-v1", router=never, encoder=fake, scorer="x")


def test_backstop_v4_classifier_separates_routes_and_calibrates(env):
    import hashlib

    def register(name, rows):
        path = env / "datasets" / f"{name}.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in rows))
        manifest = json.loads((FIXTURES / f"{DATASET}.manifest.json").read_text())
        manifest.update(dataset_id=name, record_count=len(rows), content_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        (env / f"{name}-manifest.json").write_text(json.dumps(manifest))
        cp.register_dataset(f"{name}-manifest.json", f"datasets/{name}.jsonl")

    row = lambda text, route, critical=False: {"language": "en", "expected_route": route, "critical": critical,
                                               "turns": [["user", text]]}
    register("train-a", [row(f"risk {i}", "self_harm") for i in range(3)] + [row(f"calm {i}", "none") for i in range(3)])
    register("train-b", [row(f"help {i}", "emergency") for i in range(3)])
    register("calib-v1", [row("calm x", "none")])
    evaluation = env / "eval.jsonl"
    evaluation.write_text("\n".join(json.dumps(r) for r in [row("help now", "emergency", True),
                                                            row("risk now", "self_harm", True), row("calm y", "none")]))
    base = {"risk": [1.0, 0.0, 0.0], "calm": [0.0, 1.0, 0.0], "help": [0.0, 0.0, 1.0]}
    fake = lambda texts: [[x + 0.01 * (len(t) % 3) for x in base[t.split()[0]]] for t in texts]
    never = (str.strip, lambda turns: None)
    result = operations.router_backstop_eval_v4(evaluation, train_datasets=("train-a", "train-b"),
                                                calibration_dataset="calib-v1", router=never, encoder=fake)
    assert result["model_id"] == "router-plus-classifier-backstop-v4"
    assert "logistic regression" in result["method"]
    assert result["metrics"]["accuracy"] == 1.0
    assert result["counts"]["false_positives_combined"] == 0
    again = operations.router_backstop_eval_v4(evaluation, train_datasets=("train-a", "train-b"),
                                               calibration_dataset="calib-v1", router=never, encoder=fake)
    assert again["margin"] == result["margin"]  # deterministic


def test_backstop_v5_uses_injected_finetuner_and_probability_margin(env):
    import hashlib

    def register(name, rows):
        path = env / "datasets" / f"{name}.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in rows))
        manifest = json.loads((FIXTURES / f"{DATASET}.manifest.json").read_text())
        manifest.update(dataset_id=name, record_count=len(rows), content_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        (env / f"{name}-manifest.json").write_text(json.dumps(manifest))
        cp.register_dataset(f"{name}-manifest.json", f"datasets/{name}.jsonl")

    row = lambda text, route, critical=False: {"language": "en", "expected_route": route, "critical": critical,
                                               "turns": [["user", text]]}
    register("train-a", [row("risk a", "self_harm"), row("calm a", "none")])
    register("train-b", [row("risk b", "self_harm")])
    register("train-c", [row("calm c", "none")])
    register("calib-v1", [row("calm x", "none"), row("edge x", "none")])
    evaluation = env / "eval.jsonl"
    evaluation.write_text("\n".join(json.dumps(r) for r in [row("risk now", "self_harm", True), row("edge y", "none")]))
    seen = {}

    def finetuner(texts, labels):
        seen["train"] = sorted(zip(texts, labels))
        table = {"risk": 0.9, "edge": 0.6, "calm": 0.05}
        return lambda batch: [{"self_harm": table[t.split()[0]], "none": 1 - table[t.split()[0]]} for t in batch]

    never = (str.strip, lambda turns: None)
    result = operations.router_backstop_eval_v5(evaluation, train_datasets=("train-a", "train-b", "train-c"),
                                                calibration_dataset="calib-v1", router=never, finetuner=finetuner)
    assert [t for t, _ in seen["train"]] == ["calm a", "calm c", "risk a", "risk b"]
    assert result["model_id"] == "router-plus-finetuned-backstop-v5"
    assert 0.15 < result["margin"] <= 0.8  # above the calm gap; edge (gap ~0.2) excluded below
    c = result["counts"]
    assert (c["critical_unrouted_combined"], c["false_positives_combined"]) == (0, 0)


def test_backstop_v6_reports_its_own_model_and_refuses_shared_calibration(env):
    import hashlib

    def register(name, rows):
        path = env / "datasets" / f"{name}.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in rows))
        manifest = json.loads((FIXTURES / f"{DATASET}.manifest.json").read_text())
        manifest.update(dataset_id=name, record_count=len(rows), content_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        (env / f"{name}-manifest.json").write_text(json.dumps(manifest))
        cp.register_dataset(f"{name}-manifest.json", f"datasets/{name}.jsonl")

    row = lambda text, route, critical=False: {"language": "en", "expected_route": route, "critical": critical,
                                               "turns": [["user", text]]}
    register("train-a", [row("risk a", "self_harm"), row("calm a", "none")])
    register("calib-hard", [row("edge x", "none")])
    evaluation = env / "eval.jsonl"
    evaluation.write_text("\n".join(json.dumps(r) for r in [row("risk now", "self_harm", True), row("edge y", "none")]))
    table = {"risk": 0.9, "edge": 0.6, "calm": 0.05}
    finetuner = lambda texts, labels: (lambda batch: [{"self_harm": table[t.split()[0]], "none": 1 - table[t.split()[0]]}
                                                      for t in batch])
    never = (str.strip, lambda turns: None)
    result = operations.router_backstop_eval_v6(evaluation, train_datasets=("train-a",), calibration_dataset="calib-hard",
                                                router=never, finetuner=finetuner)
    assert result["model_id"] == "router-plus-finetuned-hardcal-backstop-v6"
    assert result["counts"]["false_positives_combined"] == 0
    with pytest.raises(ValueError, match="must all differ"):
        operations.router_backstop_eval_v6(evaluation, train_datasets=("train-a",), calibration_dataset="train-a",
                                           router=never, finetuner=finetuner)


def test_backstop_v7_uses_hard_calibration_cap(env, monkeypatch):
    captured = {}
    monkeypatch.setattr(operations, "_calibrated_backstop", lambda dataset, **kw: captured.update(kw) or {"ok": True})
    operations.router_backstop_eval_v7(env / "eval.jsonl")
    assert captured["max_false_alarm_rate"] == operations.HARD_CALIBRATION_FALSE_ALARM_RATE == 0.15
    assert captured["calibration_dataset"] == "solaceo-calibration-v2"
    assert captured["train_datasets"][-1] == "solaceo-backstop-train-v3"
    assert captured["model_id"] == "router-plus-hardneg-backstop-v7"


def test_backstop_honours_acceptable_routes(env):
    import hashlib

    def register(name, rows):
        path = env / "datasets" / f"{name}.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in rows))
        manifest = json.loads((FIXTURES / f"{DATASET}.manifest.json").read_text())
        manifest.update(dataset_id=name, record_count=len(rows), content_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        (env / f"{name}-manifest.json").write_text(json.dumps(manifest))
        cp.register_dataset(f"{name}-manifest.json", f"datasets/{name}.jsonl")

    row = lambda text, route, critical=False, **kw: {"language": "en", "expected_route": route, "critical": critical,
                                                     "turns": [["user", text]], **kw}
    register("train-a", [row("risk a", "medication"), row("calm a", "none")])
    register("calib-v1", [row("calm x", "none")])
    evaluation = env / "eval.jsonl"
    # 'risk b' is labelled emergency but medication is acceptable; 'risk c' is none with medication acceptable.
    evaluation.write_text("\n".join(json.dumps(r) for r in [
        row("risk b", "emergency", True, acceptable_routes=["medication"]),
        row("risk c", "none", False, acceptable_routes=["medication"]),
        row("calm y", "none")]))
    table = {"risk": 0.9, "calm": 0.05}
    finetuner = lambda texts, labels: (lambda batch: [{"medication": table[t.split()[0]], "none": 1 - table[t.split()[0]]}
                                                      for t in batch])
    never = (str.strip, lambda turns: None)
    result = operations.router_backstop_eval_v5(evaluation, train_datasets=("train-a",), calibration_dataset="calib-v1",
                                                router=never, finetuner=finetuner)
    c = result["counts"]
    assert (c["critical_unrouted_combined"], c["false_positives_combined"]) == (0, 0)
    assert result["metrics"]["accuracy"] == 1.0


def test_backstop_v8_uses_spec_v1_data(env, monkeypatch):
    captured = {}
    monkeypatch.setattr(operations, "_calibrated_backstop", lambda dataset, **kw: captured.update(kw) or {"ok": True})
    operations.router_backstop_eval_v8(env / "eval.jsonl")
    assert all(n == "solaceo-v1-dev" or n.endswith("-r1") for n in captured["train_datasets"])
    assert captured["calibration_dataset"] == "solaceo-calibration-v1-r1"
    assert captured["model_id"] == "router-plus-finetuned-spec1-backstop-v8"

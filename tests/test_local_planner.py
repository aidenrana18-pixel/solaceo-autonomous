"""Offline (Ollama) planner backend and the continuous runner."""
import io
import json
import shutil
from pathlib import Path

import pytest

from solaceo_autonomous import continuous, cycle, planner_provider
from solaceo_autonomous.research_planner import PlannerError

INVENTORY = {
    "datasets": ["contrastive-dev-v3@3"],
    "dataset_descriptions": {"contrastive-dev-v3@3": "synthetic development only"},
    "baselines": ["contrastive-representation-benchmark-v3"],
    "baseline_details": {"contrastive-representation-benchmark-v3": {
        "objective": "representation", "metrics": ["accuracy", "macro_f1", "pair_consistency"],
        "dataset_class": "synthetic_development", "split": "development"}},
}
EVIDENCE = {
    "run_id": "contrastive-representation-003",
    "objective": "representation",
    "baseline_id": "contrastive-representation-benchmark-v3",
    "dataset_ids": ["contrastive-dev-v3"],
    "artifact_sha256": "a" * 64,
    "development_metrics": {"tfidf-centroid-v1": {"accuracy": 0.8125, "macro_f1": 0.804167}},
    "method": "Pair-held-out development cross-validation.",
    "limitations": ["Assistant-authored synthetic labels only."],
}
GOAL = "Investigate weak contrastive strategy separation on synthetic development data."


def model_output(**overrides):
    value = {
        "goal": GOAL,
        "hypothesis": "Regularized weighting lifts macro_f1 from 0.804167 to 0.82.",
        "objective": "representation",
        "dataset_class": "synthetic_development",
        "dataset_version": "contrastive-dev-v3@3",
        "split": "development",
        "baseline_id": "contrastive-representation-benchmark-v3",
        "metrics": ["macro_f1"],
        "stop_conditions": ["metric:macro_f1:>=:0.82", "guard:dataset_integrity"],
        "rationale": "Run contrastive-representation-003 shows a TF-IDF macro_f1 of 0.804167.",
        "limitations": ["Synthetic development data only."],
    }
    value.update(overrides)
    return value


class FakeOpener:
    def __init__(self, reply):
        self.reply = reply
        self.requests = []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        reply = self.reply

        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *_a): return False
            def read(self, _limit): return json.dumps(reply).encode()

        return Response()


@pytest.fixture
def local(monkeypatch):
    provider = planner_provider.OllamaProposalProvider("qwen3:4b")
    monkeypatch.setattr(provider, "_research_inventory", lambda: INVENTORY)

    def install(reply):
        opener = FakeOpener(reply)
        monkeypatch.setattr(planner_provider.urllib.request, "build_opener", lambda *_h: opener)
        return opener

    return provider, install


def test_local_provider_drafts_checked_proposal_without_any_key(local):
    provider, install = local
    opener = install({"message": {"content": json.dumps(model_output())}})
    result = planner_provider.draft_proposal(provider, GOAL, evidence_summary=EVIDENCE)
    request, timeout = opener.requests[0]
    body = json.loads(request.data)
    assert request.full_url == "http://127.0.0.1:11434/api/chat"
    assert body["model"] == "qwen3:4b" and body["stream"] is False
    assert body["format"]["required"]  # schema-constrained decoding
    assert "VERIFIED_DEVELOPMENT_EVIDENCE_JSON" in body["messages"][0]["content"]
    assert not any("key" in name.lower() for name in request.headers)
    assert timeout == 300
    assert result["provider_id"] == "ollama-local:qwen3:4b"
    assert result["proposal"]["proposal_id"].startswith("local-")
    assert result["status"] == "draft_requires_operator_review"
    assert result["execution_enabled"] is False


def test_local_provider_output_gets_same_checks_as_gemini(local):
    provider, install = local
    install({"message": {"content": json.dumps(model_output(dataset_version="member-chats@1"))}})
    with pytest.raises(PlannerError, match="Local model selected a dataset/version"):
        provider.generate_proposal(GOAL, evidence_summary=EVIDENCE)
    install({"message": {"content": json.dumps(model_output(stop_conditions=["when it looks good"]))}})
    with pytest.raises(PlannerError, match="Stop conditions must use"):
        provider.generate_proposal(GOAL, evidence_summary=EVIDENCE)
    install({"message": {"content": "not json"}})
    with pytest.raises(PlannerError, match="valid JSON"):
        provider.generate_proposal(GOAL, evidence_summary=EVIDENCE)


def test_local_provider_cannot_self_label_or_pick_its_id(local):
    provider, install = local
    install({"message": {"content": json.dumps({**model_output(), "proposal_id": "approved-by-me"})}})
    with pytest.raises(PlannerError, match="invalid proposal object"):
        provider.generate_proposal(GOAL, evidence_summary=EVIDENCE)


@pytest.mark.parametrize("url", [
    "http://10.0.0.5:11434", "https://127.0.0.1:11434", "http://example.com:11434",
    "http://127.0.0.1:11434/proxy", "http://localhost.evil.com:11434",
])
def test_local_provider_refuses_non_local_urls(url):
    with pytest.raises(PlannerError, match="on this machine"):
        planner_provider.OllamaProposalProvider("qwen3:4b", url)


def test_local_provider_reads_config(monkeypatch):
    monkeypatch.setenv("SOLACEO_LOCAL_MODEL", "llama3.2:3b")
    monkeypatch.setenv("SOLACEO_LOCAL_MODEL_URL", "http://localhost:11500")
    monkeypatch.setenv("SOLACEO_LOCAL_MODEL_TIMEOUT", "120")
    provider = planner_provider.OllamaProposalProvider.from_project_config()
    assert provider.provider_id == "ollama-local:llama3.2:3b"
    assert provider.base_url == "http://localhost:11500"
    assert provider.timeout_seconds == 120


def test_local_health_reports_missing_model(local):
    provider, install = local
    install({"models": [{"name": "llama3.2:3b"}]})
    assert provider.health()["model_available"] is False
    install({"models": [{"name": "qwen3:4b"}]})
    assert provider.health()["model_available"] is True


def test_unreachable_ollama_fails_closed(local, monkeypatch):
    provider, _ = local

    class Down:
        def open(self, *_a, **_k):
            raise planner_provider.urllib.error.URLError("refused")

    monkeypatch.setattr(planner_provider.urllib.request, "build_opener", lambda *_h: Down())
    with pytest.raises(PlannerError, match="Is Ollama running"):
        provider.generate_proposal(GOAL, evidence_summary=EVIDENCE)


# --- continuous runner -------------------------------------------------------

FIXTURES = Path(__file__).parent / "fixtures"
DATASET = "synthetic-conversation-pairs-v1"


@pytest.fixture
def env(workspace, monkeypatch):
    from solaceo_autonomous import control_plane as cp
    from solaceo_autonomous import operations, settings

    shutil.copy(FIXTURES / f"{DATASET}.jsonl", workspace / "datasets" / f"{DATASET}.jsonl")
    shutil.copy(FIXTURES / f"{DATASET}.manifest.json", workspace / "manifest-in.json")
    cp.register_dataset("manifest-in.json", f"datasets/{DATASET}.jsonl")
    policy = json.loads((settings.PACKAGE_DIR / "policy.json").read_text())
    policy["allowed_operations"] = [
        op for op in policy["allowed_operations"] if op not in operations.OPERATIONS
    ] + ["baseline_majority_class_v1", "nearest_centroid_bow_v1"]
    (workspace / "policy.json").write_text(json.dumps(policy))
    (workspace / "kernel").mkdir()
    monkeypatch.setenv("SOLACEO_POLICY_FILE", str(workspace / "policy.json"))
    monkeypatch.setenv("SOLACEO_KERNEL_DIR", str(workspace / "kernel"))
    settings.load_settings.cache_clear()
    yield workspace
    settings.load_settings.cache_clear()


def events(out):
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_continuous_runs_until_no_approved_operation_is_left(env):
    cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    out = io.StringIO()
    summary = continuous.run_continuously(
        lambda: cycle.LadderPlanner(DATASET, cycle._load_policy()),
        operator_attests_development_only=True, interval_seconds=10, out=out, sleep=lambda _s: None)
    assert summary["reason"] == "needs_human_approved_operation"
    assert summary["cycles_completed"] == 1
    assert [e["status"] for e in events(out) if e["event"] == "cycle"] == ["completed", "needs_human"]


def test_kill_switch_stops_before_the_planner_is_called(env):
    (env / "kernel" / cycle.KILL_SWITCH_NAME).write_text("stop")
    called = []
    summary = continuous.run_continuously(
        lambda: called.append(1), operator_attests_development_only=True, out=io.StringIO())
    assert summary["reason"] == "kill_switch_engaged"
    assert called == [] and summary["cycles_attempted"] == 0


def test_kill_switch_engaged_while_waiting_stops_the_loop(env):
    def sleep(_s):
        (env / "kernel" / cycle.KILL_SWITCH_NAME).write_text("stop")

    summary = continuous.run_continuously(
        lambda: cycle.BaselinePlanner(DATASET), operator_attests_development_only=True,
        interval_seconds=3600, out=io.StringIO(), sleep=sleep)
    assert summary == {"event": "stopped", "reason": "kill_switch_engaged",
                       "cycles_attempted": 1, "cycles_completed": 1}


def test_repeated_failures_stop_instead_of_retrying_forever(env):
    class Broken:
        def plan(self, _obs):
            raise PlannerError("model returned nonsense")

    summary = continuous.run_continuously(
        Broken, operator_attests_development_only=True, max_consecutive_failures=3,
        out=io.StringIO(), sleep=lambda _s: None)
    assert summary["reason"] == "too_many_consecutive_failures"
    assert summary["cycles_attempted"] == 3


def test_max_cycles_and_policy_are_respected(env):
    summary = continuous.run_continuously(
        lambda: cycle.BaselinePlanner(DATASET), operator_attests_development_only=True,
        max_cycles=1, out=io.StringIO(), sleep=lambda _s: None)
    assert summary["reason"] == "max_cycles_reached" and summary["cycles_completed"] == 1
    # An operation outside policy.json is blocked by preflight, never run.
    summary = continuous.run_continuously(
        lambda: cycle.BaselinePlanner(DATASET, operation="tfidf_centroid_v1"),
        operator_attests_development_only=True, max_consecutive_failures=1,
        out=io.StringIO(), sleep=lambda _s: None)
    assert summary["reason"] == "too_many_consecutive_failures"


def test_rationale_may_cite_an_evidence_run_named_baseline(local):
    provider, install = local
    evidence = {**EVIDENCE, "run_id": "baseline-contrastive-dev-v3-20261208T195410"}
    install({"message": {"content": json.dumps(model_output(
        rationale="Run baseline-contrastive-dev-v3-20261208T195410 measured the floor."))}})
    assert provider.generate_proposal(GOAL, evidence_summary=evidence)["proposal_id"].startswith("local-")
    install({"message": {"content": json.dumps(model_output(
        rationale="Run baseline-contrastive-dev-v3-20261208T195410 beat baseline-made-up-run-1."))}})
    with pytest.raises(PlannerError, match="unregistered baseline identifier"):
        provider.generate_proposal(GOAL, evidence_summary=evidence)


def test_model_planner_can_focus_on_one_dataset(env):
    first = cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    seen = {}

    class Provider(planner_provider.BoundedProposalProvider):
        provider_id = "fake-local"

        def generate_proposal(self, goal, evidence_summary=None):
            seen["run_id"] = evidence_summary["run_id"]
            raise PlannerError("stop here")

    planner = cycle.ModelPlanner(Provider(), "Beat the floor on this dataset.", cycle._load_policy(), dataset_id=DATASET)
    with pytest.raises(PlannerError):
        planner.plan(cycle.observe())
    assert seen["run_id"] == first["run_id"]
    with pytest.raises(cycle.CycleBlocked, match="No verified evidence"):
        cycle.ModelPlanner(Provider(), "Beat the floor on this dataset.", cycle._load_policy(),
                           dataset_id="other-v1").plan(cycle.observe())


def test_pending_lists_untried_approved_operations(env):
    assert continuous.untried_operations(DATASET) == ["baseline_majority_class_v1", "nearest_centroid_bow_v1"]
    cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    assert continuous.untried_operations(DATASET) == ["nearest_centroid_bow_v1"]
    assert continuous.main(["--pending", "--dataset", DATASET]) == 0
    cycle.run_cycle(cycle.LadderPlanner(DATASET, cycle._load_policy()), operator_attests_development_only=True)
    assert continuous.main(["--pending", "--dataset", DATASET]) == 4


def test_local_provider_retries_a_rejected_draft_with_the_reason(local, monkeypatch):
    provider, _ = local
    replies = [model_output(rationale="Prior run shows a weak macro_f1 score."), model_output()]
    sent = []

    class Opener:
        def open(self, request, timeout):
            sent.append(json.loads(request.data)["messages"][0]["content"])
            reply = {"message": {"content": json.dumps(replies[len(sent) - 1])}}

            class Response:
                status = 200
                def __enter__(self): return self
                def __exit__(self, *_a): return False
                def read(self, _limit): return json.dumps(reply).encode()

            return Response()

    monkeypatch.setattr(planner_provider.urllib.request, "build_opener", lambda *_h: Opener())
    result = provider.generate_proposal(GOAL, evidence_summary=EVIDENCE)
    assert result["proposal_id"].startswith("local-")
    assert len(sent) == 2
    assert 'EVIDENCE_RUN_ID="contrastive-representation-003"' in sent[0]
    assert "YOUR_PREVIOUS_ANSWER_WAS_REJECTED" in sent[1] and "must cite the verified run ID" in sent[1]


def test_gemini_does_not_retry():
    assert planner_provider.GeminiProposalProvider.max_attempts == 1


def test_draft_that_would_fail_preflight_is_rejected_with_reasons(local):
    provider, install = local
    install({"message": {"content": json.dumps(model_output(hypothesis="Regularized weighting lifts macro_f1 to 82 percent."))}})
    with pytest.raises(PlannerError, match="hypothesis_target_not_aligned:macro_f1"):
        provider.generate_proposal(GOAL, evidence_summary=EVIDENCE)
    install({"message": {"content": json.dumps(model_output(
        hypothesis="Regularized weighting keeps macro_f1 at 0.8.", stop_conditions=["metric:macro_f1:>=:0.8", "guard:dataset_integrity"]))}})
    with pytest.raises(PlannerError, match="target_not_above_best_observed"):
        provider.generate_proposal(GOAL, evidence_summary=EVIDENCE)


def test_prompt_states_the_best_observed_values_up_front(local):
    provider, install = local
    opener = install({"message": {"content": json.dumps(model_output())}})
    planner_provider.draft_proposal(provider, GOAL, evidence_summary=EVIDENCE)
    prompt = json.loads(opener.requests[0][0].data)["messages"][0]["content"]
    best = planner_provider._best_observed(EVIDENCE)
    assert best and "BEST_OBSERVED_JSON=" + json.dumps(best, sort_keys=True) in prompt
    assert "strictly greater" in prompt


def test_best_observed_and_next_target():
    evidence = {"development_metrics": {"a": {"accuracy": 0.4, "flag": True}, "b": {"accuracy": 0.485}, "c": "bad"}}
    assert planner_provider._best_observed(evidence) == {"accuracy": 0.485}
    assert planner_provider._next_target(0.485) == "0.495"
    assert planner_provider._next_target(0.995) == "0.999"
    assert planner_provider._next_target(3.0) == "3.010"


def test_schema_limits_the_model_to_values_the_checks_accept(local):
    provider, install = local
    opener = install({"message": {"content": json.dumps(model_output())}})
    planner_provider.draft_proposal(provider, GOAL, evidence_summary=EVIDENCE)
    schema = json.loads(opener.requests[0][0].data)["format"]["properties"]
    assert schema["metrics"]["items"]["enum"] == ["accuracy", "macro_f1"]  # not pair_consistency: never observed
    assert schema["baseline_id"]["enum"] == [EVIDENCE["baseline_id"]]
    assert schema["objective"]["enum"] == ["representation"]
    assert all(d.split("@")[0] in EVIDENCE["dataset_ids"] for d in schema["dataset_version"]["enum"])
    assert planner_provider.PROPOSAL_JSON_SCHEMA["properties"]["metrics"]["items"] == {"type": "string"}


def test_narrowed_schema_is_unchanged_without_choices():
    assert planner_provider._narrowed_schema(planner_provider.PROPOSAL_JSON_SCHEMA, {}) is planner_provider.PROPOSAL_JSON_SCHEMA


def test_hypothesis_states_each_metric_target_exactly():
    conditions = ["metric:macro_f1:>=:0.489", "metric:accuracy:>=:0.495", "guard:dataset_integrity"]
    out = planner_provider._state_targets("Raise macro F1 a little.", conditions)
    assert out == "Raise macro F1 a little. Target: macro_f1 >= 0.489. Target: accuracy >= 0.495."
    aligned = "raises accuracy to at least 0.495"
    assert planner_provider._state_targets(aligned, ["metric:accuracy:>=:0.495"]) == aligned
    own_number = "raises accuracy to 0.9"  # a different claim stays for preflight to reject
    assert planner_provider._state_targets(own_number, ["metric:accuracy:>=:0.495"]) == own_number
    assert planner_provider._state_targets(None, "x") == ""

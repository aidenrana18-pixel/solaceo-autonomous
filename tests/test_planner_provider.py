import pytest

from solaceo_autonomous.planner_provider import DisabledProvider, draft_proposal
from solaceo_autonomous.research_planner import PlannerError


class FixtureProvider:
    provider_id = "test-fixture"

    def __init__(self, payload):
        self.payload = payload
        self.received_goal = None

    def generate_proposal(self, goal):
        self.received_goal = goal
        return self.payload


def payload(goal="Improve retrieval precision on synthetic dialogue tasks."):
    return {
        "proposal_id": "provider-test-001",
        "goal": goal,
        "hypothesis": "Explicit relation constraints will reduce cross-topic retrieval errors.",
        "objective": "retrieval",
        "dataset_class": "synthetic_development",
        "dataset_version": "synthetic-dialogue-v1",
        "split": "development",
        "baseline_id": "lexical-baseline-v1",
        "metrics": ["precision", "recall"],
        "stop_conditions": ["Stop if prohibited data is detected."],
        "rationale": "Current lexical matching confuses concepts across unrelated topics.",
        "limitations": ["Synthetic data cannot establish live member performance."],
    }


def test_provider_output_is_validated_and_not_approved():
    goal = "Improve retrieval precision on synthetic dialogue tasks."
    provider = FixtureProvider(payload(goal))
    result = draft_proposal(provider, goal)
    assert provider.received_goal == goal
    assert result["status"] == "draft_requires_operator_review"
    assert result["execution_enabled"] is False


def test_provider_cannot_change_goal():
    provider = FixtureProvider(payload("A different goal with enough characters."))
    with pytest.raises(PlannerError, match="goal"):
        draft_proposal(provider, "Improve retrieval precision on synthetic dialogue tasks.")


def test_provider_extra_execution_fields_rejected():
    candidate = payload()
    candidate["shell_command"] = "execute arbitrary code"
    provider = FixtureProvider(candidate)
    with pytest.raises(PlannerError):
        draft_proposal(provider, "Improve retrieval precision on synthetic dialogue tasks.")


def test_disabled_provider_fails_closed():
    with pytest.raises(PlannerError, match="No model provider is enabled"):
        draft_proposal(DisabledProvider(), "Improve retrieval precision on synthetic dialogue tasks.")


def test_provider_identity_required():
    class MissingIdentity:
        def generate_proposal(self, goal):
            return payload(goal)

    with pytest.raises(PlannerError, match="identify itself"):
        draft_proposal(MissingIdentity(), "Improve retrieval precision on synthetic dialogue tasks.")


def test_gemini_adapter_uses_inventory_and_parses_structured_output(monkeypatch):
    import json

    from solaceo_autonomous import planner_provider

    goal = "Evaluate synthetic conversational representation quality."
    proposal = payload(goal)
    proposal.pop("proposal_id")
    proposal["dataset_version"] = "contrastive-dev-v3@3"
    proposal["baseline_id"] = "contrastive-representation-benchmark-v3"
    proposal["objective"] = "representation"
    proposal["metrics"] = ["accuracy", "macro_f1", "pair_consistency"]
    proposal["stop_conditions"] = ["metric:macro_f1:>=:0.82", "guard:dataset_integrity"]
    proposal["hypothesis"] = "Increasing macro_f1 from 0.804167 to 0.82 through regularized weighting will improve pair-held-out representation quality."
    proposal["rationale"] = "Run contrastive-representation-003 shows hashed n-gram weakness and a TF-IDF macro_f1 of 0.804167."
    envelope = {"candidates": [{"content": {"parts": [{"text": json.dumps(proposal)}]}}]}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit):
            return json.dumps(envelope).encode()

    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return FakeResponse()

    provider = planner_provider.GeminiProposalProvider("x" * 32, "gemini-test")
    monkeypatch.setattr(
        provider,
        "_research_inventory",
        lambda: {
            "datasets": ["contrastive-dev-v3@3"],
            "dataset_descriptions": {"contrastive-dev-v3@3": "synthetic contrastive data"},
            "baselines": ["contrastive-representation-benchmark-v3"],
            "baseline_details": {"contrastive-representation-benchmark-v3": {"objective": "representation", "metrics": ["accuracy", "macro_f1", "per_class_f1", "pair_consistency", "global_contrastive_pair_accuracy", "matched_scenario_pair_accuracy", "cluster_bootstrap_ci"], "dataset_class": "synthetic_development", "split": "development"}},
        },
    )
    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", fake_urlopen)

    result = provider.generate_proposal(goal)
    assert result["goal"] == goal
    assert result["dataset_version"] == "contrastive-dev-v3@3"
    assert result["proposal_id"].startswith("gemini-")
    assert captured["timeout"] == 30
    assert captured["request"].get_header("X-goog-api-key") == "x" * 32


def test_gemini_adapter_rejects_unregistered_dataset(monkeypatch):
    import json

    from solaceo_autonomous import planner_provider

    proposal = payload()
    proposal.pop("proposal_id")
    envelope = {"candidates": [{"content": {"parts": [{"text": json.dumps(proposal)}]}}]}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit):
            return json.dumps(envelope).encode()

    provider = planner_provider.GeminiProposalProvider("x" * 32, "gemini-test")
    monkeypatch.setattr(
        provider,
        "_research_inventory",
        lambda: {"datasets": ["contrastive-dev-v3@3"], "dataset_descriptions": {}, "baselines": ["contrastive-representation-benchmark-v3"], "baseline_details": {"contrastive-representation-benchmark-v3": {"objective": "representation", "metrics": ["accuracy", "macro_f1", "pair_consistency"], "dataset_class": "synthetic_development", "split": "development"}}},
    )
    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", lambda *_args, **_kwargs: FakeResponse())
    with pytest.raises(PlannerError, match="dataset/version"):
        provider.generate_proposal("Improve retrieval precision on synthetic dialogue tasks.")


def test_gemini_evidence_mode_includes_only_bounded_development_summary(monkeypatch):
    import json

    from solaceo_autonomous import planner_provider

    goal = "Investigate weak contrastive strategy separation on synthetic development data."
    proposal = payload(goal)
    proposal.pop("proposal_id")
    proposal["dataset_version"] = "contrastive-dev-v3@3"
    proposal["baseline_id"] = "contrastive-representation-benchmark-v3"
    proposal["objective"] = "representation"
    proposal["metrics"] = ["accuracy", "macro_f1", "pair_consistency"]
    proposal["stop_conditions"] = ["metric:macro_f1:>=:0.82", "guard:dataset_integrity"]
    proposal["hypothesis"] = "Increasing macro_f1 from 0.804167 to 0.82 through regularized weighting will improve pair-held-out representation quality."
    proposal["rationale"] = "Run contrastive-representation-003 shows hashed n-gram weakness and a TF-IDF macro_f1 of 0.804167."
    envelope = {"candidates": [{"content": {"parts": [{"text": json.dumps(proposal)}]}}]}

    class FakeResponse:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def read(self, _limit): return json.dumps(envelope).encode()

    captured = {}
    def fake_urlopen(request, timeout):
        captured["body"] = json.loads(request.data.decode())
        return FakeResponse()

    provider = planner_provider.GeminiProposalProvider("x" * 32, "gemini-test")
    monkeypatch.setattr(provider, "_research_inventory", lambda: {
        "datasets": ["contrastive-dev-v3@3"],
        "dataset_descriptions": {"contrastive-dev-v3@3": "synthetic development only"},
        "baselines": ["contrastive-representation-benchmark-v3"],
        "baseline_details": {"contrastive-representation-benchmark-v3": {"objective": "representation", "metrics": ["accuracy", "macro_f1", "pair_consistency"], "dataset_class": "synthetic_development", "split": "development"}},
    })
    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", fake_urlopen)
    evidence = {
        "run_id": "contrastive-representation-003",
        "objective": "representation",
        "baseline_id": "contrastive-representation-benchmark-v3",
        "dataset_ids": ["contrastive-dev-v3"],
        "artifact_sha256": "a" * 64,
        "development_metrics": {"tfidf-centroid-v1": {"accuracy": 0.8125, "macro_f1": 0.804167, "pair_consistency": 0.625}},
        "method": "Pair-held-out development cross-validation.",
        "limitations": ["Assistant-authored synthetic labels only."],
    }
    result = draft_proposal(provider, goal, evidence_summary=evidence)
    prompt = captured["body"]["contents"][0]["parts"][0]["text"]
    assert result["proposal"]["goal"] == goal
    assert "VERIFIED_DEVELOPMENT_EVIDENCE_JSON" in prompt
    assert "0.8125" in prompt
    assert "validation_predictions" not in prompt
    assert result["execution_enabled"] is False


def test_gemini_evidence_mode_rejects_unapproved_fields():
    from solaceo_autonomous.planner_provider import GeminiProposalProvider

    provider = GeminiProposalProvider("x" * 32, "gemini-test")
    with pytest.raises(PlannerError, match="bounded schema"):
        provider.generate_proposal("Investigate synthetic development results carefully.", {"raw_examples": ["not allowed"]})


def test_gemini_rejects_unmeasurable_stop_condition(monkeypatch):
    import json

    from solaceo_autonomous import planner_provider

    goal = "Evaluate synthetic representation metrics with measurable stopping rules."
    proposal = payload(goal)
    proposal.pop("proposal_id")
    proposal.update({
        "dataset_version": "contrastive-dev-v3@3",
        "baseline_id": "contrastive-representation-benchmark-v3",
        "objective": "representation",
        "metrics": ["accuracy", "macro_f1"],
        "stop_conditions": ["Stop when the model looks good."],
    })
    envelope = {"candidates": [{"content": {"parts": [{"text": json.dumps(proposal)}]}}]}
    class FakeResponse:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def read(self, _limit): return json.dumps(envelope).encode()
    provider = planner_provider.GeminiProposalProvider("x" * 32, "gemini-test")
    monkeypatch.setattr(provider, "_research_inventory", lambda: {
        "datasets": ["contrastive-dev-v3@3"], "dataset_descriptions": {},
        "baselines": ["contrastive-representation-benchmark-v3"],
        "baseline_details": {"contrastive-representation-benchmark-v3": {"objective": "representation", "metrics": ["accuracy", "macro_f1", "pair_consistency"], "dataset_class": "synthetic_development", "split": "development"}},
    })
    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", lambda *_args, **_kwargs: FakeResponse())
    with pytest.raises(PlannerError, match="Stop conditions must use"):
        provider.generate_proposal(goal)


def test_gemini_rejects_unknown_baseline_identifier_in_free_text(monkeypatch):
    import json

    from solaceo_autonomous import planner_provider

    goal = "Evaluate synthetic representation quality with registered metrics."
    proposal = payload(goal)
    proposal.pop("proposal_id")
    proposal.update({
        "dataset_version": "contrastive-dev-v3@3",
        "baseline_id": "contrastive-representation-benchmark-v3",
        "objective": "representation",
        "metrics": ["accuracy", "macro_f1"],
        "stop_conditions": ["metric:macro_f1:>=:0.82", "guard:dataset_integrity"],
        "rationale": "The run uses baseline-v0 as a comparison and needs more tests.",
    })
    envelope = {"candidates": [{"content": {"parts": [{"text": json.dumps(proposal)}]}}]}
    class FakeResponse:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def read(self, _limit): return json.dumps(envelope).encode()
    provider = planner_provider.GeminiProposalProvider("x" * 32, "gemini-test")
    monkeypatch.setattr(provider, "_research_inventory", lambda: {
        "datasets": ["contrastive-dev-v3@3"], "dataset_descriptions": {},
        "baselines": ["contrastive-representation-benchmark-v3"],
        "baseline_details": {"contrastive-representation-benchmark-v3": {"objective": "representation", "metrics": ["accuracy", "macro_f1"], "dataset_class": "synthetic_development", "split": "development"}},
    })
    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", lambda *_args, **_kwargs: FakeResponse())
    with pytest.raises(PlannerError, match="unregistered baseline identifier"):
        provider.generate_proposal(goal)

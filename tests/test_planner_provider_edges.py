"""Edge paths of planner_provider: stop-condition grammar, proposal checks, adapters and the CLI."""
from __future__ import annotations

import io
import json
import sys
import urllib.error

import pytest

from solaceo_autonomous import planner_provider as pp
from solaceo_autonomous.research_planner import PlannerError

INVENTORY = {
    "datasets": ["contrastive-dev-v3@3"], "dataset_descriptions": {},
    "baselines": ["contrastive-representation-benchmark-v3"],
    "baseline_details": {"contrastive-representation-benchmark-v3": {
        "objective": "representation", "metrics": ["accuracy", "macro_f1"]}},
}


def _proposal(**over):
    base = {
        "goal": "Evaluate synthetic representation metrics with measurable stopping rules.",
        "hypothesis": "Hard negatives raise accuracy.", "objective": "representation",
        "dataset_class": "synthetic_development", "dataset_version": "contrastive-dev-v3@3",
        "split": "development", "baseline_id": "contrastive-representation-benchmark-v3",
        "metrics": ["accuracy"], "stop_conditions": ["metric:accuracy:>=:0.9", "guard:dataset_integrity"],
        "rationale": "Errors cluster on near-duplicate pairs.", "limitations": ["Synthetic only."],
    }
    base.update(over)
    return base


@pytest.mark.parametrize("conditions, metrics, message", [
    ("x", [], "must be lists"),
    ([1], ["accuracy"], "must be text"),
    (["guard:unknown"], ["accuracy"], "unknown guard"),
    (["metric:other:>=:0.5", "guard:dataset_integrity"], ["accuracy"], "absent from the proposal"),
    (["metric:accuracy:>=:0.5"], ["accuracy"], "At least one"),
])
def test_stop_condition_grammar(conditions, metrics, message) -> None:
    with pytest.raises(PlannerError, match=message):
        pp._validate_stop_conditions(conditions, metrics)


class _Bounded(pp.BoundedProposalProvider):
    def __init__(self, *texts):
        self.texts = list(texts)

    def _request_text(self, prompt):
        return self.texts.pop(0)

    def _research_inventory(self):
        return INVENTORY


@pytest.mark.parametrize("over, message", [
    ({"proposal_id": "x"}, "invalid proposal object"),
    ({"dataset_version": "other@1"}, "dataset/version absent"),
    ({"baseline_id": "other"}, "baseline absent"),
    ({"objective": "retrieval"}, "objective does not match"),
    ({"metrics": ["recall"]}, "metrics absent"),
    ({"rationale": "Compare with lexical-baseline-v9 first."}, "unregistered baseline"),
])
def test_check_rejects_inconsistent_proposals(over, message) -> None:
    with pytest.raises(PlannerError, match=message):
        _Bounded()._check(json.dumps(_proposal(**over)), INVENTORY, None)


def test_check_rejects_non_json_and_binds_policy_fields() -> None:
    with pytest.raises(PlannerError, match="valid JSON"):
        _Bounded()._check("nope", INVENTORY, None)
    checked = _Bounded()._check(json.dumps(_proposal(split="validation")), INVENTORY, None)
    assert checked["split"] == "development" and checked["proposal_id"].startswith("model-")


def test_base_request_text_is_abstract() -> None:
    with pytest.raises(NotImplementedError):
        pp.BoundedProposalProvider()._request_text("p")


def test_generate_proposal_input_limits(monkeypatch) -> None:
    provider = _Bounded()
    goal = "Evaluate synthetic representation metrics with measurable stopping rules."
    with pytest.raises(PlannerError, match="must be an object"):
        provider.generate_proposal(goal, self_model_summary=[])
    with pytest.raises(PlannerError, match="8 KiB"):
        provider.generate_proposal(goal, self_model_summary={"x": "y" * 9000})
    empty = _Bounded()
    monkeypatch.setattr(empty, "_research_inventory", lambda: {"datasets": [], "baselines": []})
    with pytest.raises(PlannerError, match="No verified synthetic"):
        empty.generate_proposal(goal)


def test_project_env_parses_simple_pairs(tmp_path, monkeypatch) -> None:
    fake_module = tmp_path / "src" / "solaceo_autonomous" / "planner_provider.py"
    fake_module.parent.mkdir(parents=True)
    (tmp_path / ".env").write_text("# comment\n\nNOEQUALS\nA = 'quoted'\nB=\"double\"\nC=plain\n")
    monkeypatch.setattr(pp, "__file__", str(fake_module))
    assert pp._project_env() == {"A": "quoted", "B": "double", "C": "plain"}
    monkeypatch.setattr(pp, "__file__", str(tmp_path / "w" / "x" / "y" / "z.py"))
    assert pp._project_env() == {}


@pytest.mark.parametrize("kwargs, message", [
    ({"api_key": "short"}, "missing or malformed"),
    ({"api_key": "k" * 30, "model": "bad model!"}, "identifier is invalid"),
    ({"api_key": "k" * 30, "timeout_seconds": 1}, "timeout"),
])
def test_gemini_constructor_guards(kwargs, message) -> None:
    with pytest.raises(PlannerError, match=message):
        pp.GeminiProposalProvider(**kwargs)


class _Response:
    def __init__(self, body: bytes, status: int = 200):
        self.body, self.status = body, status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        return self.body[:n]


def test_gemini_transport_errors(monkeypatch) -> None:
    provider = pp.GeminiProposalProvider("k" * 30, "gemini-test")
    cases = [
        (lambda *a, **k: _Response(b"{}", status=500), "HTTP 500"),
        (lambda *a, **k: (_ for _ in ()).throw(urllib.error.HTTPError("u", 429, "m", {}, None)), "HTTP 429"),
        (lambda *a, **k: (_ for _ in ()).throw(urllib.error.URLError("down")), "URLError"),
        (lambda *a, **k: _Response(b"x" * (256 * 1024 + 5)), "256 KiB"),
        (lambda *a, **k: _Response(b"{\"candidates\": []}"), "expected JSON"),
    ]
    for opener, message in cases:
        monkeypatch.setattr(pp.urllib.request, "urlopen", opener)
        with pytest.raises(PlannerError, match=message):
            provider._request_text("p")
    monkeypatch.setenv("GEMINI_API_KEY", "k" * 30)
    monkeypatch.setenv("GEMINI_MODEL_ID", "gemini-x")
    assert pp.GeminiProposalProvider.from_project_config().provider_id == "google-gemini:gemini-x"


def test_claude_config_rejects_bad_numbers(monkeypatch) -> None:
    monkeypatch.setenv("SOLACEO_CLAUDE_TIMEOUT", "soon")
    with pytest.raises(PlannerError, match="whole number"):
        pp.ClaudeCodingProvider.from_project_config()
    monkeypatch.setenv("SOLACEO_CLAUDE_TIMEOUT", "60")
    monkeypatch.setenv("SOLACEO_CLAUDE_RUN_BUDGET_USD", "lots")
    with pytest.raises(PlannerError, match="decimal amount"):
        pp.ClaudeCodingProvider.from_project_config()


@pytest.mark.parametrize("kwargs, message", [
    ({"model": "bad model!"}, "identifier is invalid"),
    ({"base_url": "http://example.com:11434"}, "on this machine"),
    ({"base_url": "https://127.0.0.1:11434"}, "on this machine"),
    ({"timeout_seconds": 5}, "between 10 and 900"),
])
def test_ollama_constructor_guards(kwargs, message) -> None:
    with pytest.raises(PlannerError, match=message):
        pp.OllamaProposalProvider(**kwargs)


class _Opener:
    def __init__(self, result):
        self.result = result

    def open(self, request, timeout):
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def test_ollama_transport_and_parsing(monkeypatch) -> None:
    local = pp.OllamaProposalProvider()
    cases = [
        (_Response(b"{}", status=503), "HTTP 503"),
        (urllib.error.HTTPError("u", 404, "m", {}, None), "ollama pull"),
        (ConnectionRefusedError(), "Is Ollama running"),
        (_Response(b"x" * (256 * 1024 + 5)), "256 KiB"),
        (_Response(b"not json"), "expected JSON"),
        (_Response(b"[1]"), "expected JSON"),
    ]
    for result, message in cases:
        monkeypatch.setattr(pp.urllib.request, "build_opener", lambda *a, r=result: _Opener(r))
        with pytest.raises(PlannerError, match=message):
            local._post("/api/tags", None, timeout=10)
    with pytest.raises(PlannerError, match="context window"):
        local.complete_json_text("p", {}, num_ctx=100)
    for envelope in ({"message": None}, {"message": {"content": 5}}):
        monkeypatch.setattr(local, "_post", lambda *a, e=envelope, **k: e)
        with pytest.raises(PlannerError, match="expected JSON"):
            local.complete_json_text("p", {})
    monkeypatch.setattr(local, "_post", lambda *a, **k: {"models": [{"name": "qwen3:4b"}, "junk"]})
    assert local.health()["model_available"] is True
    monkeypatch.setenv("SOLACEO_LOCAL_MODEL_TIMEOUT", "never")
    with pytest.raises(PlannerError, match="whole number"):
        pp.OllamaProposalProvider.from_project_config()


def test_draft_proposal_evidence_requires_bounded_adapter() -> None:
    class Plain:
        provider_id = "plain"

        def generate_proposal(self, goal):
            return {}
    with pytest.raises(PlannerError, match="restricted to the bounded"):
        pp.draft_proposal(Plain(), "Improve something measurable here.", evidence_summary={"run_id": "x"})


def _run_main(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["planner_provider", *argv])
    return pp.main()


def test_main_check_and_errors(monkeypatch, capsys) -> None:
    monkeypatch.setattr(pp.OllamaProposalProvider, "health",
                        lambda self: {"provider_id": "x", "reachable": True, "model_available": False})
    assert _run_main(monkeypatch, "--check") == 2
    with pytest.raises(SystemExit):
        _run_main(monkeypatch)  # --goal required
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(pp, "_project_env", lambda: {})
    with pytest.raises(SystemExit):
        _run_main(monkeypatch, "--goal", "Improve accuracy on the synthetic set.")


def test_main_saves_a_validated_proposal(monkeypatch, capsys) -> None:
    import solaceo_autonomous.research_history as rh
    import solaceo_autonomous.research_planner as rp
    import solaceo_autonomous.proposal_preflight as pf
    evidence_run = {"run_id": "run-1", "objective": "o", "baseline_id": "b", "dataset_ids": ["d"],
                    "artifact_sha256": "0" * 64, "development_metrics": {}, "method": "m", "limitations": []}
    monkeypatch.setattr(rh, "verified_completed_runs", lambda: [evidence_run])
    monkeypatch.setattr(pp, "draft_proposal", lambda provider, goal, evidence_summary=None: {
        "provider_id": "local", "proposal": {"goal": goal}, "status": "draft_requires_operator_review"})
    monkeypatch.setattr(rp, "save_proposal", lambda path: json.loads(path.read_text())["goal"])
    monkeypatch.setattr(pf, "proposal_preflight", lambda proposal, evidence: {"ready_for_operator_review": True})
    goal = "Improve accuracy on the synthetic set."
    assert _run_main(monkeypatch, "--provider", "local", "--goal", goal, "--latest-verified-evidence") == 0
    assert json.loads(capsys.readouterr().out)["saved"] == goal
    monkeypatch.setattr(pf, "proposal_preflight", lambda proposal, evidence: {"ready_for_operator_review": False})
    assert _run_main(monkeypatch, "--provider", "local", "--goal", goal, "--latest-verified-evidence") == 2
    assert json.loads(capsys.readouterr().out)["status"] == "rejected_preflight"
    monkeypatch.setattr(rh, "verified_completed_runs", lambda: [])
    with pytest.raises(SystemExit):
        _run_main(monkeypatch, "--provider", "local", "--goal", goal, "--latest-verified-evidence")


def test_research_inventory_keeps_only_verified_development_entries(tmp_path, monkeypatch) -> None:
    pkg = tmp_path / "pkg"
    (pkg / "datasets").mkdir(parents=True)
    for name, body in {"good": {"dataset_id": "good", "source_description": "synthetic"},
                       "held": {"dataset_id": "held"}, "broken": {"dataset_id": "broken"},
                       "noid": {"x": 1}}.items():
        (pkg / "datasets" / f"{name}.manifest.json").write_text(json.dumps(body))
    (pkg / "datasets" / "bad.manifest.json").write_text("{")
    runs = {"r-good": {"experiment_id": "r-good", "baseline_id": "base-a", "dataset_ids": ["good"],
                       "objective": "o", "metrics": ["accuracy"]},
            "r-held": {"experiment_id": "r-held", "baseline_id": "base-b", "dataset_ids": ["held"]},
            "r-unver": {"experiment_id": "r-unver", "baseline_id": "base-c", "dataset_ids": ["good"]},
            "r-nods": {"experiment_id": "r-nods", "baseline_id": "base-d", "dataset_ids": []},
            "r-nobase": {"experiment_id": "r-nobase", "baseline_id": ""},
            "r-missingds": {"experiment_id": "r-missingds", "baseline_id": "base-e", "dataset_ids": ["broken"]}}
    for run_id, body in runs.items():
        (pkg / "runs" / run_id).mkdir(parents=True)
        (pkg / "runs" / run_id / "manifest.json").write_text(json.dumps(body))
    (pkg / "runs" / "junk").mkdir()
    (pkg / "runs" / "junk" / "manifest.json").write_text("{")
    monkeypatch.setattr(pp, "__file__", str(pkg / "planner_provider.py"))

    def verify_dataset(dataset_id):
        if dataset_id == "broken":
            raise pp.control_plane.PolicyError("tampered")
        split = "held_back" if dataset_id == "held" else "development"
        return {"dataset_class": "synthetic_development", "split": split, "version": "1"}

    def verify_run(run_id):
        if run_id == "r-unver":
            raise ValueError("unsigned")
    monkeypatch.setattr(pp.control_plane, "verify_dataset", verify_dataset)
    monkeypatch.setattr(pp.control_plane, "verify_run", verify_run)
    inventory = pp.BoundedProposalProvider()._research_inventory()
    assert inventory["datasets"] == ["good@1"]
    assert inventory["dataset_descriptions"] == {"good@1": "synthetic"}
    assert inventory["baselines"] == ["base-a"]

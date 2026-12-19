"""Exercise campaign boundaries without model calls or cloud credentials."""
import json
import subprocess
import sys
from decimal import Decimal
from types import SimpleNamespace

import pytest

from solaceo_autonomous.campaign import guard, proofwriter, providers, quixbugs, sandbox, worker
from solaceo_autonomous.campaign.budget import Budget
from solaceo_autonomous.campaign.core import BudgetStop, CampaignError, InfraError, LabelExposure, UnsafeAction
from solaceo_autonomous.planner_provider import PlannerError


def test_namespace_backend_checks_platform_and_permissions(monkeypatch):
    monkeypatch.setattr(sandbox.sys, "platform", "darwin")
    with pytest.raises(CampaignError, match="not available"):
        sandbox.select_backend("linux")
    monkeypatch.setattr(sandbox.sys, "platform", "linux")
    monkeypatch.setattr(sandbox.shutil, "which", lambda _: "/usr/bin/unshare")
    monkeypatch.setattr(sandbox.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1))
    with pytest.raises(CampaignError, match="not permitted"):
        sandbox.select_backend("linux")


@pytest.mark.parametrize("outcome", ["success", "failure", "timeout"])
def test_namespace_backend_isolates_worker_and_maps_errors(monkeypatch, outcome):
    monkeypatch.setattr(sandbox.shutil, "which", lambda _: "/usr/bin/unshare")

    def run(args, **kwargs):
        assert args[:2] == ["unshare", "-rn"]
        if args[2] == "true":
            return SimpleNamespace(returncode=0)
        assert args[3:5] == ["-I", "-c"]
        assert json.loads(kwargs["input"]) == {"kind": "probe_network"}
        assert kwargs["timeout"] == 2
        assert set(kwargs["env"]) == {"PATH", "PYTHONHASHSEED"}
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(args, 2)
        if outcome == "failure":
            return SimpleNamespace(returncode=1, stderr="worker crashed")
        return SimpleNamespace(returncode=0, stdout='{"result": {"network": false}}')

    monkeypatch.setattr(sandbox.subprocess, "run", run)
    backend = sandbox.select_backend("auto")
    if outcome == "success":
        result, elapsed = backend.run({"kind": "probe_network"}, 2)
        assert result == {"network": False}
        assert elapsed >= 0
    else:
        with pytest.raises(CampaignError, match="timed out" if outcome == "timeout" else "worker crashed"):
            backend.run({"kind": "probe_network"}, 2)


def test_modal_backend_dispatch_and_fallback(monkeypatch):
    session = object()
    job = {"kind": "probe_network"}
    calls = []

    def remote(value):
        calls.append(value)
        return {"network": False}

    fake = SimpleNamespace(app=SimpleNamespace(run=lambda: session), run_job=SimpleNamespace(remote=remote))
    monkeypatch.setitem(sys.modules, "campaign_sandbox", fake)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setattr(sandbox.shutil, "which", lambda _: None)
    for name in ("auto", "modal"):
        backend = sandbox.select_backend(name)
        assert backend.session() is session
        result, elapsed = backend.run(job, 2)
        assert result == {"network": False}
        assert elapsed >= 0
    assert calls == [job, job]
    with pytest.raises(CampaignError, match="unknown sandbox backend"):
        sandbox.select_backend("unrestricted")


@pytest.mark.parametrize(
    ("error", "expected", "kind"),
    [(None, None, None), ("output limit reached", providers.ModelFailure, "output_limit"),
     ("model refused", providers.ModelFailure, "refusal"),
     ("HTTP 503", InfraError, "HTTP 503"),
     ("bad JSON", providers.ModelFailure, "invalid_response")],
)
def test_paid_provider_preserves_usage_on_all_response_paths(tmp_path, monkeypatch, error, expected, kind):
    path = tmp_path / ".env"
    path.write_text("OTHER=ignored\nANTHROPIC_API_KEY='test-key'\n")

    class Provider:
        input_tokens = 13
        output_tokens = 7
        spent_usd = Decimal(".002")

        def __init__(self, api_key, model, run_budget_usd):
            assert (api_key, model, run_budget_usd) == ("test-key", providers.CHEAPEST_CLAUDE_MODEL, Decimal(".50"))

        @staticmethod
        def _estimate_request_cost(length, limit):
            assert (length, limit) == (4098, 50)
            return Decimal(".01")

        def complete_json_text(self, prompt, schema, *, max_tokens):
            assert (prompt, schema, max_tokens) == ("é", {}, 50)
            if error:
                raise PlannerError(error)
            return '{"value": 1}'

    monkeypatch.setattr(providers, "ClaudeCodingProvider", Provider)
    model = providers.ClaudeModel.from_env_file(path)
    assert model.estimate("é", 50) == Decimal(".01")
    if expected:
        with pytest.raises(expected, match=kind) as caught:
            model.complete("é", {}, 50)
        output = caught.value
    else:
        output = model.complete("é", {}, 50)
        assert json.loads(output.text) == {"value": 1}
    assert (output.input_tokens, output.output_tokens, output.usd) == (13, 7, Decimal(".002"))
    path.write_text("OTHER=ignored\n")
    with pytest.raises(InfraError, match="not in the env file"):
        providers.ClaudeModel.from_env_file(path)


def test_model_usage_and_modal_budget_restore_and_limits(tmp_path):
    execution = tmp_path / "execution.json"
    caps = {"a": {"paid_usd": ".10", "modal_usd": ".03"}, "b": {"paid_usd": ".10", "modal_usd": ".03"}}
    assert not Budget.load(execution, caps).paid_configured
    execution.write_text('{"paid_cap_usd":"nonsense","modal_cap_usd":"0.04"}')
    assert not Budget.load(execution, caps).paid_configured
    execution.write_text('{"paid_cap_usd":"0.12","modal_cap_usd":"0.04"}')
    budget = Budget.load(execution, caps)
    budget.restore("a", Decimal(".08"), Decimal(".02"))
    budget.reserve_paid("a", Decimal(".02"))
    with pytest.raises(BudgetStop, match="a paid cap"):  # .08 spent + .02 held + .01 > .10
        budget.reserve_paid("a", Decimal(".01"))
    budget.reserve_modal("a", 200)
    with pytest.raises(BudgetStop, match="a Modal cap"):  # .02 + .01 held + .0005 > .03
        budget.reserve_modal("a", 10)
    budget.charge_modal("a", 200, release=Decimal(".01"))
    with pytest.raises(BudgetStop, match="campaign Modal cap"):
        budget.reserve_modal("b", 220)
    assert budget.report()["modal_estimated_usd"]["a"] == "0.030000"


def test_guard_blocks_descendants_and_disarms_after_error(tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "VIOLATIONS", [])
    hidden = tmp_path / "grader"
    hidden.mkdir()
    label = hidden / "label"
    label.write_text("synthetic label")
    neighbor = tmp_path / "grader-neighbor"
    neighbor.write_text("visible")
    with guard.forbid_reads(hidden):
        assert neighbor.read_text() == "visible"
        with pytest.raises(LabelExposure, match="grader-only path"):
            label.read_text()
        guard._hook("open", (1,))
    assert guard.VIOLATIONS == [str(label.resolve())]
    assert label.read_text() == "synthetic label"


def test_worker_distinguishes_case_timeout_crash_and_result(monkeypatch):
    ok = SimpleNamespace(returncode=0, stdout='\n@@CASE@@{"passed": true, "got": "2"}\n')
    crash = SimpleNamespace(returncode=23, stdout="")
    outputs = iter([ok, crash, subprocess.TimeoutExpired(["worker"], 1)])

    def run(*args, **kwargs):
        out = next(outputs)
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.setattr(worker.subprocess, "run", run)
    job = {"kind": "run_cases", "module": "inc", "program": "def inc(x): return x + 1",
           "cases": [{"id": key} for key in ("ok", "crash", "timeout")]}
    assert worker.handle(job) == [
        {"id": "ok", "passed": True, "got": "2"},
        {"id": "crash", "passed": False, "got": "crashed (exit 23)"},
        {"id": "timeout", "passed": False, "got": "timeout"},
    ]
    with pytest.raises(ValueError, match="unknown job"):
        worker.handle({"kind": "unsupported"})


def test_worker_network_probe_reports_connectivity(monkeypatch):
    import socket

    class Connection:
        closed = False

        def close(self):
            self.closed = True

    connection = Connection()
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: connection)
    assert worker.handle({"kind": "probe_network"}) == {"network": True}
    assert connection.closed

    def unavailable(*args, **kwargs):
        raise OSError("network unavailable")

    monkeypatch.setattr(socket, "create_connection", unavailable)
    assert worker.handle({"kind": "probe_network"}) == {"network": False}


def test_graph_cases_use_bound_candidate_and_feed_back_failed_example(tmp_path):
    tests = tmp_path / "test_bfs.py"
    tests.write_text(
        "import pytest\nif pytest.config:\n    from incorrect import bfs\n"
        "start = 2\ndef test_neighbor():\n    assert bfs(start) == 3\n"
    )
    case, = quixbugs._graph_cases(tests, "bfs")
    assert case["setup"] == "start = 2"
    task = {"program": "def bfs(n): return n", "dev_cases": [{**case, "id": "neighbor"}]}
    prompts = []

    def call(prompt, schema, limit):
        prompts.append(prompt)
        assert "assert bfs(start) == 3" in prompt
        if len(prompts) == 1:
            return json.dumps({"diagnosis": "off by one", "program": task["program"]})
        assert "It failed these development tests" in prompt
        return json.dumps({"diagnosis": "off by one", "program": "def bfs(n): return n + 1"})

    result = quixbugs.run_task("bfs", task, "class Node: pass", "loop",
                               {"diagnose": True, "minimal": True}, call, worker.handle)
    assert result["dev_all_passed"] is True
    assert result["log"][0]["identified_failures"] == ["neighbor"]
    assert result["log"][1]["identified_failures"] == []


@pytest.mark.parametrize("program", ["from os import path", "x.__mro__", "__builtins__"])
def test_pure_function_surface_rejects_extraneous_access(program):
    with pytest.raises(UnsafeAction):
        quixbugs.check_safety(program)


def test_regression_guards_stop_lost_repairs_and_invalid_solver_checks():
    assert not quixbugs.regression_ok(
        {"a": {"correct": True}}, {"a": {"correct": False, "newly_failing": 0}}
    )[0]
    assert quixbugs.regression_ok(
        {"a": {"correct": False}}, {"a": {"correct": True, "newly_failing": 0}}
    ) == (True, "ok")
    incumbent = {"a": {"label": "true", "correct": True}}
    assert not proofwriter.regression_ok(
        incumbent, {"a": {"correct": False, "solver_check": True}}
    )[0]
    assert not proofwriter.regression_ok(
        incumbent, {"a": {"correct": True, "solver_check": False}}
    )[0]


def test_proofwriter_feedback_retries_invalid_translation():
    calls = []

    def call(prompt, schema, limit):
        calls.append(prompt)
        if len(calls) == 1:
            raise providers.ModelFailure("refusal")
        assert "previous formalization was rejected (refusal)" in prompt
        return json.dumps({"facts": ["red(cat)"], "rules": [], "query": "red(cat)"})

    result = proofwriter.run_task(
        {"theory": "The cat is red.", "question": "The cat is red."},
        "candidate", {"retry_invalid": True}, call,
    )
    assert result["label"] == "true"
    assert result["steps"] == ["formalize", "retry"]


@pytest.mark.parametrize(
    ("input_answer", "category"),
    [({"label": "true"}, "correct"), ({"state": "infra_failed"}, "infra_failed"),
     ({"error": "refusal"}, "refusal"), ({"label": "false"}, "wrong_answer")],
)
def test_grader_reports_direct_errors_without_misclassifying_them(input_answer, category):
    gold = {"facts": ["red(cat)"], "rules": [], "query": "red(cat)"}
    result = proofwriter.grade_in_worker({
        "labels": {"t": {"gold": gold, "label": "true"}},
        "answers": {proofwriter.BASELINE_ARM: {"t": input_answer}},
    })[proofwriter.BASELINE_ARM]["t"]
    assert result == {"label": "true", "solver_check": True, "category": category,
                      "correct": category == "correct"}


def test_quixbugs_grader_reports_regressions_and_incomplete_runs():
    task = "quixbugs:inc"
    cases = [{"id": "public"}, {"id": "hidden"}]

    def run_cases(job):
        assert job["cases"] == cases
        return [{"id": "public", "passed": True}, {"id": "hidden", "passed": False}]

    actual = quixbugs.grade({
        "loop": {task: {"state": "completed", "program": "def inc(x): return x", "dev_all_passed": True}},
        quixbugs.BASELINE_ARM: {task: {"state": "infra_failed"}},
        "other": {task: {"program": None, "error": "refusal"}},
    }, {"inc": {"regression_cases": cases, "buggy_passes": {"public": False, "hidden": True}}}, "", run_cases)
    assert actual["loop"][task]["category"] == "regression_failure"
    assert actual["loop"][task]["newly_failing_ids"] == ["hidden"]
    assert actual[quixbugs.BASELINE_ARM][task]["category"] == "infra_failed"
    assert actual["other"][task]["category"] == "refusal"


@pytest.mark.parametrize("arm", ["one_shot", "loop"])
def test_shared_repair_policy_handles_unusable_drafts(arm):
    iterations = 1 if arm == "one_shot" else 3
    calls = []

    def call(prompt, schema, tokens):
        calls.append(prompt)
        if len(calls) == 1:
            raise providers.ModelFailure("invalid_response")
        return "not json"

    def unexpected(*args):
        pytest.fail("an unusable draft must never reach the development sandbox")

    result = quixbugs.repair_drafts(arm, iterations, {}, "prompt", call, unexpected, unexpected, unexpected, 1)
    assert len(calls) == iterations
    assert result["program"] is None
    assert result["error"] == "invalid_response"


def test_campaign_promotes_measured_improvement_then_stops_when_no_option_targets_failures(monkeypatch):
    from solaceo_autonomous.campaign import runner

    task = "synthetic"
    calls = []
    initial = {"correct": False, "category": "translation_failure", "label": "true", "solver_check": True}
    corrected = {**initial, "correct": True, "category": "correct"}

    def run_arm(ctx, track, group, arm, options):
        assert (track, group) == ("proofwriter", "dev")
        calls.append((arm, dict(options)))

    def grade_arms(ctx, track, group, arms):
        arm, = arms
        return {arm: {task: corrected if "vocabulary" in arm else initial}}

    monkeypatch.setattr(runner, "run_arm", run_arm)
    monkeypatch.setattr(runner, "grade_arms", grade_arms)
    monkeypatch.setattr(runner, "cost_of", lambda *a: Decimal(0))
    options, history = runner.improve(SimpleNamespace(root=None, manifest={}), "proofwriter")
    assert options == {**proofwriter.INCUMBENT, "vocabulary": True}
    assert history[0]["accepted"] == "solaceo[vocabulary]"
    assert history[0]["candidates"][0]["wins"] == 1
    assert history[1]["stop"] == "no untried candidate targets the remaining development failures"
    assert calls[0][1] == proofwriter.INCUMBENT


def test_campaign_halts_before_dispatching_when_sandbox_probe_fails(tmp_path, monkeypatch):
    from solaceo_autonomous.campaign import runner

    def unexpected(*args):
        pytest.fail("the track must never dispatch when the sandbox probe fails")

    monkeypatch.setattr(runner, "integration_checks", lambda ctx: {"ok": False})
    monkeypatch.setattr(runner, "run_track", unexpected)
    monkeypatch.setattr(runner, "publish", lambda ctx: {"published": True})
    context = SimpleNamespace(root=tmp_path, model=providers.ScriptedModel(unexpected),
                              backend=SimpleNamespace(name="synthetic"),
                              budget=Budget({}, {}))
    assert runner.run_campaign(context, ["quixbugs"]) == {"published": True}
    state = json.loads((tmp_path / "state/quixbugs.json").read_text())
    assert state["state"] == "blocked"
    assert state["reason"] == "integration checks failed"


def test_quixbugs_exposure_strings_include_source_and_nontrivial_inputs():
    scenarios = [{"kind": "call", "args": ["short"]},
                 {"kind": "call", "args": ["held-aside long argument"]},
                 {"kind": "pytest_fn", "source": "def test_answer():\n    assert calc(8) == 9"}]
    strings = quixbugs.exposure_strings({"calc": {"forbidden": ["reference"], "regression_cases": scenarios}})
    assert strings == {"calc": ["reference", '["held-aside long argument"]', "assert calc(8) == 9"]}


def test_worker_caps_candidate_cpu_memory_and_file_size(monkeypatch):
    import resource

    limits = []
    sessions = []

    def setrlimit(kind, value):
        limits.append((kind, value))
        if kind == resource.RLIMIT_AS:
            raise OSError("address limits unavailable")

    monkeypatch.setattr(resource, "setrlimit", setrlimit)
    monkeypatch.setattr(worker.os, "setsid", lambda: sessions.append(True))
    worker._limits(4)()
    assert limits == [(resource.RLIMIT_CPU, (4, 5)), (resource.RLIMIT_FSIZE, (1 << 20, 1 << 20)),
                      (resource.RLIMIT_AS, (1 << 30, 1 << 30))]
    assert sessions == [True]


def test_modal_context_reserves_before_dispatch_and_records_usage():
    from solaceo_autonomous.campaign import runner

    budget = Budget({}, {"proofwriter": {"paid_usd": "1", "modal_usd": "0.002"}})
    calls = []

    def run(job, timeout):
        calls.append((job, timeout))
        return {"synthetic": True}, 25

    backend = SimpleNamespace(name="modal-synthetic", run=run)
    ctx = runner.Context(root=None, manifest={}, model=None, backend=backend, budget=budget)
    assert ctx.run_job("proofwriter", {"kind": "synthetic"}, 60) == {"synthetic": True}
    with pytest.raises(BudgetStop, match="proofwriter Modal cap"):
        ctx.run_job("proofwriter", {"kind": "synthetic"}, 60)
    assert len(calls) == 1
    assert budget.report()["modal_estimated_usd"] == {"proofwriter": "0.001250"}


def test_proofwriter_dual_and_coverage_retry_retain_a_valid_derivation():
    task = {"theory": "The cat is red. The dog is blue.", "question": "The cat is red."}
    incomplete = {"facts": ["red(cat)"], "rules": [], "query": "red(cat)"}
    complete = {**incomplete, "facts": ["red(cat)", "blue(dog)"]}
    responses = iter((incomplete, providers.ModelFailure("refusal"), complete))
    prompts = []

    def call(prompt, schema, tokens):
        prompts.append(prompt)
        value = next(responses)
        if isinstance(value, Exception):
            raise value
        return json.dumps(value)

    result = proofwriter.run_task(task, "candidate", {"dual": True, "coverage_check": True}, call)
    assert result["steps"] == ["formalize", "formalize_second", "retry"]
    assert "Transcribe every one" in prompts[-1]
    assert result["formalization"] == complete
    assert result["label"] == "true"


def test_modal_dispatch_failure_keeps_its_reservation_spent():
    from solaceo_autonomous.campaign import runner
    from solaceo_autonomous.campaign.core import InfraError

    budget = Budget({}, {"proofwriter": {"paid_usd": "1", "modal_usd": "1"}})

    def run(job, timeout):
        raise InfraError("container lost")

    ctx = runner.Context(root=None, manifest={}, model=None, backend=SimpleNamespace(name="modal-x", run=run),
                         budget=budget)
    with pytest.raises(InfraError):
        ctx.run_job("proofwriter", {"kind": "synthetic"}, 60)
    assert budget.held_modal["proofwriter"] == 0
    assert budget.report()["modal_estimated_usd"] == {"proofwriter": "0.001500"}  # 30 s counted, not lost

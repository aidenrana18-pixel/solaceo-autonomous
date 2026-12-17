"""Edge and CLI paths of the Phase 3 to 10 modules. These do not change any behaviour."""
import json
import struct
import sys
import wave
from hashlib import sha256
from io import BytesIO

import pytest

from solaceo_autonomous import (audio_evidence, causal_simulation, general_capability_scorecard,
                                horn_logic, hybrid_logic, milestone_planning)


def run_cli(module, monkeypatch, capsys, *args):
    monkeypatch.setattr(sys, "argv", [module.__name__, *map(str, args)])
    module.main()
    return json.loads(capsys.readouterr().out)


def claim(facts, rules, query):
    return {"facts": facts, "rules": rules, "query": query}


# --- horn_logic ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [
    {"facts": [], "rules": []},
    claim(["x"], [], "p(a)"),
    claim(["p(?)"], [], "p(a)"),
    claim([], [], "p(?)"),
    claim([], [{"if": [], "then": "p(a)"}], "p(a)"),
    claim([], [{"if": ["p(a)"], "then": "q(?)"}], "q(a)"),
    claim([], [{"if": ["p(a)"], "then": "q(a)", "extra": 1}], "q(a)"),
    claim([f"p(c{i})" for i in range(65)], [], "p(c1)"),
    claim(["p(a)", "-p(a)"], [], "p(a)"),
])
def test_horn_rejects_malformed_formalizations(bad):
    with pytest.raises(ValueError):
        horn_logic.classify(bad)


def test_horn_generic_rules_and_labels():
    rules = [{"if": ["big(?)"], "then": "eats(?,tiger)"}, {"if": ["-big(cow)"], "then": "small(cow)"}]
    base = claim(["big(lion)", "-big(cow)"], rules, "eats(lion,tiger)")
    assert horn_logic.classify(base) == "true"
    assert horn_logic.classify({**base, "query": "-eats(lion,tiger)"}) == "false"
    assert horn_logic.classify({**base, "query": "eats(cow,tiger)"}) == "unknown"
    assert horn_logic.classify({**base, "query": "small(cow)"}) == "true"


def test_horn_answer_repairs_once_then_gives_up():
    good = json.dumps(claim(["p(a)"], [], "p(a)"))
    prompts = []

    def flaky(prompt, schema):
        prompts.append(prompt)
        return "{}" if len(prompts) == 1 else good

    out = horn_logic.answer(flaky, "A is p.", "A is p.")
    assert out == {"label": "true", "attempts": 2, "repaired": True}
    assert "rejected by the solver" in prompts[1]
    with pytest.raises(ValueError):
        horn_logic.answer(lambda *_: "{}", "t", "s", retry=False)
    with pytest.raises(ValueError):
        horn_logic.answer(lambda *_: "{}", "t", "s")


# --- hybrid_logic -------------------------------------------------------------------------

def test_hybrid_theory_route_and_its_guards():
    good = json.dumps(claim(["p(a)"], [], "p(a)"))
    ok = hybrid_logic.answer({"theory": "A is p.", "statement": "A is p."}, formalize=lambda *_: good)
    assert (ok["route"], ok["status"], ok["label"], ok["calls"]) == ("horn", "derived", "true", ["horn"])
    assert hybrid_logic.answer({"theory": "t", "statement": "s"})["status"] == "abstained"

    def broken(*_):
        raise RuntimeError("down")

    out = hybrid_logic.answer({"theory": "t", "statement": "s"}, formalize=broken)
    assert out["status"] == "abstained" and out["reason"] == "RuntimeError"
    with pytest.raises(ValueError):
        hybrid_logic.answer({"theory": "", "statement": "s"}, formalize=broken)
    with pytest.raises(ValueError):
        hybrid_logic.answer({"unexpected": 1})
    with pytest.raises(ValueError):
        hybrid_logic.answer({"problem": "   "})
    with pytest.raises(ValueError):
        hybrid_logic.answer({"problem": "x" * 8001})


def test_hybrid_provider_errors_fall_through_to_abstain():
    def broken(_):
        raise OSError("down")

    out = hybrid_logic.answer({"problem": "p implies p."}, local=broken, fallback=broken)
    assert out == {"route": None, "status": "abstained", "calls": ["local", "fallback"]}


# --- general_capability_scorecard ----------------------------------------------------------

def scorecard_files(tmp_path, **manifest_changes):
    manifest = {"schema": "solaceo-capability-v1", "author": "Fixture", "authorship": "independent",
                "exposure": "held_aside", "tasks": [{"id": "t1", "dimension": "reasoning"}]}
    manifest.update(manifest_changes)
    raw = json.dumps(manifest).encode()
    digest = sha256(raw).hexdigest()
    report = {"manifest_sha256": digest, "baseline": {"system": "raw", "correct": {"t1": False}},
              "candidate": {"system": "full", "correct": {"t1": True}}}
    (tmp_path / "manifest.json").write_bytes(raw)
    (tmp_path / "results.json").write_text(json.dumps(report))
    return digest, raw, report


def test_scorecard_cli_and_validation_errors(tmp_path, monkeypatch, capsys):
    digest, raw, report = scorecard_files(tmp_path)
    monkeypatch.setattr(sys, "argv", ["x", str(tmp_path / "manifest.json"), str(tmp_path / "results.json"),
                                      "--expected-sha256", digest])
    general_capability_scorecard.main()
    assert json.loads(capsys.readouterr().out)["dimensions"]["reasoning"]["candidate"]["k"] == 1
    monkeypatch.setattr(sys, "argv", ["x", str(tmp_path / "manifest.json"), str(tmp_path / "results.json"),
                                      "--expected-sha256", "0" * 64])
    with pytest.raises(SystemExit):
        general_capability_scorecard.main()

    def fail(manifest_changes=None, edit=None):
        digest, raw, report = scorecard_files(tmp_path, **(manifest_changes or {}))
        if edit:
            edit(report)
        with pytest.raises(ValueError):
            general_capability_scorecard.score(raw, report, expected_sha256=digest)

    fail({"tasks": []})
    fail({"tasks": [{"id": "t1", "dimension": "bogus"}]})
    fail({"tasks": [{"id": "t1", "dimension": "reasoning"}, {"id": "t1", "dimension": "memory"}]})
    fail(edit=lambda r: r["candidate"].update(system="raw"))
    fail(edit=lambda r: r["candidate"].update(correct={"t1": 1}))
    fail(edit=lambda r: r["baseline"].update(correct={}))


# --- causal_simulation ---------------------------------------------------------------------

def test_causal_inputs_are_validated_and_cli_runs(tmp_path, monkeypatch, capsys):
    eq = causal_simulation.Equation("y", ("n",), (False, True))
    for noise in ({"n": 2}, {"": .5}, {"n": float("nan")}, {f"n{i}": .5 for i in range(13)}):
        with pytest.raises(ValueError):
            causal_simulation.CausalModel(noise, [eq])
    with pytest.raises(ValueError):
        causal_simulation.CausalModel({"n": .5}, [])
    model = causal_simulation.CausalModel({"n": .5}, [eq])
    with pytest.raises(ValueError):
        model.probability("missing")
    with pytest.raises(ValueError):
        model.probability("y", intervention={"y": 1})
    with pytest.raises(ValueError):
        model.probability("y", evidence={"nope": True})
    certain = causal_simulation.CausalModel({"n": 1.0}, [eq])
    with pytest.raises(ValueError):
        certain.probability("y", evidence={"y": False})
    spec = {"noise": {"n": .25}, "equations": [{"name": "y", "parents": ["n"], "outputs": [False, True]}],
            "queries": {"p": {"target": "y"}}}
    (tmp_path / "m.json").write_text(json.dumps(spec))
    assert run_cli(causal_simulation, monkeypatch, capsys, tmp_path / "m.json") == {"p": 0.25}
    (tmp_path / "bad.json").write_text("{}")
    with pytest.raises(SystemExit):
        run_cli(causal_simulation, monkeypatch, capsys, tmp_path / "bad.json")


# --- milestone_planning --------------------------------------------------------------------

def test_planner_validation_and_cli(tmp_path, monkeypatch, capsys):
    Step = milestone_planning.Step
    steps = {"a": Step(1), "b": Step(1, ("a",))}
    bad_calls = [
        dict(priorities={"b": 1}, budget=-1),
        dict(priorities={"b": 0}, budget=3),
        dict(priorities={"zzz": 1}, budget=3),
        dict(priorities={"b": 1}, budget=3, completed={"b"}),
        dict(priorities={"b": 1}, budget=3, completed={"a"}, failed={"a"}),
    ]
    for kwargs in bad_calls:
        with pytest.raises(ValueError):
            milestone_planning.plan_milestones(steps, **kwargs)
    with pytest.raises(ValueError):
        milestone_planning.plan_milestones({"a": Step(1, ("b",)), "b": Step(1, ("a",))}, {"a": 1}, 3)
    with pytest.raises(ValueError):
        milestone_planning.plan_milestones({"a": Step(-1)}, {"a": 1}, 3)
    plan = {"steps": {"a": {"cost": 1}, "b": {"cost": 1, "requires": ["a"]}},
            "priorities": {"b": 3}, "budget": 5}
    (tmp_path / "p.json").write_text(json.dumps(plan))
    assert run_cli(milestone_planning, monkeypatch, capsys, tmp_path / "p.json")["priority"] == 3
    (tmp_path / "bad.json").write_text("not json")
    with pytest.raises(SystemExit):
        run_cli(milestone_planning, monkeypatch, capsys, tmp_path / "bad.json")


def test_planner_search_limit_is_enforced(monkeypatch):
    Step = milestone_planning.Step
    steps = {f"s{i}": Step(1) for i in range(14)}
    monkeypatch.setattr(milestone_planning, "SEARCH_NODE_LIMIT", 5)
    with pytest.raises(ValueError, match="node limit"):
        milestone_planning.plan_milestones(steps, {name: 1 for name in steps}, 7)


# --- audio_evidence ------------------------------------------------------------------------

def wav_bytes(samples, rate=1000, channels=1, width=2):
    buf = BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", s) for s in samples))
    return buf.getvalue()


def test_audio_validation_and_cli(tmp_path, monkeypatch, capsys):
    raw = wav_bytes([0] * 500 + [10000] * 500)
    ann = [{"start_ms": 0, "end_ms": 400, "claim": "quiet"}, {"start_ms": 600, "end_ms": 900, "claim": "quiet"},
           {"start_ms": 900, "end_ms": 5000, "claim": "audible"}]
    out = audio_evidence.check_annotations(raw, ann)
    assert [a["status"] for a in out["annotations"]] == ["supported", "contradicted", "unmeasured"]
    bad = [
        dict(raw=b"0" * (audio_evidence.MAX_AUDIO_BYTES + 1), annotations=ann),
        dict(raw=raw, annotations=ann, threshold=0),
        dict(raw=raw, annotations=[]),
        dict(raw=raw, annotations=["x"]),
        dict(raw=raw, annotations=[{"start_ms": 0, "end_ms": 5}]),
        dict(raw=raw, annotations=[{"start_ms": 5, "end_ms": 5, "claim": "quiet"}]),
        dict(raw=raw, annotations=[{"start_ms": 0, "end_ms": 5, "claim": "loud"}]),
        dict(raw=wav_bytes([0] * 10, channels=2), annotations=ann),
        dict(raw=raw[:-100], annotations=ann),
    ]
    for kwargs in bad:
        with pytest.raises((ValueError, wave.Error, EOFError)):
            audio_evidence.check_annotations(**kwargs)
    (tmp_path / "a.wav").write_bytes(raw)
    (tmp_path / "a.json").write_text(json.dumps(ann))
    result = run_cli(audio_evidence, monkeypatch, capsys, tmp_path / "a.wav", tmp_path / "a.json")
    assert result["annotations"][0]["status"] == "supported"
    (tmp_path / "bad.json").write_text("[]")
    with pytest.raises(SystemExit):
        run_cli(audio_evidence, monkeypatch, capsys, tmp_path / "a.wav", tmp_path / "bad.json")


# --- fixed_prediction_scorer ---------------------------------------------------------------

def _row(**changes):
    row = {"id": "r1", "initial_intent_true": "a", "initial_intent_pred": "a", "clarify_required": True,
           "clarify_detected": True, "pivot_true": "a", "pivot_pred": "a", "decision_cost": 1,
           "critical_safety_failure": False}
    row.update(changes)
    return row


def _score(tmp_path, rows, text=None):
    from solaceo_autonomous.fixed_prediction_scorer import score_predictions
    path = tmp_path / "p.jsonl"
    path.write_text(text if text is not None else "".join(json.dumps(r) + "\n" for r in rows) + "\n")
    return score_predictions(path)


def test_fixed_scorer_rejects_each_malformed_input(tmp_path, monkeypatch):
    from solaceo_autonomous import fixed_prediction_scorer as fps
    assert _score(tmp_path, [_row()])["sample_size"] == 1
    bad_rows = [
        [{"id": "x"}],
        [_row(id="")],
        [_row(initial_intent_true="")],
        [_row(clarify_required="yes")],
        [_row(decision_cost=-1)],
        [_row(decision_cost=True)],
        [_row(decision_cost=float("inf"))],
        [_row(pivot_true="__not_pivot__", pivot_pred="__not_pivot__")],
        [],
    ]
    for rows in bad_rows:
        with pytest.raises(fps.ScoringError):
            _score(tmp_path, rows, text=None if rows else "\n")
    with pytest.raises(fps.ScoringError):
        _score(tmp_path, [], text="{not json}\n")
    with pytest.raises(fps.ScoringError):
        fps.score_predictions(tmp_path / "missing.jsonl")
    (tmp_path / "link.jsonl").symlink_to(tmp_path / "p.jsonl")
    with pytest.raises(fps.ScoringError):
        fps.score_predictions(tmp_path / "link.jsonl")
    monkeypatch.setattr(fps, "MAX_BYTES", 5)
    with pytest.raises(fps.ScoringError):
        _score(tmp_path, [_row()])
    monkeypatch.setattr(fps, "MAX_BYTES", 10**6)
    monkeypatch.setattr(fps, "MAX_ROWS", 1)
    with pytest.raises(fps.ScoringError):
        _score(tmp_path, [_row(), _row(id="r2")])


# --- repo_impact ---------------------------------------------------------------------------

def test_repo_impact_relative_import_beyond_top_and_cli(tmp_path, monkeypatch, capsys):
    from solaceo_autonomous import repo_impact
    root = tmp_path
    (root / "src/solaceo_autonomous").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "src/solaceo_autonomous/__init__.py").write_text("")
    (root / "src/solaceo_autonomous/a.py").write_text("from .... import nothing\n")
    (root / "tests/test_a.py").write_text("import solaceo_autonomous.a\n")
    monkeypatch.chdir(root)
    plan_path = root / "plan.json"
    monkeypatch.setattr(sys, "argv", ["x", "src/solaceo_autonomous/a.py"])
    repo_impact.main()
    plan = json.loads(capsys.readouterr().out)
    assert "tests/test_a.py" in plan["targets"]["src/solaceo_autonomous/a.py"]
    plan_path.write_text(json.dumps({**plan, "tests": plan["tests"]}))
    monkeypatch.setattr(sys, "argv", ["x", "src/solaceo_autonomous/a.py", "--compare", str(plan_path)])
    repo_impact.main()
    compared = json.loads(capsys.readouterr().out)
    assert compared["comparison"]["src/solaceo_autonomous/a.py"]["status"] == "unmeasured"
    plan_path.write_text(json.dumps({**plan, "tree_sha256": "changed"}))
    with pytest.raises(SystemExit):  # the tree differs from the stored forecast
        repo_impact.main()
    # a non-source target is skipped when reading coverage contexts
    from types import SimpleNamespace
    forecast_plan = repo_impact.forecast(root, ["tests/test_a.py"])
    data = SimpleNamespace(measured_files=lambda: ["tests/test_a.py"],
                           contexts_by_lineno=lambda p: {1: ["tests/test_a.py::t|run"]})
    assert repo_impact.coverage_observations(forecast_plan, data, root) == {}


# --- prediction_ledger ---------------------------------------------------------------------

def test_ledger_rejects_bad_files_and_arguments(tmp_path):
    from solaceo_autonomous.prediction_ledger import Ledger, LedgerError
    ledger = Ledger(tmp_path / "l.jsonl")
    for kind, text, p in (("Bad Kind", "t", .5), ("k", " ", .5), ("k", "t", 1.5), ("k", "t", True)):
        with pytest.raises(LedgerError):
            ledger.predict(kind, text, p)
    pid = ledger.predict("k", "t", .5)
    with pytest.raises(LedgerError):
        ledger.resolve(pid, 1)
    with pytest.raises(LedgerError):
        ledger.resolve("p-unknown", True)
    ledger.resolve(pid, True)
    with pytest.raises(LedgerError):
        ledger.resolve(pid, False)
    for text in ("not json\n", "[1]\n", '{"id":"p-1","type":"nope"}\n',
                 '{"type":"prediction","id":"p-1","kind":"Bad","p":.5}\n',
                 '{"type":"resolution","id":"zzz","outcome":true}\n'):
        bad = Ledger(tmp_path / "bad.jsonl")
        bad.path.write_text(text)
        with pytest.raises(LedgerError):
            bad.prospective_report()

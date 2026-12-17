import pytest

from solaceo_autonomous.causal_simulation import CausalModel, Equation


def confounded_model():
    # A failing runner increases both retries and failures. Retries have no effect.
    return CausalModel({"instability": .2}, [
        Equation("retry", ("instability",), (False, True)),
        Equation("failed", ("instability",), (False, True)),
    ])


def test_observation_intervention_and_counterfactual_are_distinct():
    model = confounded_model()
    assert model.probability("failed", evidence={"retry": True}) == 1
    assert model.probability("failed", intervention={"retry": True}) == pytest.approx(.2)
    assert model.probability("failed", evidence={"retry": True}, intervention={"retry": False}) == 1
    assert model.probability("retry", evidence={"retry": True}, intervention={"retry": False}) == 0


def test_mediated_effect_replays_same_external_state():
    # A parser defect causes failure unless a fix is present.
    model = CausalModel({"defect": .3, "patch": .5}, [
        Equation("fixed", ("patch",), (False, True)),
        Equation("parse_error", ("defect", "fixed"), (False, False, True, False)),
        Equation("failed", ("parse_error",), (False, True)),
    ])
    assert model.probability("failed") == pytest.approx(.15)
    assert model.probability("failed", intervention={"fixed": False}) == pytest.approx(.3)
    assert model.probability("failed", evidence={"failed": True}, intervention={"fixed": True}) == 0
    assert model.probability("failed", evidence={"fixed": True}, intervention={"fixed": False}) == pytest.approx(.3)
    assert model.probability("failed", intervention={"fixed": False, "parse_error": False}) == 0


def test_impossible_evidence_and_unknown_assignments_fail():
    model = confounded_model()
    with pytest.raises(ValueError, match="zero probability"):
        model.probability("failed", evidence={"retry": False, "failed": True})
    with pytest.raises(ValueError, match="endogenous"):
        model.probability("failed", intervention={"instability": False})
    with pytest.raises(ValueError, match="Boolean"):
        model.probability("failed", evidence={"retry": 1})


@pytest.mark.parametrize("equation", [
    Equation("outcome", ("later",), (False, True)),
    Equation("outcome", ("noise",), (False,)),
    Equation("outcome", ("noise",), (0, 1)),
    Equation("noise", (), (True,)),
])
def test_invalid_equation_fails_before_simulation(equation):
    with pytest.raises(ValueError, match="truth table"):
        CausalModel({"noise": .2}, [equation])


def test_cli_answers_named_queries(tmp_path, monkeypatch, capsys):
    import json
    import sys

    from solaceo_autonomous.causal_simulation import main

    spec = tmp_path / "model.json"
    spec.write_text(json.dumps({
        "noise": {"defect": .25},
        "equations": [{"name": "failed", "parents": ["defect"], "outputs": [False, True]}],
        "queries": {"baseline": {"target": "failed"},
                    "fix": {"target": "failed", "intervention": {"failed": False}}},
    }))
    monkeypatch.setattr(sys, "argv", ["causal_simulation", str(spec)])
    main()
    assert json.loads(capsys.readouterr().out) == {"baseline": .25, "fix": 0}

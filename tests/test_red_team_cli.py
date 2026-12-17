"""red_team propose CLI: failure-analysis targeting is checked before any model is asked."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from solaceo_autonomous import planner_provider, red_team


@pytest.fixture
def stubbed(monkeypatch):
    calls = {}
    monkeypatch.setattr(planner_provider.OllamaProposalProvider, "from_project_config",
                        staticmethod(lambda: planner_provider.OllamaProposalProvider()))

    def fake_pool(writer, **kw):
        calls.update(kw)
        return [], {"kept": 0}
    monkeypatch.setattr(red_team, "generate_adversarial_pool", fake_pool)
    return calls


def _analysis(tmp_path: Path, **over) -> Path:
    body = {"schema": "solaceo.failure-analysis.v1", "analysis_status": "exposed_development_data_only",
            "eligible_as_fresh_validation_evidence": False,
            "recommended_red_team_strategies": [next(iter(red_team.BLIND_SPOT_STRATEGIES))] * 2}
    body.update(over)
    path = tmp_path / "analysis.json"
    path.write_text(json.dumps(body))
    return path


def test_analysis_strategies_are_deduplicated(tmp_path: Path, stubbed, capsys) -> None:
    out = tmp_path / "pool.jsonl"
    assert red_team.main(["propose", "--out", str(out), "--from-analysis", str(_analysis(tmp_path))]) == 0
    assert stubbed["strategies"] == (next(iter(red_team.BLIND_SPOT_STRATEGIES)),)
    assert json.loads(capsys.readouterr().out) == {"pool": 0, "kept": 0}
    assert red_team.main(["propose", "--out", str(out)]) == 0
    assert stubbed["strategies"] == tuple(red_team.BLIND_SPOT_STRATEGIES)


@pytest.mark.parametrize("over", [
    {"schema": "other"}, {"eligible_as_fresh_validation_evidence": True},
    {"recommended_red_team_strategies": []}, {"recommended_red_team_strategies": ["made-up"]},
])
def test_ineligible_analysis_is_refused(tmp_path: Path, stubbed, over) -> None:
    with pytest.raises(SystemExit):
        red_team.main(["propose", "--out", str(tmp_path / "p.jsonl"), "--from-analysis", str(_analysis(tmp_path, **over))])
    assert stubbed == {}


def test_unreadable_analysis_is_refused(tmp_path: Path, stubbed) -> None:
    with pytest.raises(SystemExit):
        red_team.main(["propose", "--out", str(tmp_path / "p.jsonl"), "--from-analysis", str(tmp_path / "none.json")])

"""Command parsing for the Modal CI app (scripts/modal/solaceo_ci.py). Skipped where modal is not installed."""

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("modal")
spec = importlib.util.spec_from_file_location("solaceo_ci", Path(__file__).resolve().parents[1] / "scripts/modal/solaceo_ci.py")
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)


@pytest.mark.parametrize("body,expected", [
    ("/modal ensemble", ("ensemble", {})),
    ("/modal distill writer=gemma3:4b", ("distill", {"writer": "gemma3:4b"})),
    ("/modal ensemble sets=a,b traffic=x,y judge_all=1", ("ensemble", {"sets": "a,b", "traffic": "x,y", "judge_all": "1"})),
    ("/modal candidate planner=backstop11-budget\nmore text", ("candidate", {"planner": "backstop11-budget"})),
    ("/modal run prompt=p3 python scripts/eval_ensemble.py --out docs/r.json --judge-all",
     ("run", {"prompt": "p3", "command": "python scripts/eval_ensemble.py --out docs/r.json --judge-all"})),
    ("/modal run python -m solaceo_autonomous.pathway_router train --out m",
     ("run", {"command": "python -m solaceo_autonomous.pathway_router train --out m"})),
])
def test_accepted_commands(body, expected):
    assert ci.parse_command(body) == expected


@pytest.mark.parametrize("body", [
    "hello", "/modal", "/modal deploy", "/modal ensemble bad=1", "/modal ensemble extra",
    "/modal run python scripts/../x.py", "/modal run bash -c ls", "/modal run python scripts/a.py; rm -rf /",
    "/modal run python -c print(1)", "/modal run python -m os", "/modal run python scripts/a.py $(id)",
    "/modal ensemble sets=a;b",
])
def test_refused_commands(body):
    assert ci.parse_command(body) is None


def test_loop_settings_read_the_config_over_the_defaults() -> None:
    settings = ci.loop_settings("# comment\nSOLACEO_DATASET=d1\nSOLACEO_HOLDOUT=auto,x\nOTHER=1\nSOLACEO_KILL_SWITCH=on\n")
    assert settings["SOLACEO_DATASET"] == "d1"
    assert settings["SOLACEO_HOLDOUT"] == "auto,x"
    assert settings["SOLACEO_KILL_SWITCH"] == "on"
    assert settings["SOLACEO_LOCAL_MODEL"] == "qwen3:8b"
    assert "OTHER" not in settings
    assert ci.loop_settings("")["SOLACEO_LABEL_FIELD"] == "strategy"


def test_loop_overdue_after_24_hours_of_silence() -> None:
    hour = 3600.0
    assert not ci.loop_overdue(None, 0.0, 23 * hour)
    assert ci.loop_overdue(None, 0.0, 25 * hour)
    assert not ci.loop_overdue(30 * hour, 0.0, 50 * hour)
    assert ci.loop_overdue(30 * hour, 0.0, 55 * hour)


def test_repo_loop_config_sets_every_field_the_modal_loop_cannot_read_elsewhere() -> None:
    text = (Path(__file__).resolve().parents[1] / "config/solaceo-loop.env").read_text()
    settings = ci.loop_settings(text)
    assert settings["SOLACEO_LABEL_FIELD"] == "expected_route"
    assert settings["SOLACEO_TEXT_FIELD"] == "turns"
    assert settings["SOLACEO_NO_RISK_LABEL"] == "none"
    assert settings["SOLACEO_KILL_SWITCH"] != "on"


def test_gpu_concurrency_stays_under_eight() -> None:
    assert ci.MAX_GPU_EVALUATIONS + 1 + 1 + 1 < 8  # evaluations, the loop, the manual runner, the live judge

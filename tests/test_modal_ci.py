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

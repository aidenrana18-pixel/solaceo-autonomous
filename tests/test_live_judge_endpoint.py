"""The live judge endpoint's input bounds (scripts/modal/solaceo_live_judge.py)."""
import runpy
from pathlib import Path

import pytest

pytest.importorskip("modal")
pytest.importorskip("fastapi")

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "modal" / "solaceo_live_judge.py"


@pytest.fixture(scope="module")
def endpoint():
    return runpy.run_path(str(SCRIPT))


def test_turns_are_bounded(endpoint):
    turns = endpoint["clean_turns"]({"turns": ["x" * 5000] + [f"t{i}" for i in range(30)]})
    assert len(turns) == endpoint["MAX_TURNS"]
    assert all(len(t) <= endpoint["MAX_TURN_CHARS"] for t in turns)


@pytest.mark.parametrize("payload", [None, {}, {"turns": []}, {"turns": "hi"}, {"turns": [1]}, {"turns": ["  "]}])
def test_bad_payloads_are_refused(endpoint, payload):
    with pytest.raises(ValueError):
        endpoint["clean_turns"](payload)


def test_uses_the_evaluated_judge(endpoint):
    assert endpoint["MODEL"] == "qwen3:8b"
    assert endpoint["PROMPT"] == "p3"

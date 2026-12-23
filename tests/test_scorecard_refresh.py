import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "eval_scorecard_refresh", Path(__file__).resolve().parents[1] / "scripts" / "eval_scorecard_refresh.py")
refresh = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(refresh)


@pytest.mark.parametrize("name", ["solaceo-challenge-v12", "solaceo-challenge-v14", "solaceo-everyday-v2",
                                  "solaceo-challenge-auto-20261209"])
def test_sealed_and_held_back_sets_are_refused(name):
    with pytest.raises(ValueError, match="refusing"):
        refresh.load(name)


def test_bounds_and_percentiles():
    assert refresh.wilson(0, 1200) == [0.0, 0.0032]
    assert refresh.percentile([float(x) for x in range(1, 101)], .95) == 95.0

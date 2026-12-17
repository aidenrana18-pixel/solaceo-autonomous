"""BaselinePlanner writes a valid, operation-specific proposal for every operation it knows."""
from __future__ import annotations

import pytest

from solaceo_autonomous import cycle
from solaceo_autonomous.research_planner import validate_proposal

OPERATIONS = ["baseline_majority_class_v1", "solaceo_router_eval_v1", "embedding_logreg_grouped_v1",
              "group_holdout_benchmark_v1"] + [f"router_backstop_eval_v{i}" for i in range(1, 12)]


@pytest.mark.parametrize("operation", OPERATIONS)
def test_every_operation_gets_a_valid_specific_proposal(operation: str) -> None:
    plan = cycle.BaselinePlanner("solaceo-v1-dev", operation=operation, seed=3).plan({"completed_runs": []})
    proposal = validate_proposal(dict(plan.proposal))
    assert "solaceo-v1-dev" in proposal["goal"] and proposal["baseline_id"] == "none"
    assert plan.operation == operation and plan.operation_args == {"label_field": "strategy", "seed": 3}
    if operation != "baseline_majority_class_v1":
        assert not proposal["goal"].startswith("Establish the score floor")


def test_floor_cites_the_previous_run() -> None:
    plan = cycle.BaselinePlanner("d-1").plan({"completed_runs": [{"run_id": "run-a", "dataset_ids": ["d-1"]}]})
    assert plan.proposal["baseline_id"] == "run-a"

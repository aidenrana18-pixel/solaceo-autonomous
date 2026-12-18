"""Rejection paths of the bounded proposal checks, which hold every model backend to the same rules."""
import pytest

from solaceo_autonomous import planner_provider as pp
from solaceo_autonomous.research_planner import PlannerError


@pytest.mark.parametrize("conditions, metrics", [
    ("not a list", ["accuracy"]),
    (["guard:preflight"], "accuracy"),
    ([5], ["accuracy"]),
    (["guard:nonexistent_guard", "metric:accuracy:>=:0.5"], ["accuracy"]),
    (["metric:accuracy>=0.5"], ["accuracy"]),
    (["metric:other:>=:0.5", "guard:" + sorted(pp._ALLOWED_GUARDS)[0]], ["accuracy"]),
    (["metric:accuracy:>=:0.5"], ["accuracy"]),
    (["guard:" + sorted(pp._ALLOWED_GUARDS)[0]], ["accuracy"]),
])
def test_stop_conditions_must_be_measurable_registered_and_complete(conditions, metrics):
    with pytest.raises(PlannerError):
        pp._validate_stop_conditions(conditions, metrics)


def test_valid_stop_conditions_pass():
    pp._validate_stop_conditions(["metric:accuracy:>=:0.5", "guard:" + sorted(pp._ALLOWED_GUARDS)[0]], ["accuracy"])


class Provider(pp.BoundedProposalProvider):
    provider_id, label, id_prefix = "fake", "Fake", "fake"


INVENTORY = {"datasets": ["d@1"], "baselines": ["b"], "baseline_details": {
    "b": {"objective": "classify", "metrics": ["accuracy"]}}}
GUARD = sorted(pp._ALLOWED_GUARDS)[0]
GOOD = {"dataset_version": "d@1", "baseline_id": "b", "objective": "classify", "metrics": ["accuracy"],
        "stop_conditions": ["metric:accuracy:>=:0.5", f"guard:{GUARD}"]}


def check(text, evidence=None):
    import json
    return Provider()._check(text if isinstance(text, str) else json.dumps(text), INVENTORY, evidence)


@pytest.mark.parametrize("text", [
    "not json",
    "[]",
    {**GOOD, "proposal_id": "x"},
    {**GOOD, "dataset_version": "other@1"},
    {**GOOD, "baseline_id": "other"},
    {**GOOD, "objective": "different"},
    {**GOOD, "metrics": ["f1"]},
    {**GOOD, "metrics": "accuracy"},
    {**GOOD, "stop_conditions": ["guard:" + GUARD]},
])
def test_check_rejects_each_kind_of_bad_proposal(text):
    with pytest.raises(PlannerError):
        check(text)


def test_evidence_must_match_the_proposal():
    evidence = {"objective": "other", "baseline_id": "b", "dataset_ids": ["d"], "development_metrics": {}, "run_id": "r1"}
    with pytest.raises(PlannerError):
        check(GOOD, evidence)
    evidence.update(objective="classify", dataset_ids=["wrong"])
    with pytest.raises(PlannerError):
        check(GOOD, evidence)
    evidence.update(dataset_ids=["d"], development_metrics={"m": {"f1": 1}})
    with pytest.raises(PlannerError):
        check(GOOD, evidence)
    evidence.update(development_metrics={"m": {"accuracy": 1}})
    with pytest.raises(PlannerError):
        check({**GOOD, "hypothesis": "Something unrelated"}, evidence)
    with pytest.raises(PlannerError):
        check({**GOOD, "hypothesis": "Raise accuracy", "rationale": "No run reference"}, evidence)

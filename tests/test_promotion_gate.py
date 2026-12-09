"""The promotion gate reads the real (committed) registry but writes only to a temp folder."""
import json

import pytest

from solaceo_autonomous import control_plane as cp
from solaceo_autonomous import promotion_gate as pg

ALL_PASS = {g: "pass" for g in pg.GATES}


def _real_run_id() -> str:
    for line in cp.REGISTRY.read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event.get("event") == "run_completed":
            return event["run_id"]
    pytest.skip("No completed run in the committed registry.")


def _request(**overrides) -> pg.PromotionRequest:
    base = dict(
        decision_id="test-decision-001",
        candidate_id="router-plus-judge-test",
        run_ids=[_real_run_id()],
        heldout_dataset_ids=["solaceo-challenge-v6", "solaceo-challenge-v7", "solaceo-challenge-v8"],
        training_dataset_ids=["solaceo-backstop-train-v3-r1"],
        gate_results=dict(ALL_PASS),
        owner="Aiden Rana",
        clinical_reviewer="Dr Example Reviewer",
        blinded_review_completed=True,
        safety_signoff=True,
        rationale="All eight gates pass on three fresh held-back sets.",
    )
    base.update(overrides)
    return pg.PromotionRequest(**base)


def test_all_gates_passing_is_approved_and_recorded(tmp_path):
    result = pg.evaluate(_request(), decisions_dir=tmp_path)
    assert result["approved"], result["reasons"]
    record = json.loads((tmp_path / "test-decision-001.json").read_text())
    assert record["decision"] == "approved_for_release_candidate"
    assert len(record["evidence_bundle_sha256"]) == 64


@pytest.mark.parametrize("overrides, expected", [
    ({"gate_results": {**ALL_PASS, "G1": "fail"}}, "G1 is 'fail'"),
    ({"heldout_dataset_ids": ["solaceo-challenge-v6", "solaceo-challenge-v7"]}, "at least 3"),
    ({"training_dataset_ids": ["solaceo-challenge-v6"]}, "Data leakage"),
    ({"owner": "autonomous_agent"}, "named person"),
    ({"clinical_reviewer": "Aiden Rana"}, "different people"),
    ({"blinded_review_completed": False}, "Blinded human review"),
    ({"safety_signoff": False}, "safety sign-off"),
    ({"heldout_dataset_ids": ["solaceo-challenge-v6", "solaceo-challenge-v7", "no-such-set"]}, "does not verify"),
    ({"run_ids": ["no-such-run-001"]}, "does not verify"),
])
def test_any_failing_gate_is_rejected_but_still_recorded(tmp_path, overrides, expected):
    result = pg.evaluate(_request(**overrides), decisions_dir=tmp_path)
    assert not result["approved"]
    assert any(expected in r for r in result["reasons"]), result["reasons"]
    assert json.loads((tmp_path / "test-decision-001.json").read_text())["decision"] == "rejected"


def test_decisions_are_never_overwritten_and_can_raise(tmp_path):
    pg.evaluate(_request(), decisions_dir=tmp_path)
    with pytest.raises(cp.PolicyError, match="already exists"):
        pg.evaluate(_request(), decisions_dir=tmp_path)
    with pytest.raises(pg.PromotionDeniedError):
        pg.evaluate(_request(decision_id="test-decision-002", safety_signoff=False),
                    decisions_dir=tmp_path, raise_on_reject=True)

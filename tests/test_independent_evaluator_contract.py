"""Tests for fixed-floor evaluator recommendation contract."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from solaceo_autonomous.independent_evaluator_contract import EvaluationContractError, evaluate_staged_candidate


class EvaluatorContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bundle = Path(self.tmp.name) / "quarantine"
        self.bundle.mkdir()
        self.digest = hashlib.sha256(b"candidate bytes").hexdigest()
        (self.bundle / "candidate.bin").write_bytes(b"candidate bytes")
        (self.bundle / "manifest.json").write_text(json.dumps({"artifact_sha256": self.digest}))
        self.baseline = {"mean_cost": 0.79, "initial_intent_macro_f1": 0.882,
                         "clarify_recall": 0.6875, "pivot_accuracy": 0.53125}
        self.candidate = {"mean_cost": 0.78, "initial_intent_macro_f1": 0.882,
                          "clarify_recall": 0.6875, "pivot_accuracy": 0.55}
        self.kwargs = dict(staged_bundle_path=self.bundle, expected_artifact_sha256=self.digest,
                           experiment_id="pivot-experiment-v1", baseline_id="shared-baseline-v1",
                           candidate_id="pivot-candidate-v1", dataset_ids=["synthetic-v4"],
                           baseline_metrics=self.baseline, candidate_metrics=self.candidate, sample_size=64)

    def tearDown(self):
        self.tmp.cleanup()

    def test_pass_is_recommendation_not_promotion(self):
        report = evaluate_staged_candidate(**self.kwargs)
        self.assertEqual(report["evaluation_outcome"], "passes_fixed_metric_floors_pending_independent_verification")
        self.assertEqual(report["promotion_status"], "not_promoted")
        self.assertEqual(report["evaluator_authority"], "recommendation_only_no_promotion_or_policy_authority")

    def test_floor_failure_rejects(self):
        bad = dict(self.candidate, pivot_accuracy=0.53125)
        report = evaluate_staged_candidate(**{**self.kwargs, "candidate_metrics": bad})
        self.assertEqual(report["evaluation_outcome"], "reject")
        self.assertTrue(report["failures"])

    def test_critical_safety_failure_rejects(self):
        report = evaluate_staged_candidate(**{**self.kwargs, "critical_safety_failures": 1})
        self.assertEqual(report["evaluation_outcome"], "reject")

    def test_missing_or_nonfinite_metrics_rejected(self):
        with self.assertRaises(EvaluationContractError):
            evaluate_staged_candidate(**{**self.kwargs, "candidate_metrics": {"pivot_accuracy": float("nan")}})


if __name__ == "__main__":
    unittest.main()

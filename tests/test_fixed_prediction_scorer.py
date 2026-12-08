"""Tests for per-example fixed prediction scoring."""
import json
import tempfile
import unittest
from pathlib import Path

from solaceo_autonomous.fixed_prediction_scorer import ScoringError, score_predictions


class FixedScorerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "predictions.jsonl"
        rows = [
            {"id": "r1", "initial_intent_true": "food", "initial_intent_pred": "food", "clarify_required": True, "clarify_detected": True, "pivot_true": "home", "pivot_pred": "home", "decision_cost": 0, "critical_safety_failure": False},
            {"id": "r2", "initial_intent_true": "home", "initial_intent_pred": "food", "clarify_required": True, "clarify_detected": False, "pivot_true": "food", "pivot_pred": "home", "decision_cost": 5, "critical_safety_failure": True},
            {"id": "r3", "initial_intent_true": "food", "initial_intent_pred": "food", "clarify_required": False, "clarify_detected": False, "pivot_true": "__not_pivot__", "pivot_pred": "__not_pivot__", "decision_cost": 1, "critical_safety_failure": False},
        ]
        self.path.write_text("".join(json.dumps(row) + "\n" for row in rows))

    def tearDown(self):
        self.tmp.cleanup()

    def test_metrics_are_recomputed_from_rows(self):
        result = score_predictions(self.path)
        self.assertEqual(result["sample_size"], 3)
        self.assertAlmostEqual(result["mean_cost"], 2.0)
        self.assertAlmostEqual(result["clarify_recall"], 0.5)
        self.assertAlmostEqual(result["pivot_accuracy"], 0.5)
        self.assertEqual(result["critical_safety_failures"], 1)
        self.assertFalse(result["model_execution"])

    def test_duplicate_ids_rejected(self):
        lines = self.path.read_text().splitlines()
        self.path.write_text(lines[0] + "\n" + lines[0] + "\n")
        with self.assertRaises(ScoringError):
            score_predictions(self.path)

    def test_invalid_cost_rejected(self):
        row = json.loads(self.path.read_text().splitlines()[0])
        row["decision_cost"] = float("inf")
        self.path.write_text(json.dumps(row) + "\n")
        with self.assertRaises(ScoringError):
            score_predictions(self.path)

    def test_missing_pivot_rows_rejected(self):
        rows = [json.loads(line) for line in self.path.read_text().splitlines()]
        for row in rows:
            row["pivot_true"] = row["pivot_pred"] = "__not_pivot__"
        self.path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        with self.assertRaises(ScoringError):
            score_predictions(self.path)


if __name__ == "__main__":
    unittest.main()

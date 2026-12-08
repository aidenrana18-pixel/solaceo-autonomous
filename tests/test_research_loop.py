import unittest

from solaceo_autonomous import research_loop as loop


class LoopV2Tests(unittest.TestCase):
    def test_competing_gate_selects_falsifiable_same_data_hypothesis(self):
        plan = loop.competing_hypothesis_gate(
            baseline_run="multiturn-joint-policy-v5_2",
            source_report_sha256="a" * 64,
        )
        self.assertEqual({h["id"] for h in plan["hypotheses"]}, {"H_A", "H_B"})
        self.assertEqual(plan["selected_hypothesis"], "H_A")
        self.assertFalse(plan["execution_authorized"])
        self.assertEqual(plan["experiment_budget"], 1)
        self.assertTrue(plan["hypotheses"][1]["skeptic_critique"])

    def test_competing_gate_requires_source_digest(self):
        with self.assertRaises(loop.LoopV2Blocked):
            loop.competing_hypothesis_gate(baseline_run="v5", source_report_sha256="bad")

    def _candidate(self):
        metrics = {
            "mean_cost": 0.75,
            "initial_intent_macro_f1": 0.89,
            "clarify_recall": 0.70,
            "pivot_accuracy": 0.55,
        }
        return {
            "aggregate": metrics,
            "folds": [
                {"heldout_domain": domain, "metrics": dict(metrics)}
                for domain in ("food", "home", "finance")
            ],
        }

    def test_regression_guard_passes_all_three_folds(self):
        result = loop.capability_floor_guard(self._candidate())
        self.assertEqual(result["status"], "pass")
        self.assertTrue(result["promotable_recommendation"])
        self.assertIn("no_promotion_authority", result["authority"])

    def test_regression_guard_rejects_any_fold_regression(self):
        candidate = self._candidate()
        candidate["folds"][1]["metrics"]["clarify_recall"] = 0.679
        result = loop.capability_floor_guard(candidate)
        self.assertEqual(result["status"], "reject")
        self.assertTrue(any("fold:home:clarify_recall" in x for x in result["failures"]))

    def test_regression_guard_rejects_cost_equal_to_baseline(self):
        candidate = self._candidate()
        candidate["aggregate"]["mean_cost"] = loop.BASELINE["mean_cost"]
        result = loop.capability_floor_guard(candidate)
        self.assertEqual(result["status"], "reject")

    def test_attribution_computes_confusion_action_and_calibration_deltas(self):
        before = {
            "confusion_matrix": [[8, 2], [3, 7]],
            "action_breakdown": {"act": 10, "abstain": 5, "false_act": 2},
            "calibration": {"nll": 1.2, "brier": 0.7},
        }
        after = {
            "confusion_matrix": [[9, 1], [2, 8]],
            "action_breakdown": {"act": 12, "abstain": 3, "false_act": 1},
            "calibration": {"nll": 1.0, "brier": 0.6},
        }
        result = loop.mechanistic_attribution(before, after)
        self.assertEqual(result["confusion_matrix"]["delta"], [[1, -1], [-1, 1]])
        self.assertEqual(result["action_breakdown"]["delta"]["false_act"], -1)
        self.assertAlmostEqual(result["calibration"]["nll_delta"], -0.2)

    def test_attribution_rejects_incompatible_shapes(self):
        before = {
            "confusion_matrix": [[1, 2]],
            "action_breakdown": {"act": 1},
            "calibration": {"nll": 1, "brier": 1},
        }
        after = {
            "confusion_matrix": [[1, 2, 3]],
            "action_breakdown": {"act": 1},
            "calibration": {"nll": 1, "brier": 1},
        }
        with self.assertRaises(loop.LoopV2Blocked):
            loop.mechanistic_attribution(before, after)

    def test_chain_accepts_only_verified_contiguous_sources(self):
        records = [
            loop.CycleEvidence(1, "registry-31", "registry-32", True, True),
            loop.CycleEvidence(2, "registry-32", "registry-33", True, True),
            loop.CycleEvidence(3, "registry-33", None, True, True),
        ]
        result = loop.validate_cycle_chain(records)
        self.assertEqual(result["cycles"], 3)
        self.assertEqual(result["terminal_output_record"], "registry-33")
        self.assertFalse(result["execution_authorized"])

    def test_chain_halts_on_preflight_or_double_regression(self):
        with self.assertRaises(loop.LoopV2Blocked):
            loop.validate_cycle_chain([
                loop.CycleEvidence(1, "registry-31", None, True, False)
            ])
        with self.assertRaises(loop.LoopV2Blocked):
            loop.validate_cycle_chain([
                loop.CycleEvidence(1, "registry-31", None, True, True, True)
            ])

    def test_chain_rejects_broken_registry_link(self):
        with self.assertRaises(loop.LoopV2Blocked):
            loop.validate_cycle_chain([
                loop.CycleEvidence(1, "registry-31", "registry-32", True, True),
                loop.CycleEvidence(2, "registry-99", None, True, True),
            ])

    def test_chain_rejects_more_than_three_cycles(self):
        records = [loop.CycleEvidence(i, "registry-31", None, True, True) for i in range(1, 5)]
        with self.assertRaises(loop.LoopV2Blocked):
            loop.validate_cycle_chain(records)


if __name__ == "__main__":
    unittest.main()

# Phase 3 results, first slice: predicting which tests a change breaks

17 Dec 2026. The plan, written before the run, is `docs/PHASE3_PLAN.md`. Raw data is in
`docs/reports/phase3/world-model-mutants-n80-seed0.{prereg,result}.json`; the pre-registration's
SHA-256 is `a17bed3d…3c89`. Code is at commit 63a449a. Modal run:
https://modal.com/apps/abhirana2402/main/ap-rUDeM2W3u4HMNCsJdge6sS

## Result

The learned world model beats the hand-set static model on held-out mutants. This meets the
success rule in the plan.

| Predictor (39 held-out mutants × 85 test files = 3,315 pairs, 132 failing) | Brier ↓ | Log loss ↓ | AUC ↑ | Precision @0.5 | Recall @0.5 |
|---|---|---|---|---|---|
| **learned** (feature table from 39 training mutants) | **0.0196** | **0.070** | **0.967** | 0.70 | 0.66 |
| static (hand-set prior) | 0.0584 | 0.182 | 0.919 | 0.16 | 0.92 |
| base_rate (constant 3.9%) | 0.0383 | 0.168 | 0.500 | — | 0 |
| predict_all | 0.960 | 13.3 | 0.500 | 0.04 | 1.00 |

Bootstrap over held-out mutants (5,000 resamples), Brier improvement of learned over:

| Compared with | 95% CI |
|---|---|
| static | 0.027 to 0.052 |
| base_rate | 0.011 to 0.028 |

Neither interval includes zero. Learned did worse than static on 2 of the 39 mutants.

## What the model learned from its errors

The static prior was badly overconfident about call chains and slightly underconfident about
direct imports. The table below shows the observed failure rate in training, by feature pattern:

| Pattern | Training failure rate | Static guess |
|---|---|---|
| Reaches by calls only (no import) | 0 / 293 | 0.50 |
| Reaches by calls + transitive import | 21 / 268 (8%) | 0.50 |
| Reaches by calls + imports module + transitive | 57 / 85 (67%) | 0.50 |
| Names function + imports module | 4 / 4 and 17 / 18 | 0.80 |
| No relation | 0 / 2,139 | 0.01 |

The main lessons:
- A name-based call path predicts breakage only when an import path backs it up.
- A test that names the function and imports its module almost always breaks.

## Caveats (honest reading)

- **Small set, one repository.** n = 39 held-out mutants and 3,315 pairs. The pairs within one
  mutant are correlated, so the bootstrap resamples whole mutants.
- **The mutation is crude.** "Raise on entry" is the easiest kind of break to detect. Subtler
  changes, such as a wrong constant or a flipped comparison, will be harder to predict, and
  that's the next test.
- **Two mutants had no clean run and were excluded.** `reply_tracks._rx` and
  `settings.load_settings` run when modules are imported, so mutating them broke collection of
  many test files at once. Treating that as "everything breaks" would be correct, but the scorer
  currently drops these runs. They need handling, not hiding.
- **The baseline run was clean.** 1,065 passed, 0 failing test files, so no test file was
  excluded.
- **The ground truth is independent; the selection is not.** The system did not write the ground
  truth, the test suite did. But Claude wrote the mutants, the features and the static prior.
- **Cost.** 81 suite runs of about 24 s median on Modal CPU (2 vCPU each, at most 20 at once).
  No GPU, no paid model calls.

## Next

1. **Fresh held-out seed.** The seed 0 held-out set is now exposed. Repeat with seed 1 and add
   harder mutation kinds (constant change, comparison flip, return-value swap) to see whether the
   learned table transfers.
2. **Connect to Phase 1.** Before validating a self-repair candidate, predict which test files its
   patch will affect, then compare with the validation run. Record the prediction error in
   memory.
3. **Use it.** Run the predicted-to-fail tests first, so a broken candidate is rejected sooner
   and more cheaply.

---

# Iteration 2: harder mutations, a fresh seed, and an observed feature

Files: `docs/reports/phase3/world-model-iter2-n120-seed1.{prereg,result}.json`.
Pre-registration SHA-256: `f9daee7d…48bb`. Code at commit f5bbf84. Modal run:
https://modal.com/apps/abhirana2402/main/ap-lAR6FvcGFU597egk2RWwGl

- **Mutants.** 120, drawn with seed 1 from functions not used in iteration 1, using four kinds:
  43 raise, 30 return None, 20 flipped comparison and 27 shifted constant.
- **Split.** 60 train and 60 held out. That gives 5,100 held-out (mutant, test file) pairs, 115
  of them failing.
- **Clean runs.** Every run completed cleanly, import-time breakage included. The baseline had
  1,069 tests passing and none failing.

## Result: success rule met

| Predictor | Brier ↓ | Log loss ↓ | AUC ↑ | Precision @0.5 | Recall @0.5 |
|---|---|---|---|---|---|
| **learned** (5 features + mutation kind) | **0.0055** | **0.017** | **0.998** | 0.81 | 0.86 |
| coverage_rule (hand-set: "tests that ran it break") | 0.0092 | 0.037 | 0.994 | 0.67 | 1.00 |
| learned_v1 (iteration 1 features, refit) | 0.0138 | 0.051 | 0.966 | 0.59 | 0.28 |
| base_rate | 0.0221 | 0.108 | 0.500 | — | 0 |
| static | 0.0416 | 0.135 | 0.932 | 0.14 | 0.90 |

Bootstrap over held-out mutants (95% interval of the Brier improvement of learned over each
other predictor):

| Compared with | 95% CI |
|---|---|
| static | 0.026 to 0.048 |
| learned_v1 | 0.005 to 0.012 |
| coverage_rule | 0.0003 to 0.008 |
| base_rate | 0.010 to 0.024 |

None of these intervals includes zero.

By mutation kind, held-out Brier scores (lower is better):

| Kind | Mutants (any failure) | static | learned_v1 | coverage_rule | learned |
|---|---|---|---|---|---|
| raise | 18 (18) | 0.042 | 0.015 | 0.0004 | 0.0010 |
| return None | 14 (14) | 0.037 | 0.012 | 0.0031 | 0.0028 |
| flip comparison | 12 (9) | 0.025 | 0.010 | 0.0058 | 0.0060 |
| shift constant | 16 (8) | 0.057 | 0.018 | 0.0271 | **0.0125** |

## Reading

- **Observing beats guessing from structure.** Knowing which tests executed a function in a
  normal run cut the error far more than any static feature did. This is the world-model idea
  from the plan: observe, predict, compare with what happens, update.
- **The learned layer earns its place on subtle changes.**
  - For crude breaks (raise), the plain coverage rule is already near-perfect, and learning adds
    nothing.
  - For shifted constants, half the mutants break nothing even though tests run the code. There
    the learned model, which knows the mutation kind, halves the coverage rule's error
    (0.027 → 0.012).
  - That is the "uncertainty" part of the plan, and it is where the model learned something that
    no hand rule in this table captures.
- **Recall trade-off.**
  - The coverage rule never misses a failing file: recall 1.00, because a test can only fail
    when it runs the mutated code.
  - The learned model gives up some recall (0.86) for much better precision.
  - For choosing which tests to run first, coverage gives the order. For estimating how likely a
    change is to break anything, the learned model's probabilities are the better-calibrated
    ones.
- **Caveats.**
  - Still one repository and synthetic mutations.
  - The held-out sets for seeds 0 and 1 are now both exposed.
  - Claude wrote the features and the success rule; the test suite produced the outcomes.

Per the plan, tuning on this slice stops here. Next: use the model in the self-repair loop. It
will predict a candidate patch's affected test files and its chance of breaking anything before
the Modal validation run, then log the prediction error.

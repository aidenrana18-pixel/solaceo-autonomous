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

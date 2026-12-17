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

---

# Codex's Phase 3 track (import-graph execution forecasts, prediction ledger)


The repository model parses Python imports without loading source modules. For
each requested file it walks the graph back to test files and returns a shortest
explanation for each prediction. Missing paths are unknown. This is an estimate
of execution, not a prediction of test failure. It never filters the test run.

## 17 December 2026 · First prospective check

[Modal CPU run](https://modal.com/apps/abhirana2402/main/ap-ftg95mtkqbvJd0CxQLVt7a)
on fda574c. The forecast was produced before pytest. The comparison verifies
the same Python source and test digests after the run. Named pytest-cov setup,
call and teardown contexts count as execution. Collection-only imports do not.

| Module | Observed test files | Direct hits | Transitive hits | Extra transitive predictions |
|---|---:|---:|---:|---:|
| claim_prompt | 4 | 1 | 4 | 6 |
| claim_schema | 6 | 6 | 6 | 5 |
| prediction_ledger | 1 | 1 | 1 | 0 |
| reasoning_verifiers | 7 | 4 | 7 | 5 |
| repo_impact | 1 | 1 | 1 | 0 |
| Total pairs | 19 | 13 | 19 | 16 |

Direct imports found 13/19 pairs with no extra predictions. Transitive paths
found 19/19 with 16 extra predictions (54.3% precision). A test may appear in
several rows. These five development probes include two newly tested modules.
They do not establish the same recall on new edits. Static imports can overstate
runtime dependencies. Dynamic import, fixtures, subprocesses, shared setup and
unmeasured lines can change the comparison. Keep running every test.

## Reproduce on a filtered source snapshot

Use a clean source snapshot with reserved files, local state, secrets, reports
from external benchmarks and private configuration omitted. The router must
match models/solaceo-ai-router.lock.json. From that filtered snapshot on the Mac,
run the following with a new output filename.

```sh
~/.venvs/modal/bin/modal run scripts/modal/solaceo_modal.py --task impact \
  --impact-paths src/solaceo_autonomous/repo_impact.py,src/solaceo_autonomous/claim_prompt.py,src/solaceo_autonomous/claim_schema.py,src/solaceo_autonomous/reasoning_verifiers.py,src/solaceo_autonomous/prediction_ledger.py \
  --out /private/tmp/solaceo-impact-new.json
```

Use [the report](reports/phase3/import-impact.json) to inspect each import
chain and mismatch. All quality gates ran. If tests or gates fail the command
returns the failing status and no impact result. Without named execution
evidence for a module, its comparison is unmeasured.

[Forecast ledger](reports/phase3/forecasts.jsonl) probabilities are human-guided
Codex estimates written before the jobs. They are not learned probabilities,
independent samples, or an externally timestamped commitment. Treat different
event kinds separately. The small sample cannot establish calibration.
The [patch check](https://modal.com/apps/abhirana2402/main/ap-mRLIgWwN9n8bx3cj4LA0lo)
used git apply --check on the touched base files from 039db7c. It made no change.

Next, evaluate prospective predictions against actual edits and compare a
ranked dependency model with both baselines on new runs. Before each Modal
run use Ledger.predict and record the revision. Resolve once from independent
outcomes. Report by event kind. Seek 30 comparable observations before
interpreting calibration. At 50 model forecasts, stop if Brier score is
greater than or equal to the observed base-rate baseline. Do not substitute
individual test pairs for separate forecast events.

## Causal simulation

Supply a small structural model as JSON and run
`PYTHONPATH=src python -m solaceo_autonomous.causal_simulation model.json`.

```json
{
  "noise": {"instability": 0.2},
  "equations": [
    {"name": "retry", "parents": ["instability"], "outputs": [false, true]},
    {"name": "failed", "parents": ["instability"], "outputs": [false, true]}
  ],
  "queries": {
    "observed": {"target": "failed", "evidence": {"retry": true}},
    "force_retry": {"target": "failed", "intervention": {"retry": true}},
    "same_case_no_retry": {
      "target": "failed", "evidence": {"retry": true}, "intervention": {"retry": false}
    }
  }
}
```

The results are 1, 0.2 and 1 respectively. In this supplied model instability
causes both retry and failure. The counterfactual infers the likely noise
states from the factual evidence and reuses them after forcing no retry.
Equations are ordered by dependency. List truth-table entries with False
before True for each parent, varying the last parent's value fastest.
The engine enumerates up to 12 independent Boolean noise variables and
accepts at most 64 equations. The probabilities depend on the supplied graph,
noise assumptions and truth tables. The repository import graph describes
dependencies and provides no evidence about the effect of changing a module.

## Second prospective check · Prioritize shorter import paths

For six new development probes, the forecast records direct imports first,
then tests separated by one intermediate module, then longer paths. The
first two levels form the priority list. The complete graph remains visible.

| Forecast | Observed pairs found | Extra pairs | Precision |
|---|---:|---:|---:|
| Direct imports | 22/38 | 1 | 95.7% |
| Within two import edges | 38/38 | 45 | 45.8% |
| Any import distance | 38/38 | 138 | 21.6% |

The two-edge cutoff removed 93 of 138 extra suggestions on these modules.
It retained all the measured execution in this run. That outcome can vary on
other modules. See [paired results](reports/phase3/import-impact-distance.json)
and the [Modal run](https://modal.com/apps/abhirana2402/main/ap-wYWkfyC9zkzMa8orhbAKTl).

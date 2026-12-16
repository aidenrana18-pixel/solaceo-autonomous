# Phase 3 · Forecasting which tests exercise a module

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

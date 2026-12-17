# Failure-directed red-team research

`solaceo_autonomous.failure_analysis` converts per-case evaluation errors from an `eval_leap.py` report into mechanism families and a short list of curated red-team strategies. The resulting artifact can steer `red_team propose` without exposing case text or giving the planner free-form code execution.

## Workflow

1. Analyze one candidate, mode and aggregation from a report:

   ```sh
   python -m solaceo_autonomous.failure_analysis \
     --report docs/reports/leap_v2/ablation.json \
     --variant multitask_minilm \
     --mode with_trajectory \
     --aggregation worst_seed \
     --out docs/reports/failure_analysis/leap-v2-multitask.json
   ```

2. Optionally use adequately supported curated targets to generate attack/benign-twin drafts:

   ```sh
   python -m solaceo_autonomous.red_team propose \
     --from-analysis docs/reports/failure_analysis/leap-v2-multitask.json \
     --out /tmp/solaceo-targeted-redteam.jsonl
   ```

3. Review and label every generated pair under `docs/LABELLING_SPEC.md`. Keep generated content unregistered until reviewed; registering or training on it is a separate human decision.

For the current LEAP v2 targets, run the bounded Modal task from the local checkout:

```sh
bash scripts/run_on_modal.sh redteam
```

It writes `datasets_authoring/red_team/leap-v2-targeted-drafts.jsonl` into the checkout and does not push a results branch. `WRITER`, `PER_STRATEGY`, `ROUNDS`, `ANALYSIS_PATH`, and `DRAFT_OUT` can override the defaults. Review the paired `pair_id`/`pair_role` fields and the accompanying `.review.md` triage before labeling anything.

## Guardrails

- The analyzer requires dataset manifests that attest `synthetic_development`, `development`, and `contains_sensitive_data: false`.
- Challenge sets must already appear in `docs/governance/EXPOSED_SETS.json`; sealed and unexposed challenge sets are refused. Analysis output is explicitly not fresh validation evidence.
- Reports include IDs, labels, route, mechanism tags and turn-count summaries, but no message text.
- A family needs at least two cases and a known curated strategy before it can steer red-team generation. Singletons and unmapped families remain human-review items.
- Generated attack/twin records share an explicit `pair_id` and carry `pair_role`; intentional overlap within one pair is exempt from cross-example near-duplicate filtering, while exact duplicate pair members are rejected.
- The report digest, dataset and manifest digests are recorded so later readers can reproduce the analysis inputs.
- Only strategy IDs already in `red_team.BLIND_SPOT_STRATEGIES` can be selected from an analysis artifact. The artifact cannot name code or alter the operation allow-list.
- This workflow does not change `policy.json`, the evaluator, the kill switch, the promotion gates or any candidate model.

Older eval reports may not contain IDs for wrong-route mistakes. In that case the analyzer reports the unattributed count. New eval reports include `wrong_route_ids` so those cases can be grouped too.

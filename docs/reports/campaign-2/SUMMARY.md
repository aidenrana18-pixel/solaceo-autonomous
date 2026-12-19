# Campaign 2 — summary

Model: claude-haiku-5-5 (baseline arms and Solaceo frozen candidates). Four tracks completed, 1 logged manual intervention.

## Manifest
- Original (pre-fix): `e5b809938c7aaaa309b1b042e8e332b464c1c0f7f1a6784ade7220ad2bd00a3b` (`manifest.pre-fix.json`)
- Refrozen: `4d62bf1ba4facd1f2af6cfd2f513c39e7d43b95014a478326518a0405e18a32e` (`manifest.json`)

Why refrozen: a labelling bug in the report stage (not in the runs). The fix touched report code only; the model answers already collected were reused, not regenerated. The refreeze is recorded as the campaign's one manual intervention.

## Per-track ratings
| Track | Dimension | State | Roadmap rating | Gate passed | Pooled candidate (95% CI) | A base→cand | B base→cand | Notes |
|---|---|---|---|---|---|---|---|---|
| planbench_world | causal_reasoning | completed | 9 | yes | 180/180 = 1.000 (0.979–1.000) | 70→90 /90 | 73→90 /90 | phase gate, zero interventions, reproduction or regression checks not all met |
| planbench_research | autonomous_research | completed | 9 | yes | 160/180 = 0.889 (0.835–0.927) | 51→78 /90 | 60→82 /90 | phase gate, zero interventions, reproduction or regression checks not all met |
| planbench_long | planning | completed | 8 | no | 202/240 = 0.842 (0.790–0.882) | 92→99 /120 | 90→103 /120 | pooled evidence below the strong-result bar |
| clutrr | learning | completed | 7 | no | 26/342 = 0.076 (0.052–0.109) | 0→13 /171 | 0→13 /171 | no replicated gain or near-ceiling result with regressions passing |

Scorecard: measured weight 30 of 100 (causal_reasoning, learning, planning); everything else unmeasured and scores 0. Research is left out of the scorecard.

## Spend
Paid API spend roughly $0.6, by summing the report's per-group and per-round costs. Modal compute is not reported.

## Verification
`python scripts/campaign.py verify` rebuilt the report from receipts: byte_identical true (report: `reproducible: true`).

Receipts, grader files and prompt logs are not published here.

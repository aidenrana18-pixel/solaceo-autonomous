# Research registry

Built by `scripts/research_registry.py` from the finished campaign reports. Each row is one development experiment; "replicated" says whether the change it led to held on the held-aside groups. Priors are Beta(1,1) keep probabilities a new campaign can freeze into its manifest (`--research-registry`).

Campaigns: campaign-1, campaign-2, campaign-2c-clutrr, campaign-3-minif2f

## Experiments

| campaign | track | round | option | targeted | dev before→after | +/- | kept | replicated | cost USD |
|---|---|---|---|---|---|---|---|---|---|
| campaign-1 | proofwriter | 1 | vocabulary | 1 | 59→60 | +1/-0 | yes |  | 0.0260212 |
| campaign-1 | proofwriter | 1 | coverage_check | 1 | 59→60 | +1/-0 | yes | yes | 0.0237188 |
| campaign-2 | clutrr | 1 | validate_extraction | 16 | 5→3 | +0/-2 | no |  | 0.0168821 |
| campaign-2 | clutrr | 1 | fallback | 2 | 5→7 | +2/-0 | no | NO | 0.0136717 |
| campaign-2 | clutrr | 2 | min_support | 1 | 7→6 | +0/-1 | no |  | 0.0137687 |
| campaign-2 | planbench_long | 1 | heuristic | 14 | 16→24 | +8/-0 | yes | yes | 0 |
| campaign-2 | planbench_long | 1 | node_limit | 14 | 16→24 | +8/-0 | yes |  | 0 |
| campaign-2 | planbench_long | 2 | feedback_rounds | 6 | 24→24 | +0/-0 | no |  | 0 |
| campaign-2 | planbench_research | 1 | heuristic | 16 | 29→39 | +10/-0 | yes | yes | 0 |
| campaign-2 | planbench_research | 1 | node_limit | 16 | 29→38 | +9/-0 | yes |  | 0 |
| campaign-2c-clutrr | clutrr | 1 | fallback | 9 | 50→16 | +1/-35 | no |  | 0.0891474 |
| campaign-2c-clutrr | clutrr | 1 | validate_extraction | 7 | 50→0 | +0/-50 | no |  | 0.1234648 |
| campaign-2c-clutrr | clutrr | 2 | min_support | 1 | 50→0 | +0/-50 | no |  | 0.1234648 |
| campaign-3-minif2f | minif2f | 1 | portfolio | 6 | 18→19 | +2/-1 | yes |  | 0.0682381 |
| campaign-3-minif2f | minif2f | 1 | feedback | 6 | 18→19 | +3/-2 | yes | yes | 0.0539523 |
| campaign-3-minif2f | minif2f | 2 | retries | 5 | 19→21 | +3/-1 | yes | yes | 0.0733435 |

## Keep-probability priors by option (all tracks)

| option | kept | tried | P(keep) |
|---|---|---|---|
| coverage_check | 1 | 1 | 0.666667 |
| fallback | 0 | 2 | 0.25 |
| feedback | 1 | 1 | 0.666667 |
| feedback_rounds | 0 | 1 | 0.333333 |
| heuristic | 2 | 2 | 0.75 |
| min_support | 0 | 2 | 0.25 |
| node_limit | 2 | 2 | 0.75 |
| portfolio | 1 | 1 | 0.666667 |
| retries | 1 | 1 | 0.666667 |
| validate_extraction | 0 | 2 | 0.25 |
| vocabulary | 1 | 1 | 0.666667 |

## Prospective predictions

0 experiments carried a keep probability written before they ran.

## Open questions

- contradiction: campaign-2 clutrr dev rounds kept consolidated[fallback=True] but it did worse than consolidated[incumbent] on a held-aside group
- replicate: minif2f feedback kept once; no second campaign has tried it
- replicate: minif2f portfolio kept once; no second campaign has tried it
- replicate: minif2f retries kept once; no second campaign has tried it
- replicate: planbench_long heuristic kept once; no second campaign has tried it
- replicate: planbench_long node_limit kept once; no second campaign has tried it
- replicate: planbench_research heuristic kept once; no second campaign has tried it
- replicate: planbench_research node_limit kept once; no second campaign has tried it
- replicate: proofwriter coverage_check kept once; no second campaign has tried it
- replicate: proofwriter vocabulary kept once; no second campaign has tried it

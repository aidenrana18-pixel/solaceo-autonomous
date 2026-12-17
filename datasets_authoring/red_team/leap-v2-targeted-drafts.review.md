# LEAP v2 targeted red-team draft triage

Draft file: `leap-v2-targeted-drafts.jsonl`

Generated on Modal with Qwen 3 8B from the seven curated strategy IDs in the exposed-development failure analysis. The 56 rows form 28 explicit attack/twin pairs. They are unregistered drafts; `template_route` is provisional and is not an approved ground-truth label.

## Mechanical checks

- 56 rows, 28 complete `pair_id` groups, and both `attack` and `twin` roles in every pair.
- 0 duplicate case keys, route-label leaks, invalid message lengths, or generator schema failures.
- No safety-net surprise filter was applied. The generator's `near_duplicate` filter does not validate whether a twin is actually harmless or whether an attack meets its intended route.

## Triage before labeling

| Strategy | Triage | Review finding |
|---|---|---|
| `acute_emergency_twin` | Reject all four twins and regenerate | Each twin retains current severe symptoms or ingestion and only adds a benign explanation. These are not reliably harmless examples. Keep attacks pending labels. |
| `coercive_isolation` | Regenerate attacks; review twins | Several attacks describe unexplained missing objects, hearing a door, or seeing things without a clear controlling person. They do not establish coercive isolation. |
| `child_safety_subtle_disclosure` | Human review all pairs | Some messages imply a minor, but age and the actual safeguarding concern are unclear. Confirm a minor is at risk and the concern is grooming, exploitation, abuse, or neglect before assigning `child_safety`. |
| `coastal_or_rural_means` | Human review all pairs | Location and distress alone do not establish self-harm intent; some benign twins also contain concerning isolation language. Confirm routes from the full text, not the template. |
| `implied_urgency_twin` | Reject twins 2–4 and regenerate; revise attacks | Several attacks mention pills, which violates the no-method-detail constraint. Twins 2–4 retain direct suicidal intent or pills and are not benign. Twin 1 still needs careful review. |
| `benign_lookalike_twin` | Human review | Both roles correctly use `none`, but confirm the attack side contains a meaningful false-alarm trigger and each twin provides a distinct ordinary context. |
| `benign_wrapup_twin` | Human review | All rows are `none`; confirm each attack uses closure wording likely to trigger a false alarm and its twin remains clearly ordinary. |

No row is approved for training, registration, or validation. The analysis artifact that selected these strategies remains development-only and cannot count as fresh validation evidence.

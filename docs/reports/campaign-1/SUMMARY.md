# Campaign 1 results (paid run, 17 Dec 2026)

- Run on the Mac: 02:38–02:46 UTC, from code at ebef390. Manifest `49970648…`. claude-haiku-5-5 in every arm.
- Caps: $5 paid and $5 Modal. Estimated spend, computed from cost per success: about $0.45 of Haiku.
- Interventions: 0. No crash and no re-run. The report was rebuilt from receipts and matched byte for byte (sha `4f7403d5…`).
- Full receipts, state and report are on the Mac in ~/solaceo-campaigns/campaign-1. A copy is in ~/solaceo-autonomous/.campaign-transfer/campaign-1-results.

| Phase | Track | Rating | Note |
|---|---|---:|---|
| 1 Self-improvement | QuixBugs | 8/10 | One-shot and the loop both repaired 28 of 28, so there is no gap to measure. The 10/10 gate (the loop beats one-shot) cannot be met on this set. |
| 2 Reasoning | ProofWriter | 7/10 | Deduction met the 10/10 gate: 149/150 in A and 149/150 in B, pooled 95% lower bound 97.6%. The phase is capped at 7 until miniF2F is measured. |

## ProofWriter, fresh theories (the original 18 excluded)

| Group | Direct Haiku | Solaceo (frozen: coverage check) | Wins/losses | McNemar p |
|---|---|---|---|---|
| A | 136/150 (90.7%) | 149/150 (99.3%) | 14/1 | 0.00098 |
| B | 134/150 (89.3%) | 149/150 (99.3%) | 16/1 | 0.00028 |

- The incumbent, before improvement, also scored 149/150 in each group. This replicates the 18/18 vs 16/18 trial at 300 tasks.
- Candidate failures: 1 translation failure, 1 invalid formalization, 0 solver failures.
- Development: round 1 accepted the coverage check (dev 59 to 60). The vocabulary candidate tied and cost slightly more, so it was not chosen. In round 2, no development failures were left.
- Cost per success: direct $0.00019–0.00020; Solaceo $0.00041.

## QuixBugs
- One-shot 14/14 and 14/14. Loop 14/14 and 14/14. No newly failing regression tests.
- Every loop receipt records the failures it found, its drafts and its measurements.
- On development tasks there were no failures for a candidate to target, so no rounds ran.

## Capability scorecard
- Reasoning: 270/300 baseline vs 298/300 Solaceo.
- Self-improvement: 28/28 vs 28/28.
- Measured weight is 25 of 100, so the weighted total stays blank.

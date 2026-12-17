# Phase 2 (Reasoning) rating: proposed 8/10, pending Aiden's confirmation (18 December 2026, Sydney)

**Status: proposed.** Aiden decided on 18 December that the miniF2F result lifts Phase 2 above its campaign-1
cap of 7 ("Phase 2 capped at 7 until the formal-mathematics (miniF2F) sub-track is measured"). He gave no
number. This file proposes **8** under `docs/CAMPAIGN_PLAN.md` section 1. Until he confirms it, the
campaign-1 report keeps its published 7. No gate, policy or scorer was changed.

## Evidence by reasoning family (the plan scores the families separately)

| Family | Set (all public; training exposure unknown) | Result | Plan band it supports |
|---|---|---|---|
| Deduction | ProofWriter fresh theories, groups A and B, n = 150 each (campaign 1) | Solaceo 149/150 in both groups vs direct Haiku 136 and 134. McNemar p = 0.001 and 0.0003. Pooled 298/300, 95% CI 97.6%–99.8% | Replicated gain and exact-answer gate met (8–10) |
| Formal maths | miniF2F test, fresh disjoint sample, n = 24, seed 20261219, Lean kernel and axiom check (`docs/reports/minif2f-feedback-20261218/`) | Haiku direct 17/24 (71%). With 2 retries: 22/24 (92%, 95% CI 74%–98%) for both blind and Lean-feedback retries, which had no discordant theorems | Measured end-to-end result on held-aside tasks (5–7) |
| Formal maths, pilot | miniF2F test, n = 12, seed 20261218, 4k output cap (`docs/reports/pilots-20261218/`) | 5/12. 5 of the failures were output truncation | Pilot only; a different protocol, so not a replication |

## Why 8, and why not higher

- **8:** the band is "replicated gains or near-ceiling performance, with costs and regressions measured".
  Deduction has a replicated paired gain over the same model in two disjoint groups, with costs recorded.
  Now that formal maths is measured, the cap is lifted.
- **Not 9:** formal maths is not near the ceiling. 22/24 is below the 95% exact-answer target, and its lower bound of 74%
  is far below the 90% pooled bound. It is a single group of 24. Solaceo's own mechanism (Lean-error
  feedback) gave **no gain** over equal-budget blind retries, so the gain comes from sampling, not from a
  Solaceo component.
- **Not 10:** the Phase 2 gate needs the exact-answer target met for deduction **and** formal maths separately,
  on two disjoint groups.

## What would move it

- **9:** formal maths at or near 95% on two disjoint frozen groups, with regressions measured. The other route is a Solaceo
  mechanism that beats blind retries with a paired gain on miniF2F.
- **10:** that, plus the pooled lower bound of at least 90%, zero interventions and reproducible receipts.

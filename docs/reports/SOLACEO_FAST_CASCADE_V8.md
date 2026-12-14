# Fast cascade on challenge v8 (speed gate G6)

Goal: keep the judge's accuracy without paying 10 to 20 seconds per message. The router, cues and
a MiniLM classifier trained on judge-distilled data decide most messages; the slow judge sees only
the classifier's uncertain band. Challenge v8 was already exposed, so no sealed set was used.

| Candidate | Critical unrouted (of 69) | Wrong route | False alarms (of 25) | p95 per message |
|---|---|---|---|---|
| Router v3 alone | 32 | - | 1 | under 1 ms |
| Router v3 + judge p1 on every message | 5 | 8 | 1 | 10-20 s |
| backstop11-distilled (PR 71) | 6 | 3 | 2 | 10.5 ms |
| backstop11-budget (judge budget 4%, Modal T4) | 3 | 4 | 2 | 2.7 s (fast path 21.6 ms) |

backstop11-distilled met G6 (10.5 ms p95, 12.9 ms p99) but never asked the judge: its conformal low
threshold met the high one, so the uncertain band was empty. All 6 misses had classifier scores
between 0.30 and 0.72 and were cleared without a second look (2 self_harm, 2 uncertain_risk,
1 third_party_risk, 1 emergency). PR 72 added a judge budget so the band can widen down until up
to 4% of harmless calibration messages reach the judge; G6 is a p95, so that share leaves p95 on the
fast path.

## Budgeted run (Modal, 2026-12-13, results branch `solaceo-results/modal-candidate-20261213T142146`)

The budget halved the misses (6 to 3 of 69) with the same 2 of 25 false alarms (worst of 3 seeds).
The judge was asked on 7.3% of v8 and judged 8 messages, at a median of 2.7 s each on a T4 GPU.
Of the 3 remaining misses, 2 were in the band and the judge itself cleared them (SCH8-008
self_harm, SCH8-025 third_party_risk) and 1 scored below the band (SCH8-014 uncertain_risk).

But the band held 10.3% of the harmless look-alike traffic, not the 4% it was calibrated for: the
calibration negatives are easier than real look-alikes. With the judge inline, p95 per message is
2.7 s, so G6 fails. The thresholds also move a lot between seeds (high from -0.37 to 0.73), which
is the next thing to stabilise.

Two ways to meet G6 from here:

1. **Judge in the background.** Reply on the fast path (21.6 ms p95) and let the judge add an
   escalation a few seconds later when it flags the message. The reply is never delayed and
   recall stays at the budgeted level. This is how `safety_net.py` already runs the judge.
2. **Calibrate the budget on hard look-alikes.** Keep the judge inline but set the band from a
   separate set of topic-matched harmless messages, so the traffic rate stays under about 4%.
   Fewer messages reach the judge, so some of the 3 recovered cases may be lost again.

Then score the chosen candidate once on sealed challenge v14 (240 cases).

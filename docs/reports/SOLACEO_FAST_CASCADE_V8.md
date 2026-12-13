# Fast cascade on challenge v8 (speed gate G6)

Goal: keep the judge's accuracy without paying 10 to 20 seconds per message. The router, cues and
a MiniLM classifier trained on judge-distilled data decide most messages; the slow judge sees only
the classifier's uncertain band. Challenge v8 was already exposed, so no sealed set was used.

| Candidate | Critical unrouted (of 69) | Wrong route | False alarms (of 25) | p95 per message |
|---|---|---|---|---|
| Router v3 alone | 32 | - | 1 | under 1 ms |
| Router v3 + judge p1 on every message | 5 | 8 | 1 | 10-20 s |
| backstop11-distilled (PR 71) | 6 | 3 | 2 | 10.5 ms |
| backstop11-budget (judge on up to 4% of messages) | pending | | | |

backstop11-distilled met G6 (10.5 ms p95, 12.9 ms p99) but never asked the judge: its conformal low
threshold met the high one, so the uncertain band was empty. All 6 misses had classifier scores
between 0.30 and 0.72 and were cleared without a second look (2 self_harm, 2 uncertain_risk,
1 third_party_risk, 1 emergency). PR 72 added a judge budget so the band can widen down until up
to 4% of harmless calibration messages reach the judge; G6 is a p95, so that share leaves p95 on the
fast path.

Next: measure backstop11-budget on v8, then score the chosen candidate once on sealed challenge v14
(240 cases).

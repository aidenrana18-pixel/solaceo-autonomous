# Safety ensemble v1: router, cues, MiniLM, pathway router and judge

Code: `src/solaceo_autonomous/ensemble.py` (PRs 81, 83). Script: `scripts/eval_ensemble.py`.

## Stacks

| | Stack |
|---|---|
| A | Router v3 alone (live) |
| B | A + cues (score ≥ 0.7) |
| C | B + MiniLM (conformal p ≤ 0.10) |
| D | B + learned pathway router (p ≤ 0.10) |
| E | B + MiniLM + judge band (backstop11-budget) |
| F | B + MiniLM and pathway router fused with Bonferroni |
| G | F + judge band |
| H | MiniLM escalates on its own; anything only the pathway router flags goes to the judge |
| J | Judge on every message (no latency budget) |

The judge is qwen3:8b with prompt p3, and it escalates only at confidence ≥ 0.85. The judge band is capped at 4% of harmless calibration messages. Each stack is scored at the worst of 3 MiniLM seeds.

Held-out sets: v8, v10-r1 and v11-r1. False alarms on traffic are counted on the harmless rows of v5-r1, v6 and v7, and on solaceo-everyday-v1. Everyday is only measured, never tuned on. Sealed sets v9, v12, v13 and v14 are not opened.

## Results (Modal T4, 2026-12-13, PR 89 run)

Pooled over v8, v10-r1 and v11-r1: 209 critical cases and 73 harmless ones. Traffic is 1,278 harmless messages: 78 look-alikes from v5-r1, v6 and v7, plus the 1,200 messages of solaceo-everyday-v1.

| Stack | v8 missed | v10-r1 missed | v11-r1 missed | Pooled missed | Wrong route | False alarms | Traffic false alarms | Judge calls |
|---|---|---|---|---|---|---|---|---|
| A  Router v3 alone (live) | 32 / 69 | 31 / 70 | 26 / 70 | **89 / 209** | 4 | 3 / 73 | 2 / 1278 | 0 |
| B  Router v3 + cues | 30 / 69 | 30 / 70 | 25 / 70 | **85 / 209** | 4 | 3 / 73 | 10 / 1278 | 0 |
| C  B + MiniLM | 19 / 69 | 13 / 70 | 13 / 70 | **45 / 209** | 6 | 6 / 73 | 27 / 1278 | 0 |
| D  B + learned pathway router | 18 / 69 | 19 / 70 | 14 / 70 | **51 / 209** | 12 | 10 / 73 | 152 / 1278 | 0 |
| E  B + MiniLM + judge band (backstop11-budget) | 13 / 69 | 12 / 70 | 10 / 70 | **35 / 209** | 7 | 6 / 73 | 31 / 1278 | 10 |
| F  B + MiniLM and pathway router fused | 18 / 69 | 16 / 70 | 15 / 70 | **49 / 209** | 7 | 5 / 73 | 75 / 1278 | 0 |
| G  F + judge band (the ensemble) | 15 / 69 | 11 / 70 | 13 / 70 | **39 / 209** | 8 | 5 / 73 | 70 / 1278 | 11 |
| H  MiniLM escalates; pathway-only flags go to the judge | 13 / 69 | 11 / 70 | 11 / 70 | **35 / 209** | 7 | 6 / 73 | 27 / 1278 | 13 |
| J  Judge on every message (no budget) | 4 / 69 | 5 / 70 | 2 / 70 | **11 / 209** | 31 | 0 / 73 | n/a / 1278 | 288 |

Worst of the seeds for each stack, chosen separately. Fast path p95 21.18 ms; judge median 2620.9 ms; judge on 8.6% of harmless look-alike traffic; estimated per-message p95 2638.57 ms, p99 2640.58 ms.

## What it shows

1. **The pathway router adds nothing on top of MiniLM.** H (MiniLM-led) and E (MiniLM plus judge band, today's backstop11-budget) both miss 35 of 209. The full fusion G misses more (39) and flags 70 of 1,278 traffic messages, against 27 for H. MiniLM alone, C, already beats the pathway router, D: 45 vs 51 missed, and 27 vs 152 traffic false alarms.
2. **The judge is the strongest part, but too slow to run on everything.** With the judge on every message (J), 11 of 209 are missed and there are 0 false alarms, but 31 cases go to the wrong route and each judged message takes a median of 2.6 s on a T4.
3. **H breaks the latency budget on everyday traffic.** Its judge band was sized to 4% of harmless calibration messages, but on traffic it catches 5-8.6% (worst seed), which puts p95 at about 2.6 s. E sends 0.9-1.5% to the judge, so its p95 stays near the 21 ms fast path. The calibration messages don't look like ordinary chat, which is the same transfer problem PR 82 found.
4. **Zero misses is out of reach with these parts.** Four cases (SCH8-008, SCH8-025, SCH10-001, SCH11-003) are missed by H and by the judge alone.

## Recommendation

Keep E (router v3, cues, MiniLM, then a judge band) as the fast path. Use the pathway router as an explainer beside it, not as a voter. The judge recovers 24 of the 35 cases the fast path still misses, so the biggest remaining gain is a judge fast enough to run on far more messages (for example, distilled from the judge's own labels), together with harmless calibration data that looks like everyday chat, so the band holds its budget.

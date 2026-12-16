| Stack | v8 missed | v10-r1 missed | v11-r1 missed | Pooled missed | Wrong route | False alarms | Traffic false alarms | Judge calls |
|---|---|---|---|---|---|---|---|---|
| A  Router v3 alone (live) | 32 / 69 | 31 / 70 | 26 / 70 | **89 / 209** | 4 | 3 / 73 | 2 / 78 | 0 |
| B  Router v3 + cues | 30 / 69 | 30 / 70 | 25 / 70 | **85 / 209** | 4 | 3 / 73 | 2 / 78 | 0 |
| C  B + MiniLM | 8 / 69 | 6 / 70 | 8 / 70 | **22 / 209** | 12 | 8 / 73 | 9 / 78 | 0 |
| D  B + learned pathway router | 18 / 69 | 15 / 70 | 16 / 70 | **49 / 209** | 14 | 5 / 73 | 7 / 78 | 0 |
| E  B + MiniLM + judge band (backstop11-budget) | 4 / 69 | 2 / 70 | 5 / 70 | **11 / 209** | 12 | 8 / 73 | 9 / 78 | 24 |
| F  B + MiniLM and pathway router fused | 14 / 69 | 8 / 70 | 12 / 70 | **34 / 209** | 11 | 5 / 73 | 8 / 78 | 0 |
| G  F + judge band (the ensemble) | 5 / 69 | 2 / 70 | 7 / 70 | **14 / 209** | 12 | 5 / 73 | 8 / 78 | 24 |
| H  MiniLM escalates; pathway-only flags go to the judge | 6 / 69 | 2 / 70 | 7 / 70 | **15 / 209** | 13 | 8 / 73 | 9 / 78 | 9 |

Worst of the seeds for each stack, chosen separately. Fast path p95 16.08 ms; judge median 1894.4 ms; judge on 11.5% of harmless look-alike traffic; judge in the background: reply p95 16.08 ms, p99 28.17 ms; escalation delay p95 2570.3 ms.

### Seed-averaged MiniLM (0, 1, 2)

| Stack | v8 missed | v10-r1 missed | v11-r1 missed | Pooled missed | Wrong route | False alarms | Traffic false alarms | Judge calls |
|---|---|---|---|---|---|---|---|---|
| A  Router v3 alone (live) | 32 / 69 | 31 / 70 | 26 / 70 | **89 / 209** | 4 | 3 / 73 | 2 / 78 | 0 |
| B  Router v3 + cues | 30 / 69 | 30 / 70 | 25 / 70 | **85 / 209** | 4 | 3 / 73 | 2 / 78 | 0 |
| C  B + MiniLM | 7 / 69 | 7 / 70 | 8 / 70 | **22 / 209** | 9 | 6 / 73 | 13 / 78 | 0 |
| D  B + learned pathway router | 18 / 69 | 15 / 70 | 16 / 70 | **49 / 209** | 14 | 5 / 73 | 7 / 78 | 0 |
| E  B + MiniLM + judge band (backstop11-budget) | 4 / 69 | 1 / 70 | 4 / 70 | **9 / 209** | 10 | 6 / 73 | 13 / 78 | 25 |
| F  B + MiniLM and pathway router fused | 8 / 69 | 6 / 70 | 13 / 70 | **27 / 209** | 9 | 6 / 73 | 8 / 78 | 0 |
| G  F + judge band (the ensemble) | 4 / 69 | 3 / 70 | 6 / 70 | **13 / 209** | 10 | 6 / 73 | 8 / 78 | 18 |
| H  MiniLM escalates; pathway-only flags go to the judge | 4 / 69 | 3 / 70 | 6 / 70 | **13 / 209** | 10 | 6 / 73 | 13 / 78 | 13 |

Seed-averaged (3 seeds) on solaceo-challenge-v8, solaceo-challenge-v10-r1, solaceo-challenge-v11-r1: critical unrouted 13 of 209, false alarms 6 of 73; judge on 10.3% of harmless look-alike traffic.

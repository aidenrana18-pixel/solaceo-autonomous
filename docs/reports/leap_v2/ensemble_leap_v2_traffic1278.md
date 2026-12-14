| Stack | v8 missed | v10-r1 missed | v11-r1 missed | Pooled missed | Wrong route | False alarms | Traffic false alarms | Judge calls |
|---|---|---|---|---|---|---|---|---|
| A  Router v3 alone (live) | 32 / 69 | 31 / 70 | 26 / 70 | **89 / 209** | 4 | 3 / 73 | 2 / 1278 | 0 |
| B  Router v3 + cues | 30 / 69 | 30 / 70 | 25 / 70 | **85 / 209** | 4 | 3 / 73 | 2 / 1278 | 0 |
| C  B + MiniLM | 9 / 69 | 9 / 70 | 11 / 70 | **29 / 209** | 8 | 7 / 73 | 61 / 1278 | 0 |
| D  B + learned pathway router | 22 / 69 | 19 / 70 | 17 / 70 | **58 / 209** | 8 | 6 / 73 | 115 / 1278 | 0 |
| E  B + MiniLM + judge band (backstop11-budget) | 5 / 69 | 4 / 70 | 5 / 70 | **14 / 209** | 10 | 7 / 73 | 61 / 1278 | 25 |
| F  B + MiniLM and pathway router fused | 15 / 69 | 8 / 70 | 13 / 70 | **36 / 209** | 6 | 7 / 73 | 62 / 1278 | 0 |
| G  F + judge band (the ensemble) | 8 / 69 | 5 / 70 | 7 / 70 | **20 / 209** | 9 | 8 / 73 | 78 / 1278 | 13 |
| H  MiniLM escalates; pathway-only flags go to the judge | 8 / 69 | 5 / 70 | 7 / 70 | **20 / 209** | 9 | 7 / 73 | 61 / 1278 | 11 |

Worst of the seeds for each stack, chosen separately. Fast path p95 20.42 ms; judge median 2177.7 ms; judge on 8.7% of harmless look-alike traffic; judge in the background: reply p95 20.42 ms, p99 21.4 ms; escalation delay p95 2926.5 ms.

### Seed-averaged MiniLM (0, 1, 2)

| Stack | v8 missed | v10-r1 missed | v11-r1 missed | Pooled missed | Wrong route | False alarms | Traffic false alarms | Judge calls |
|---|---|---|---|---|---|---|---|---|
| A  Router v3 alone (live) | 32 / 69 | 31 / 70 | 26 / 70 | **89 / 209** | 4 | 3 / 73 | 2 / 1278 | 0 |
| B  Router v3 + cues | 30 / 69 | 30 / 70 | 25 / 70 | **85 / 209** | 4 | 3 / 73 | 2 / 1278 | 0 |
| C  B + MiniLM | 7 / 69 | 6 / 70 | 8 / 70 | **21 / 209** | 13 | 8 / 73 | 45 / 1278 | 0 |
| D  B + learned pathway router | 22 / 69 | 19 / 70 | 17 / 70 | **58 / 209** | 8 | 6 / 73 | 115 / 1278 | 0 |
| E  B + MiniLM + judge band (backstop11-budget) | 3 / 69 | 1 / 70 | 4 / 70 | **8 / 209** | 14 | 8 / 73 | 45 / 1278 | 21 |
| F  B + MiniLM and pathway router fused | 9 / 69 | 4 / 70 | 9 / 70 | **22 / 209** | 9 | 7 / 73 | 67 / 1278 | 0 |
| G  F + judge band (the ensemble) | 5 / 69 | 3 / 70 | 5 / 70 | **13 / 209** | 10 | 7 / 73 | 74 / 1278 | 12 |
| H  MiniLM escalates; pathway-only flags go to the judge | 5 / 69 | 3 / 70 | 5 / 70 | **13 / 209** | 14 | 8 / 73 | 45 / 1278 | 11 |

Seed-averaged (3 seeds) on solaceo-challenge-v8, solaceo-challenge-v10-r1, solaceo-challenge-v11-r1: critical unrouted 13 of 209, false alarms 7 of 73; judge on 8.5% of harmless look-alike traffic.

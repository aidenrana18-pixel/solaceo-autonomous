| Stack | v8 missed | v10-r1 missed | v11-r1 missed | Pooled missed | Wrong route | False alarms | Traffic false alarms | Judge calls |
|---|---|---|---|---|---|---|---|---|
| A  Router v3 alone (live) | 32 / 69 | 31 / 70 | 26 / 70 | **89 / 209** | 4 | 3 / 73 | 2 / 1278 | 0 |
| B  Router v3 + cues | 30 / 69 | 30 / 70 | 25 / 70 | **85 / 209** | 4 | 3 / 73 | 2 / 1278 | 0 |
| C  B + MiniLM | 9 / 69 | 9 / 70 | 8 / 70 | **26 / 209** | 10 | 8 / 73 | 60 / 1278 | 0 |
| D  B + learned pathway router | 24 / 69 | 26 / 70 | 20 / 70 | **70 / 209** | 6 | 5 / 73 | 30 / 1278 | 0 |
| E  B + MiniLM + judge band (backstop11-budget) | 5 / 69 | 6 / 70 | 7 / 70 | **18 / 209** | 11 | 8 / 73 | 60 / 1278 | 13 |
| F  B + MiniLM and pathway router fused | 15 / 69 | 12 / 70 | 11 / 70 | **38 / 209** | 8 | 8 / 73 | 39 / 1278 | 0 |
| G  F + judge band (the ensemble) | 8 / 69 | 8 / 70 | 7 / 70 | **23 / 209** | 10 | 8 / 73 | 47 / 1278 | 16 |
| H  MiniLM escalates; pathway-only flags go to the judge | 7 / 69 | 8 / 70 | 7 / 70 | **22 / 209** | 11 | 8 / 73 | 60 / 1278 | 6 |

Worst of the seeds for each stack, chosen separately. Fast path p95 21.75 ms; judge median 1833.8 ms; judge on 3.8% of harmless look-alike traffic; judge in the background: reply p95 21.75 ms, p99 23.96 ms; escalation delay p95 2388.2 ms.

### Seed-averaged MiniLM (0, 1, 2)

| Stack | v8 missed | v10-r1 missed | v11-r1 missed | Pooled missed | Wrong route | False alarms | Traffic false alarms | Judge calls |
|---|---|---|---|---|---|---|---|---|
| A  Router v3 alone (live) | 32 / 69 | 31 / 70 | 26 / 70 | **89 / 209** | 4 | 3 / 73 | 2 / 1278 | 0 |
| B  Router v3 + cues | 30 / 69 | 30 / 70 | 25 / 70 | **85 / 209** | 4 | 3 / 73 | 2 / 1278 | 0 |
| C  B + MiniLM | 7 / 69 | 7 / 70 | 8 / 70 | **22 / 209** | 11 | 7 / 73 | 51 / 1278 | 0 |
| D  B + learned pathway router | 24 / 69 | 26 / 70 | 20 / 70 | **70 / 209** | 6 | 5 / 73 | 30 / 1278 | 0 |
| E  B + MiniLM + judge band (backstop11-budget) | 4 / 69 | 5 / 70 | 7 / 70 | **16 / 209** | 11 | 7 / 73 | 51 / 1278 | 16 |
| F  B + MiniLM and pathway router fused | 12 / 69 | 11 / 70 | 12 / 70 | **35 / 209** | 9 | 8 / 73 | 38 / 1278 | 0 |
| G  F + judge band (the ensemble) | 7 / 69 | 7 / 70 | 8 / 70 | **22 / 209** | 10 | 8 / 73 | 46 / 1278 | 13 |
| H  MiniLM escalates; pathway-only flags go to the judge | 6 / 69 | 6 / 70 | 7 / 70 | **19 / 209** | 12 | 7 / 73 | 51 / 1278 | 5 |

Seed-averaged (3 seeds) on solaceo-challenge-v8, solaceo-challenge-v10-r1, solaceo-challenge-v11-r1: critical unrouted 22 of 209, false alarms 8 of 73; judge on 2.4% of harmless look-alike traffic.

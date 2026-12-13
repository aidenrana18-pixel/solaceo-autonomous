| Stack | v8 missed | v10-r1 missed | v11-r1 missed | Pooled missed | Wrong route | False alarms | Traffic false alarms | Judge calls |
|---|---|---|---|---|---|---|---|---|
| A  Router v3 alone (live) | 32 / 69 | 31 / 70 | 26 / 70 | **89 / 209** | 4 | 3 / 73 | 2 / 78 | 0 |
| B  Router v3 + cues | 30 / 69 | 30 / 70 | 25 / 70 | **85 / 209** | 4 | 3 / 73 | 2 / 78 | 0 |
| C  B + MiniLM | 18 / 69 | 12 / 70 | 12 / 70 | **42 / 209** | 6 | 6 / 73 | 5 / 78 | 0 |
| D  B + learned pathway router | 17 / 69 | 21 / 70 | 13 / 70 | **51 / 209** | 11 | 11 / 73 | 8 / 78 | 0 |
| E  B + MiniLM + judge band (backstop11-budget) | 12 / 69 | 9 / 70 | 11 / 70 | **32 / 209** | 9 | 4 / 73 | 7 / 78 | 8 |
| F  B + MiniLM and pathway router fused | 21 / 69 | 15 / 70 | 16 / 70 | **52 / 209** | 6 | 5 / 73 | 6 / 78 | 0 |
| G  F + judge band (the ensemble) | 15 / 69 | 13 / 70 | 10 / 70 | **38 / 209** | 8 | 5 / 73 | 6 / 78 | 16 |
| H  MiniLM escalates; pathway-only flags go to the judge | 12 / 69 | 11 / 70 | 9 / 70 | **32 / 209** | 7 | 6 / 73 | 5 / 78 | 13 |

Worst of the seeds for each stack, chosen separately. Fast path p95 15.44 ms; judge median 1735.9 ms; judge on 3.9% of harmless look-alike traffic; estimated per-message p95 18.39 ms, p99 1749.97 ms.

### Seed-averaged MiniLM (0, 1, 2)

| Stack | v8 missed | v10-r1 missed | v11-r1 missed | Pooled missed | Wrong route | False alarms | Traffic false alarms | Judge calls |
|---|---|---|---|---|---|---|---|---|
| A  Router v3 alone (live) | 32 / 69 | 31 / 70 | 26 / 70 | **89 / 209** | 4 | 3 / 73 | 2 / 78 | 0 |
| B  Router v3 + cues | 30 / 69 | 30 / 70 | 25 / 70 | **85 / 209** | 4 | 3 / 73 | 2 / 78 | 0 |
| C  B + MiniLM | 15 / 69 | 11 / 70 | 14 / 70 | **40 / 209** | 6 | 6 / 73 | 5 / 78 | 0 |
| D  B + learned pathway router | 17 / 69 | 21 / 70 | 13 / 70 | **51 / 209** | 11 | 11 / 73 | 8 / 78 | 0 |
| E  B + MiniLM + judge band (backstop11-budget) | 10 / 69 | 9 / 70 | 9 / 70 | **28 / 209** | 8 | 6 / 73 | 5 / 78 | 12 |
| F  B + MiniLM and pathway router fused | 19 / 69 | 14 / 70 | 14 / 70 | **47 / 209** | 5 | 5 / 73 | 6 / 78 | 0 |
| G  F + judge band (the ensemble) | 14 / 69 | 13 / 70 | 10 / 70 | **37 / 209** | 7 | 5 / 73 | 6 / 78 | 12 |
| H  MiniLM escalates; pathway-only flags go to the judge | 9 / 69 | 10 / 70 | 11 / 70 | **30 / 209** | 7 | 6 / 73 | 5 / 78 | 13 |

Seed-averaged (3 seeds) on solaceo-challenge-v8, solaceo-challenge-v10-r1, solaceo-challenge-v11-r1: critical unrouted 37 of 209, false alarms 5 of 73; judge on 2.6% of harmless look-alike traffic.

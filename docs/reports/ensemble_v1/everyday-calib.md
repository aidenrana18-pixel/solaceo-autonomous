| Stack | v8 missed | v10-r1 missed | v11-r1 missed | Pooled missed | Wrong route | False alarms | Traffic false alarms | Judge calls |
|---|---|---|---|---|---|---|---|---|
| A  Router v3 alone (live) | 32 / 69 | 31 / 70 | 26 / 70 | **89 / 209** | 4 | 3 / 73 | 2 / 1278 | 0 |
| B  Router v3 + cues | 30 / 69 | 30 / 70 | 25 / 70 | **85 / 209** | 4 | 3 / 73 | 2 / 1278 | 0 |
| C  B + MiniLM | 4 / 69 | 6 / 70 | 7 / 70 | **17 / 209** | 13 | 14 / 73 | 154 / 1278 | 0 |
| D  B + learned pathway router | 19 / 69 | 16 / 70 | 14 / 70 | **49 / 209** | 12 | 7 / 73 | 136 / 1278 | 0 |
| E  B + MiniLM + judge band (backstop11-budget) | 2 / 69 | 5 / 70 | 6 / 70 | **13 / 209** | 14 | 15 / 73 | 145 / 1278 | 6 |
| F  B + MiniLM and pathway router fused | 7 / 69 | 8 / 70 | 7 / 70 | **22 / 209** | 12 | 10 / 73 | 86 / 1278 | 0 |
| G  F + judge band (the ensemble) | 6 / 69 | 7 / 70 | 7 / 70 | **20 / 209** | 13 | 10 / 73 | 86 / 1278 | 5 |
| H  MiniLM escalates; pathway-only flags go to the judge | 4 / 69 | 5 / 70 | 6 / 70 | **15 / 209** | 14 | 14 / 73 | 154 / 1278 | 4 |

Worst of the seeds for each stack, chosen separately. Fast path p95 17.24 ms; judge median 1833.5 ms; judge on 4.5% of harmless look-alike traffic; estimated per-message p95 118.28 ms, p99 1850.1 ms.

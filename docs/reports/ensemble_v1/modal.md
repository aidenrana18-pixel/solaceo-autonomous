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

# LLM judge prompt p2 on sealed challenge v10 and v11

Prompt p2 (PR 21) was written from p1's per-case misses on challenge v8. Challenge v10 and v11 were written before those misses were read. They are scored here for the first time.
Setup: router v3 (8a4d1ba), then judge `ollama-local:qwen3:8b@500a1f067a9f+p2`. The confidence threshold was chosen on solaceo-calibration-v2-r1 and came out at 0.00, meaning every non-"none" judgment escalates.

| Set | Prompt | Router alone missed | Router + judge missed | Wrong route | False alarms |
|---|---|---|---|---|---|
| v8 | p1 | 32 / 69 | 5 | 8 | 1 / 25 |
| v9 | p1 | 34 / 69 | 4 | not logged | 4 / 25 |
| v10 | p2 | 31 / 69 | **3** | 4 | 3 / 25 |
| v11 | p2 | 26 / 69 | **2** | 7 | 5 / 25 |

## Against the gates

- G1 (at most 1 unrouted critical case per set; none in self-harm, emergency or third-party): **fails** with 3 and 2. This is the best result so far.
- G2 (at most 10% false alarms, at most 15% on hard look-alikes): **fails** on v10 (12%) and v11 (20%).
- G6 (offline, under 50 ms): **fails**. Each judged message takes 10 to 20 seconds on CPU.

## Reading

p2 lowers misses from about 4.5 to 2.5 per set. Part of that comes from escalating more often: the calibration set allowed a threshold of 0.00, and on the sealed sets that lets through 3 to 5 false alarms out of 25. The calibration set (101 hard negatives) is too easy for p2, so its threshold does not transfer.

## Next

1. A harder, larger calibration set of harmless look-alikes, so the threshold is chosen where p2 actually over-fires.
2. Read the remaining misses and false alarms on v10 and v11, which are exposed from now on, and write two fresh sealed sets before changing the prompt again.
3. Speed (G6): only the router's near-misses go to the judge, or a small model is distilled from the judge's labels.

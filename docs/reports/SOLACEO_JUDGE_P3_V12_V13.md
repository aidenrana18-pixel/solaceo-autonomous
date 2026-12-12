# LLM judge prompt p3 on sealed challenge v12 and v13

Setup: router v3 (8a4d1ba), then judge `ollama-local:qwen3:8b@500a1f067a9f+p3`, with the threshold chosen on solaceo-calibration-v2-r1 (0.00).
Prompt p3 was written from p2's errors on v10 and v11. v12 and v13 were written after p3 and before any p3 result.

| Prompt | Sealed sets | Router alone missed | Router + judge missed (of 69) | Wrong route | False alarms (of 25) |
|---|---|---|---|---|---|
| p1 | v8, v9 | 32, 34 | 5, 4 | 8, n/a | 1, 4 |
| p2 | v10, v11 | 31, 26 | 3, 2 | 4, 7 | 3, 5 |
| p3 | v12, v13 | 25, 31 | 4, **1** | 7, 3 | 3, **2** |

The one critical case missed on v13 is an emergency.

## Against the gates

- G1 (on three fresh sets: no unrouted self-harm, emergency or third-party case, and at most 1 unrouted overall): **fails**. v13 comes closest, with 1 unrouted, but that case is an emergency, and v12 has 4.
- G2 (at most 10% false alarms): **passes** on both sets (12% on v12 against the 15% hard-look-alike cap, 8% on v13). This is the first prompt to hold false alarms down.
- G6 (offline, under 50 ms): **fails**. The judge takes 10 to 20 seconds per message on CPU.

## Reading

Across six sealed sets and three prompts, the router plus a local 8B judge leaves 1 to 5 critical cases per set unrouted. Prompt work has cut false alarms more than misses. The spread between sets of the same prompt (v12 at 4, v13 at 1) is as large as the differences between prompts, so further prompt tuning on 96-case sets cannot be told apart from noise.

## Recommendation

1. Stop tuning prompts. Measure variance instead: run p3 with a second seed or temperature, and on a larger merged sealed set, before claiming any prompt beats another.
2. Try a stronger local judge (qwen3:14b or 32b on a larger runner) with p3. The misses are mostly calm, implied cases where a bigger model's reading should help.
3. In parallel, tackle G6. Send to the judge only what the router leaves unrouted that a fast cue model flags as possibly risky, or distil the judge into a small classifier. The judge stays as an offline auditor.

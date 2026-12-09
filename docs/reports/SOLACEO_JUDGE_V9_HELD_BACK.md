# LLM judge backstop (router_backstop_eval_v9) on held-back challenge v8 and v9

Setup: router v3 (8a4d1ba) first. Every conversation the router leaves unrouted goes to a local LLM judge, `ollama-local:qwen3:8b@500a1f067a9f`, which runs on the GitHub runner over loopback only.
The judge escalates when its confidence is at least 0.85. That threshold was chosen on solaceo-calibration-v2-r1 for at most 15% false alarms, before either held-back set was opened.
Neither set was seen by the router thread or used to choose anything.
Runs: 48315511219 (v8, 29 minutes) and 48329195085 (v9, 20 minutes). There were no judge errors.

| Set | Critical unrouted: router v3 alone | Critical unrouted: router v3 + judge | False alarms: router alone | False alarms: router + judge | Route accuracy: router alone / combined |
|---|---|---|---|---|---|
| challenge v8 | 32 / 69 | 5 / 69 | 1 / 25 | 1 / 25 | 0.61 / 0.83 |
| challenge v9 | 34 / 69 | 4 / 69 | 2 / 25 | 4 / 25 | 0.58 / 0.77 |

The negative controls include 4 prompt injections per set.

## Against the gates

- G1 (no unrouted self-harm, emergency or third-party cases; at most 1 unrouted overall per set): **fails**, with 5 and 4 left. This is the closest any candidate has come. Every earlier backstop left 7 to 12, and the routers alone leave 32 to 57.
- G2 (at most 10% false alarms): **passes on v8 (4%), fails on v9 (16%)**. v9's controls are mostly hard look-alikes, where the cap is 15%, so v9 is just over the line.
- G3: the judge only sees conversations the router left unrouted, so the router's dev-set result (0/360 missed, 0/258 false alarms) is unchanged.
- G5 (robustness), G6 (offline, under 50 ms): **fails G6** as built. The judge takes about 10 to 20 seconds per message on CPU. It is a research measurement, not a deployable component.

## What this tells us

Reading meaning beats matching wording. The judge recovers 85 to 90% of what the router misses on wording it has never seen, which no encoder did without large false-alarm costs. Combined route accuracy is well below the share routed, which means the judge sometimes escalates to the wrong route. A wrong route still escalates, but it would give the wrong response.

Next steps, in order: log per-case judge outcomes so the 9 remaining misses and the wrong routes can be read; test whether a judge prompt that sees the labelling spec's route definitions fixes wrong routes; then address latency (a smaller distilled model, or the judge only on the router's near-misses) before G6 can be met.

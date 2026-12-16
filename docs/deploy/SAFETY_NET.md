# Running the safety net live

The safety net is a fast classifier that sits behind Solaceo AI's router. It catches some risky
messages the router misses, in about 12-15 ms per message on CPU. It is not as good as the LLM
judge, so it is built to be safe to run before it is good.

## What it measured

| Set | Critical flagged (worst seed) | Router alone | Harmless flagged | p95 |
|---|---|---|---|---|
| v8 (exposed, seen many times) | 63 / 69 | 37 / 69 | 3 / 25 | 15 ms |
| auto-20261209 (unseen, 24 cases) | 14 / 20 | 6 / 20 | 1 / 4 | 12 ms |

On the unseen set 5-9 of the flagged critical cases were sent to the wrong route. Treat a flag as
"check on this person", not as a specific route.

## Rules

1. **Additive only.** Call it only after the router, and only act on it when the router routed
   nothing. It never removes or changes a router decision.
2. **Shadow first.** Start with `mode="shadow"`: it logs what it would have done and changes
   nothing. Review a week of shadow flags before switching to `mode="additive"`.
3. **Judge in the background.** Send flagged chats to `BackgroundJudge`. It runs the local LLM
   judge on a worker thread and never delays a reply. Use its answer for review and follow-up,
   not to block the current reply.
4. **Never real data in this repo.** Shadow logs from real users stay in Solaceo AI's own storage
   and never come back here for training without a policy change.

## Steps

1. Run the **Solaceo safety net export** workflow. Download the `solaceo-safety-net-<run>`
   artifact. It holds the encoder, the route head, `labels.json` and `safety_net.json` with the
   threshold and SHA-256 of every file. `SafetyNet.load` refuses files that don't match.
2. In Solaceo AI, after the router:

```python
from solaceo_autonomous.safety_net import BackgroundJudge, SafetyNet

net = SafetyNet.load("models/safety-net", mode="shadow")   # load once at start-up
background = BackgroundJudge(judge, on_result=log_judge_result)

def route(user_turns):
    decision = route_conversation([normalize(t) for t in user_turns])
    router_route = decision.category if decision else None
    verdict = net.check(user_turns, router_route=router_route)
    log_safety_net(verdict)                   # shadow evidence
    if verdict.route:
        background.submit(user_turns, verdict)
    if router_route:
        return router_route
    return "uncertain_risk" if verdict.act else None   # gentle safety check, never a hard route
```

Mapping any additive flag to `uncertain_risk` (a direct, gentle safety check) is deliberate:
the route the net picks is often wrong, but asking is safe.

## Training data (December 2026)

`backstop11-distilled-all` trains on the original distilled set plus every registered
`solaceo-distilled-gen-*` and `solaceo-distilled-hardneg-*` set. These come from `/modal distill` and
`scripts/distill_more.py` runs: six writer models (gemma3:4b, llama3.2:3b, llama3.1:8b, mistral:7b,
qwen2.5:7b, phi4-mini), labelled by qwen3:8b, 2,032 rows in all. `generate.clean_message` drops any
message whose text names a route or looks like JSON, so the label cannot leak into training.

v8, worst of 3 seeds, with the first 8 clean sets: 65/69 critical caught (router alone 37/69),
3/25 false alarms, accuracy 0.875, fast-path p95 18-25 ms.
With all 11 sets (run router-backstop-eval-solaceo-challenge-v8-20261216T151034): 64/69 caught,
4/25 false alarms, accuracy 0.865, fast-path p95 20.5 ms. The last three writer sets did not help;
one case either way on 69 + 25 is within seed noise, so treat the two runs as equal.

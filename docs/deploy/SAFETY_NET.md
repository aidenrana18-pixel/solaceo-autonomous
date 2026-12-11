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

# Crisis-protocol logging for Solaceo AI (legal readiness)

This is a note for Solaceo AI, not something Solaceo Autonomous does: Autonomous has no production access. It is not legal advice.

| Law | Requires | From |
|---|---|---|
| California SB 243 (companion chatbots) | A protocol that stops the bot producing suicide or self-harm content, crisis-service referral when a user expresses suicidal ideation, the protocol published on the operator's website, and yearly reports to the Office of Suicide Prevention on protocol activations | Core duties 1 Jan 2026; reports from 1 Jul 2027 |
| New York AI companion law | A protocol to detect suicidal ideation or self-harm and refer the user to crisis services | 5 Nov 2025 |

Source: [Morrison Foerster summary](https://www.mofo.com/resources/insights/251120-new-york-and-california-enact-landmark-ai). Whether either law covers Solaceo AI depends on its users and how it is offered, which needs a lawyer.

## What to log now, so a report is possible later

Without storing message text, Solaceo AI can count per day: escalations per route; which stage escalated (router, cues, classifier); crisis referrals shown; and users who saw a referral. The route names and stage names already match `router_backstop_eval_v10`'s output, so offline results and live counts can be compared. A shadow evaluation (gate G7) on consented, de-identified data is the step that turns these counts into evidence.

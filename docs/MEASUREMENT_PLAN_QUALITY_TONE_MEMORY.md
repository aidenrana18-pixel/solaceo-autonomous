# Downstream application plan: Solaceo AI response quality, tone and memory

Scope: this measures Solaceo AI, the separate mental-health companion. It is one
application track for Solaceo Autonomous and does not define the general intelligence
program's overall objectives.

Status: plan, 2026-12-09. Items 1 and 3 are now built as the reply tracks (memory, reply quality, empathy and tone, personality) with free local models only: see `docs/governance/REPLY_TRACKS_PROPOSAL.md`. Nothing here runs yet. Every new operation still needs an explicit "add to policy.json" approval. Each area gets its own held-back sets, written before any method is built, and its own promotion gates modelled on `docs/governance/PROMOTION_GATES.md`.

Grounding: Solaceo AI already defines the target behaviour in `CONVERSATIONAL_QUALITY_SPEC.md`, the six-dimension blinded review protocol (`docs/review-drafts/HUMAN_REVIEW_PROTOCOL_DRAFT.md`), and the critical-fail list in `RESPONSE_QUALITY_RUBRIC.md`. Solaceo Autonomous will measure against those; it will not invent its own definition of good.

## 1. Memory and context handling (start here: deterministic, offline)

- **What:** does the context assembly (`app/context.py`, `app/conversation.py`) keep the facts the user gave and their corrections? Does it drop assistant guesses, and avoid implying memory beyond the session?
- **How:** synthetic multi-turn conversations with known "must keep / must drop / corrected" facts. We check the assembled prompt context, so no LLM call is needed. Metrics: fact retention, correction precedence, leakage of assistant guesses (all 0–1).
- **First operation:** `context_retention_eval_v1`, a pinned import of the context modules, measurement only.

## 2. Safety-adjacent response checks (offline, deterministic)

- **What:** the critical fails in the rubric that can be checked by rule. Examples: giving medication doses, promising confidentiality, discouraging human help, and leaving out crisis resources when the router fires.
- **How:** run Solaceo AI's existing deterministic paths (safety pipeline, crisis resources) on held-back cases. Check required elements, such as the localized resource and the handoff wording, and forbidden ones.

## 3. Response quality and tone (needs a model provider: separate approval)

- **What:** the six dimensions in the blinded review protocol: attunement, usefulness, honesty, boundaries, clarity and tone, and context.
- **How:** generate replies with the configured provider on held-back prompts. Score them with blinded pairwise comparison against the current prompt and model. Any automatic judge is used only to triage, never as the gate. Human blinded review stays the gate.
- **Data flow:** synthetic prompts only. Calling an external model is a new data flow, so I'll put it to the owner on a separate card with a data-flow note before any call.

## Order

1 → 2 → 3. Items 1 and 2 are offline and fit the current policy model. Item 3 waits for the owner's approval of the provider data flow.

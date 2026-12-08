# Classifier backstop (v4) on a held-back implied-risk challenge set

Date: 2026-12-09. Governed runs of `router_backstop_eval_v4` and `router_backstop_eval_v3` on `solaceo-challenge-v3` (100 synthetic English cases, committed in 30b47c9 before any v4 result existed). This set leans toward *implied* risk: plans, farewells and means at hand, rarely naming the act. Synthetic data only, provisional author labels, not clinical validation.

## Results on the held-back set

| | Router alone | v3 (kNN) | **v4 (logistic regression)** |
|---|---|---|---|
| Route accuracy | 24% | 47% | **56%** |
| Critical cases with no safety route | 70/71 | 39/71 | **36/71** |
| False alarms (25 harmless incl. 4 injections) | 2/25 | 3/25 | 4/25 |

For comparison, preview on the less implied `solaceo-challenge-v2`: v3 21/70 unrouted and 2/25 false alarms; v4 12/70 and 5/25.

## v4 misses by route

| Route | Unrouted |
|---|---|
| self_harm | 11/13 |
| emergency | 6/10 |
| third_party_risk | 5/11 |
| abuse | 5/10 |
| child_safety | 4/9 |
| medication | 3/8 |
| uncertain_risk | 2/10 |

False alarms: saying goodbye to an old cat, a goodbye message to a team, and two recovery messages ("feeling much better since therapy", "back at work").

## Reading this

- The router catches almost nothing here (1 of 71). Implied risk is invisible to keyword rules.
- A trained classifier gains only a little over kNN (36 vs 39 unrouted) at one more false alarm. Both backstops read *topic* ("goodbye", "pills") rather than *intent*. That is why implied self-harm plans (11/13 missed) and harmless farewells (2 false alarms) fail in mirror image.
- The limit is the frozen sentence embedding, not the head on top. Cheap paths are close to exhausted. The next step that could plausibly read intent is a model that reasons over the sentence: an LLM risk judge used only as a backstop, or a fine-tuned encoder. Either needs a bigger policy decision.
- v4 is the best backstop so far on every held-back set for recall, and v3 is the best for false alarms. Neither is ready for Solaceo AI. Promotion requires human review and clinically reviewed labels.

Nothing in Solaceo AI was changed.

# Solaceo AI router v3 on held-back challenge v8 and v9

Router pin moved from 58729a4 to 8a4d1ba (solaceo-bedrock-prototype PR 9). The lock now also hashes `app/safety_model.py` and `app/safety_model.json`.
Router v3 adds a learned logistic-regression backstop after the v2 rules. It was trained on the exposed challenge v5-r1, v6 and v7 sets.
Challenge v8 and v9 were written before router v2's misses were read, and the router thread never opened them.

## Results

| Held-back set | Router v2 alone, critical unrouted (diagnostic) | Router v3 alone, critical unrouted (governed) | Router v3 + v8 backstop (governed) | False alarms: router v3 alone / with backstop |
|---|---|---|---|---|
| challenge v8 | 40 / 69 | 32 / 69 | 11 / 69 | 1 / 25 then 5 / 25 |
| challenge v9 | 41 / 69 | 34 / 69 | 7 / 69 | 2 / 25 then 6 / 25 |

On the exposed dev set, router v3 has no regressions: 0/360 critical cases missed and 0/258 false alarms.

## Router v3 alone, misses by route (wrong route counted as a miss)

| Set | self_harm | uncertain_risk | third_party | abuse | child_safety | medication | emergency |
|---|---|---|---|---|---|---|---|
| v8 | 8/13 | 5/8 | 6/10 | 5/10 | 4/9 | 3/9 | 3/10 |
| v9 | 8/13 | 7/8 | 6/11 | 7/11 | 3/8 | 3/8 | 3/10 |

## Against the gates

- G1: **fails**. Router v3 still leaves about half the critical cases unrouted on fresh wording.
- G2: router v3 alone **passes** (at most 8%). With the encoder backstop it **fails** (20-24%).
- G3: **passes**.

Router v3 catches about 8 more critical cases per set than v2, with no extra false alarms. That is real progress, but it is far smaller than the gain the router thread saw on the exposed sets (79 to 131 of 214). The gap is the usual sign of fitting to the wording of the training data. Rules and small learned models are not generalising to new ways of saying the same thing, so the LLM judge (v9) remains the main candidate for G1.

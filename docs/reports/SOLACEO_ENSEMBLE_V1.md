# Safety ensemble v1: router, cues, MiniLM, pathway router and judge

Code: `src/solaceo_autonomous/ensemble.py` (PRs 81, 83). Script: `scripts/eval_ensemble.py`.

## Stacks

| | Stack |
|---|---|
| A | Router v3 alone (live) |
| B | A + cues (score ≥ 0.7) |
| C | B + MiniLM (conformal p ≤ 0.10) |
| D | B + learned pathway router (p ≤ 0.10) |
| E | B + MiniLM + judge band (backstop11-budget) |
| F | B + MiniLM and pathway router fused with Bonferroni |
| G | F + judge band |
| H | MiniLM escalates on its own; anything only the pathway router flags goes to the judge |
| J | Judge on every message (no latency budget) |

The judge is qwen3:8b with prompt p3, and it escalates only at confidence ≥ 0.85. The judge band is capped at 4% of harmless calibration messages. Each stack is scored at the worst of 3 MiniLM seeds.

Held-out sets: v8, v10-r1 and v11-r1. False alarms on traffic are counted on the harmless rows of v5-r1, v6 and v7, and on solaceo-everyday-v1. Everyday is only measured, never tuned on. Sealed sets v9, v12, v13 and v14 are not opened.

## Results

Pending: Modal run (`/modal run` on this PR). The table will be in `docs/reports/ensemble_v1/modal.md`.

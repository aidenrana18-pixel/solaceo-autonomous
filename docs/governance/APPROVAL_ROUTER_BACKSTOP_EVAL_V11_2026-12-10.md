# Governance approval record: router_backstop_eval_v11

Date: 2026-12-10 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve, merge and run on v8" on "Add router_backstop_eval_v11 to policy.json, merge PR 28 and run it on v8?").

## Approved changes

- **Operation `router_backstop_eval_v11`** (`src/solaceo_autonomous/backstop_v11.py`): v10's fast path (router, then cues, then fine-tuned MiniLM, seeds 0 to 2). The local LLM judge (Ollama, loopback only) is asked only when the classifier's score falls between two conformal thresholds. The low threshold is set so that about 90% of critical cases in `solaceo-calibration-v2-r1` and `solaceo-calibration-v1-r1` score above it. The high threshold allows at most 10% expected false alarms. The judge escalates at confidence >= 0.85. Wall limit: 5400 seconds.
- **Merge of PR 28** and the `backstop11` option in `solaceo-candidate-eval.yml`.

## Constraints

- Measurement only. No text goes to a third-party API, and Solaceo AI is not modified.
- The first run is on `solaceo-challenge-v8`, which is already exposed: development evidence, not G1 evidence.
- All other policy fields are unchanged.

## Resulting policy

`policy.json` SHA-256 after this change: `82c04557e892688ad9c5e528fcb1a1f4db12a9586fb9eb80dec6d7f0cfa38bbb`

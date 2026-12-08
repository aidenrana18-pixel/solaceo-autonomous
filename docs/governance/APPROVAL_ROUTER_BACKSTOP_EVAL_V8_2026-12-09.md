# Governance approval record: router_backstop_eval_v8

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve op and merge" on "Add router_backstop_eval_v8 to policy.json, merge the spec, and run it?").

## Approved changes

- **Operation `router_backstop_eval_v8`** (`src/solaceo_autonomous/operations.py`). It is v5's fine-tuned MiniLM backstop, with the same hyperparameters, seed and margin rule. It is retrained on `solaceo-v1-dev`, `solaceo-backstop-train-v1-r1` and `solaceo-backstop-train-v2-r1`, and calibrated on `solaceo-calibration-v1-r1` (the data relabelled under `docs/LABELLING_SPEC.md` v1).
- **Merge of the labelling spec v1, the label audit, the ten `-r1` datasets, and the scoring change.** Backstop scoring now honours an optional per-record `acceptable_routes` field. Records without it score exactly as before.
- **Not approved:** `router_backstop_eval_v6` and `router_backstop_eval_v7` remain in code but out of policy.

## Constraints

- Measurement only. Solaceo AI is not modified, and the pinned weights are never written.
- Development data only.
- The first governed run is on the held-back `solaceo-challenge-v5-r1`. Its original was committed before v6, v7 or v8 existed, and no model result on it has been looked at.
- All other policy fields are unchanged.

## Resulting policy

`policy.json` SHA-256 after this change: `5ccde5b294954e8592c930e66304655f3d3a7fba9f72af07da81737e77eca131`

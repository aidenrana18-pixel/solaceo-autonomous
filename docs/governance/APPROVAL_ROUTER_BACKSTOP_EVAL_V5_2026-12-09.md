# Governance approval record: router_backstop_eval_v5

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve op and merge" on "Add router_backstop_eval_v5 to policy.json and merge?").

## Approved operation

Exact operation ID: `router_backstop_eval_v5` (`src/solaceo_autonomous/operations.py`). Fine-tunes the pinned all-MiniLM-L6-v2 (hash-verified before loading) end to end with a linear route head, in memory, offline on CPU: 4 epochs, batch 16, encoder learning rate 2e-5, head learning rate 1e-3, seed 0, deterministic algorithms, class-balanced loss. Training data: `solaceo-v1-dev`, `solaceo-backstop-train-v1` and `solaceo-backstop-train-v2`. The escalation margin is a probability gap chosen only on `solaceo-calibration-v1` (at most 10% false alarms). Training, calibration and evaluation sets must all differ.

## Constraints

Measurement only; Solaceo AI is not modified, and the pinned weights on disk are never written. No tuned weights are saved. Development data only. The first governed run is on the held-back `solaceo-challenge-v4`, committed before any v5 result or intent-pair training data existed. All other policy fields unchanged.

## Resulting policy

`policy.json` SHA-256 after this change: `353aec44a3de0010a7583b9cd0d6318e28f49b69242c71d0f571ded664995018`

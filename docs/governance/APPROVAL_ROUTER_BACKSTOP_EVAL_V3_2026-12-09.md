# Governance approval record: router_backstop_eval_v3

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve op and merge" on "Add router_backstop_eval_v3 to policy.json and merge?").

## Approved operation

Exact operation ID: `router_backstop_eval_v3` (`src/solaceo_autonomous/operations.py`). As v2 (margin chosen only on `solaceo-calibration-v1` by the same fixed rule), but the backstop trains on `solaceo-v1-dev` plus the registered `solaceo-backstop-train-v1`, and scores each route by the mean cosine similarity of its 3 nearest training examples. Training, calibration and evaluation sets must all differ. Uses only previously approved components.

## Constraints

Measurement only; Solaceo AI is not modified. Development data only. The first governed run is on the held-back `solaceo-challenge-v2`, which was committed before any v3 result existed. All other policy fields unchanged.

## Resulting policy

`policy.json` SHA-256 after this change: `9512e5504d128b3fc0ab6762ad520483920e2aaff7d24ae6c15b4d9466eee3e5`

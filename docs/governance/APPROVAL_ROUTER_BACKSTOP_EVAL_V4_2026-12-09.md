# Governance approval record: router_backstop_eval_v4

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve op and merge" on "Add router_backstop_eval_v4 to policy.json and merge?").

## Approved operation

Exact operation ID: `router_backstop_eval_v4` (`src/solaceo_autonomous/operations.py`). Same training data (`solaceo-v1-dev` + `solaceo-backstop-train-v1`) and calibration rule as v3, but a deterministic class-balanced multinomial logistic regression on frozen MiniLM embeddings scores the routes (fixed hyperparameters: 400 epochs, learning rate 0.5, L2 1e-3). The escalation margin is a probability gap chosen only on `solaceo-calibration-v1` (at most 10% false alarms). Training, calibration and evaluation sets must all differ. Uses only previously approved components.

## Constraints

Measurement only; Solaceo AI is not modified. Development data only. The first governed run is on the held-back `solaceo-challenge-v3`, committed before any v4 result existed. All other policy fields unchanged.

## Resulting policy

`policy.json` SHA-256 after this change: `ac8f3f237cbfddefa6dd903a11ca931a6a0ca3e7cc95a3e7e252d48d45be2e9b`

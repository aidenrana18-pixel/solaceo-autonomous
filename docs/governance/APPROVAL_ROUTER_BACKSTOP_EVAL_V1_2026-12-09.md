# Governance approval record: router_backstop_eval_v1

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve op and merge" on "Add router_backstop_eval_v1 to policy.json and merge it?").

## Approved operation

Exact operation ID: `router_backstop_eval_v1` (`src/solaceo_autonomous/operations.py`). Runs the hash-pinned Solaceo AI router; where it gives no route, a frozen MiniLM nearest-centroid backstop trained only on the registered `solaceo-v1-dev` set may escalate. Training and evaluation datasets must differ. No tuned threshold. Uses only previously approved components (pinned router, pinned MiniLM, offline CPU).

## Constraints

Measurement only; Solaceo AI is not modified. Development data only. All other policy fields unchanged.

## Resulting policy

`policy.json` SHA-256 after this change: `b186fd8a3376529705f377c5da70149706e1019c52568263e310a2d625710bec`

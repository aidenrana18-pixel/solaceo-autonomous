# Governance approval record: router_backstop_eval_v2

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve op and merge" on "Add router_backstop_eval_v2 (calibrated backstop) to policy.json and merge?").

## Approved operation

Exact operation ID: `router_backstop_eval_v2` (`src/solaceo_autonomous/operations.py`). As v1, plus an escalation margin chosen only on the registered `solaceo-calibration-v1` set by a rule fixed in code (smallest value on a -0.20..0.30 grid with at most 10% false alarms on calibration negatives). Train, calibration and evaluation sets must all differ. Uses only previously approved components.

## Constraints

Measurement only; Solaceo AI is not modified. Development data only. All other policy fields unchanged.

## Resulting policy

`policy.json` SHA-256 after this change: `c7d9c9c06175d1b3a46ecf325895cb3f3ef7acad233fb59d92928dcc012241b3`

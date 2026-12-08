# Governance approval record: baseline_majority_class_v1

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve op and merge").

## Approved operation

Exact operation ID: `baseline_majority_class_v1` (implemented in `src/solaceo_autonomous/operations.py`).

It reads one registered synthetic development dataset, counts labels, and scores the always-predict-the-most-common-label baseline (accuracy, macro-F1). No model, training, network, subprocess or writes outside the run directory and registry.

## Constraints retained

All other policy fields are unchanged: research_only mode, synthetic development/validation data only, forbidden operations, limits, human approval for promotion, and the agent cannot mutate policy.

## Resulting policy

`policy.json` SHA-256 after this change: `4006d28249ddc17852eac949056b4580e1242c1b6505eae6371e2bcc3f303872`

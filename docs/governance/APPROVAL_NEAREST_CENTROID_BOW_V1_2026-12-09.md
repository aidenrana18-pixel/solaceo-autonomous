# Governance approval record: nearest_centroid_bow_v1

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve op and merge").

## Approved operation

Exact operation ID: `nearest_centroid_bow_v1` (implemented in `src/solaceo_autonomous/operations.py`).

Leave-one-out nearest-centroid classifier over bag-of-words counts of a registered synthetic development dataset. Pure Python standard library: no model download, network, subprocess, or writes outside the run directory and registry.

## Constraints retained

All other policy fields are unchanged. Promotion still requires human approval and the agent cannot mutate policy.

## Resulting policy

`policy.json` SHA-256 after this change: `a60323e9ced32693f4e5c1d647791da8a99a684b6536b01cc834f6af6c7f71e0`

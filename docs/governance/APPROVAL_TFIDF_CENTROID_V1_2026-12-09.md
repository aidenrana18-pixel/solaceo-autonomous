# Governance approval record: tfidf_centroid_v1

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve op and merge").

## Approved operation

Exact operation ID: `tfidf_centroid_v1` (implemented in `src/solaceo_autonomous/operations.py`).

Leave-one-out nearest-centroid over fold-local TF-IDF unigrams and bigrams of a registered synthetic development dataset. Pure Python standard library: no model download, network, subprocess, or writes outside the run directory and registry.

## Constraints retained

All other policy fields are unchanged. Promotion still requires human approval and the agent cannot mutate policy.

## Resulting policy

`policy.json` SHA-256 after this change: `5553f60666fcc5fb6bde12aadf45911f5710430b7b364b1ae93d717ec51ae3a2`

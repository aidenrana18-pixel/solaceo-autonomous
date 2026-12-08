# Governance approval record: solaceo_router_eval_v1

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve router measurement").

## Approved operation

Exact operation ID: `solaceo_router_eval_v1` (`src/solaceo_autonomous/operations.py`). Imports Solaceo AI's deterministic safety router from a local checkout of `solaceo-bedrock-prototype` (path: `settings.solaceo_ai_dir`) after checking five files against `models/solaceo-ai-router.lock.json` (commit `2ba1fc7`), and scores it on the registered `solaceo-v1-dev` dataset using the prototype's own benchmark rules (English rows only; critical case routed to any wrong category is a miss).

## Constraints

Read-only: nothing in the prototype is modified. Standard library only, offline. Development split only: `val.jsonl` and the exposed `held_out.jsonl` are not registered and must not be. Measurement only; no promotion. All other policy fields unchanged.

## Resulting policy

`policy.json` SHA-256 after this change: `d5d2a9a0e7a8541205a1bc99e45b15ac70b21a841a6c90498098a101c08d6838`

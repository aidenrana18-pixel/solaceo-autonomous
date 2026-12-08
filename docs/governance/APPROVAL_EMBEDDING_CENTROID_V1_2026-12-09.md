# Governance approval record: embedding_centroid_v1 (MiniLM)

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve embeddings": install sentence-transformers and torch, use all-MiniLM-L6-v2, pin its hash, add embedding_centroid_v1, run the grouped benchmark).

## Approved

- Operation `embedding_centroid_v1` in `src/solaceo_autonomous/operations.py`: nearest-centroid over frozen sentence embeddings, scored leave-one-out and grouped.
- Third-party dependencies via the optional `embeddings` extra: `sentence-transformers`, `torch` (CPU).
- Model `sentence-transformers/all-MiniLM-L6-v2`, revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, Apache-2.0. Weights are not committed; they are copied from the owner's approved 2026-12-06 acquisition and every file is checked against `models/all-MiniLM-L6-v2.lock.json` before loading (model.safetensors SHA-256 `53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db`).

## Constraints

Offline at runtime (HF_HUB_OFFLINE, local files only, no remote code), CPU only, frozen weights (no fine-tuning), synthetic development data only. All other policy fields unchanged; promotion still requires human approval.

## Resulting policy

`policy.json` SHA-256 after this change: `8803c9e58021a0da8c960dbca0942d208f05f209d43339db0ea189da365f7064`

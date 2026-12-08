# Governance approval record: hybrid_centroid_v1

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve and merge").

## Approved operation

Exact operation ID: `hybrid_centroid_v1` (`src/solaceo_autonomous/operations.py`): a fixed 0.5/0.5 blend of frozen MiniLM centroid cosine and char 3–4-gram TF-IDF centroid cosine, scored leave-one-out and grouped. Uses only the model and dependencies approved in `APPROVAL_EMBEDDING_CENTROID_V1_2026-12-09.md`, under the same offline, CPU-only, hash-pinned constraints.

## Resulting policy

`policy.json` SHA-256 after this change: `80d039ecb5ae5e21f347bacc6b8e6a0e0509e2a31cc84b7dbdda10c35085572f`

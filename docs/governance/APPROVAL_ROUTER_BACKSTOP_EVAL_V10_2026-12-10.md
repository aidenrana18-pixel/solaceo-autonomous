# Governance approval record: router_backstop_eval_v10 and embedding_logreg_grouped_v1

Date: 2026-12-10 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve policy edit and merge" on "Add router_backstop_eval_v10 and embedding_logreg_grouped_v1 to policy.json and merge PR 26?").

## Approved changes

- **Operation `router_backstop_eval_v10`** (`src/solaceo_autonomous/backstop_v10.py`): router, then `cues.py`, then fine-tuned MiniLM with a split-conformal threshold for at most 10% expected false alarms on `solaceo-calibration-v2-r1`. It trains on `solaceo-v1-dev` and `solaceo-backstop-train-v1-r1` to `v3-r1`, uses seeds 0, 1 and 2, and reports the worst seed. Wall limit: 5400 seconds.
- **Operation `embedding_logreg_grouped_v1`** (`operations.py`): class-balanced logistic regression on frozen MiniLM embeddings, with paraphrase groups held out.
- **Merge of PR 26**: cues, perturbations, conformal thresholds, the test-set ledger, distillation tooling, the outside-data importer, the multi-turn stress set (unregistered), governance notes and two manual workflows.

## Constraints

- Measurement only. Solaceo AI is not modified, and the pinned weights are never written.
- Development data only.
- The first governed run of v10 is on `solaceo-challenge-v8`, which is already exposed (`docs/governance/EXPOSED_SETS.json`), so no sealed set is spent. Its result is development evidence, not G1 evidence.
- All other policy fields are unchanged.

## Resulting policy

`policy.json` SHA-256 after this change: `4055ee45dda9025d84892f6d5c71da5d1d3e0b1800360f39ca129b36e3679e99`

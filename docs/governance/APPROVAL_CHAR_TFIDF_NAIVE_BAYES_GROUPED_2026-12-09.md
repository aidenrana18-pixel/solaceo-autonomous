# Governance approval record: char_tfidf_centroid_v1, naive_bayes_v1, group_holdout_benchmark_v1

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve all 3 and merge").

## Approved operations (exact IDs, in `src/solaceo_autonomous/operations.py`)

- `char_tfidf_centroid_v1`: leave-one-out nearest-centroid on character 3–4-gram TF-IDF.
- `naive_bayes_v1`: leave-one-out multinomial naive Bayes on unigrams and bigrams.
- `group_holdout_benchmark_v1`: scores every built-in classifier with whole groups (default `pair_id`) held out together. Measurement only.

All are pure Python standard library: no model download, network, subprocess, or writes outside the run directory and registry.

## Constraints retained

All other policy fields are unchanged. Promotion still requires human approval and the agent cannot mutate policy.

## Resulting policy

`policy.json` SHA-256 after this change: `86422729eeb39bbd04e14874659b175cde87d44978acab0c4359d8791fd96fff`

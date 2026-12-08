# Knowledge base: verified results

Generated from the hash-verified registry by `python -m solaceo_autonomous.knowledge`. Do not edit by hand.

All results are synthetic development data. *Leave-one-out* holds out one sentence; *grouped* holds out a whole paraphrase group and is the stricter, more honest test. Compare scores only within the same protocol.

Verified runs: 7

## contrastive-dev-v2

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| tfidf-centroid-v1 | 0.703 | 0.709 | `tfidf-centroid-contrastive-dev-v2-20261208T195746` |
| nearest-centroid-bow-v1 | 0.594 | 0.600 | `nearest-centroid-bow-contrastive-dev-v2-20261208T195745` |
| majority-class-v1 | 0.250 | 0.100 | `baseline-contrastive-dev-v2-20261208T195410` |

## contrastive-dev-v3

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| nearest-centroid-bow-v1 | 0.812 | 0.806 | `nearest-centroid-bow-contrastive-dev-v3-20261208T195550` |
| tfidf-centroid-v1 | 0.781 | 0.761 | `tfidf-centroid-contrastive-dev-v3-20261208T195747` |
| majority-class-v1 | 0.250 | 0.100 | `baseline-contrastive-dev-v3-20261208T195410` |

## synthetic-conversation-pairs-v1

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| majority-class-v1 | 0.333 | 0.125 | `baseline-synthetic-conversation-pairs-v1-20261208T195208` |

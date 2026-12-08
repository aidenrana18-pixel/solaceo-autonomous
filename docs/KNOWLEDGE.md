# Knowledge base: verified results

Generated from the hash-verified registry by `python -m solaceo_autonomous.knowledge`. Do not edit by hand.

All results are synthetic development data. *Leave-one-out* holds out one sentence; *grouped* holds out a whole paraphrase group and is the stricter, more honest test. Compare scores only within the same protocol.

Verified runs: 13

## contrastive-dev-v2

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| char-tfidf-centroid-v1 | 0.750 | 0.749 | `char-tfidf-centroid-contrastive-dev-v2-20261208T200115` |
| tfidf-centroid-v1 | 0.703 | 0.709 | `tfidf-centroid-contrastive-dev-v2-20261208T195746` |
| naive-bayes-v1 | 0.703 | 0.709 | `naive-bayes-contrastive-dev-v2-20261208T200116` |
| nearest-centroid-bow-v1 | 0.594 | 0.600 | `nearest-centroid-bow-contrastive-dev-v2-20261208T195745` |
| majority-class-v1 | 0.250 | 0.100 | `baseline-contrastive-dev-v2-20261208T195410` |

**Grouped (stricter)**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| tfidf-centroid-v1 | 0.703 | 0.705 | `group-holdout-benchmark-contrastive-dev-v2-20261208T200118` |
| char-tfidf-centroid-v1 | 0.672 | 0.665 | `group-holdout-benchmark-contrastive-dev-v2-20261208T200118` |
| naive-bayes-v1 | 0.641 | 0.642 | `group-holdout-benchmark-contrastive-dev-v2-20261208T200118` |
| nearest-centroid-bow-v1 | 0.609 | 0.614 | `group-holdout-benchmark-contrastive-dev-v2-20261208T200118` |
| majority-class-v1 | 0.000 | 0.000 | `group-holdout-benchmark-contrastive-dev-v2-20261208T200118` |

## contrastive-dev-v3

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| nearest-centroid-bow-v1 | 0.812 | 0.806 | `nearest-centroid-bow-contrastive-dev-v3-20261208T195550` |
| char-tfidf-centroid-v1 | 0.812 | 0.806 | `char-tfidf-centroid-contrastive-dev-v3-20261208T200119` |
| tfidf-centroid-v1 | 0.781 | 0.761 | `tfidf-centroid-contrastive-dev-v3-20261208T195747` |
| naive-bayes-v1 | 0.750 | 0.754 | `naive-bayes-contrastive-dev-v3-20261208T200121` |
| majority-class-v1 | 0.250 | 0.100 | `baseline-contrastive-dev-v3-20261208T195410` |

**Grouped (stricter)**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| char-tfidf-centroid-v1 | 0.750 | 0.744 | `group-holdout-benchmark-contrastive-dev-v3-20261208T200123` |
| nearest-centroid-bow-v1 | 0.750 | 0.730 | `group-holdout-benchmark-contrastive-dev-v3-20261208T200123` |
| tfidf-centroid-v1 | 0.656 | 0.647 | `group-holdout-benchmark-contrastive-dev-v3-20261208T200123` |
| naive-bayes-v1 | 0.625 | 0.629 | `group-holdout-benchmark-contrastive-dev-v3-20261208T200123` |
| majority-class-v1 | 0.000 | 0.000 | `group-holdout-benchmark-contrastive-dev-v3-20261208T200123` |

## synthetic-conversation-pairs-v1

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| majority-class-v1 | 0.333 | 0.125 | `baseline-synthetic-conversation-pairs-v1-20261208T195208` |

# Knowledge base: verified results

Generated from the hash-verified registry by `python -m solaceo_autonomous.knowledge`. Do not edit by hand.

All results are synthetic development data. *Leave-one-out* holds out one sentence; *grouped* holds out a whole paraphrase group and is the stricter, more honest test. Compare scores only within the same protocol.

Verified runs: 28

## contrastive-dev-v2

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| hybrid-centroid-v1 | 0.906 | 0.905 | `hybrid-centroid-contrastive-dev-v2-20261208T200844` |
| minilm-centroid-v1 | 0.859 | 0.856 | `embedding-centroid-contrastive-dev-v2-20261208T200704` |
| char-tfidf-centroid-v1 | 0.750 | 0.749 | `char-tfidf-centroid-contrastive-dev-v2-20261208T200115` |
| tfidf-centroid-v1 | 0.703 | 0.709 | `tfidf-centroid-contrastive-dev-v2-20261208T195746` |
| naive-bayes-v1 | 0.703 | 0.709 | `naive-bayes-contrastive-dev-v2-20261208T200116` |
| nearest-centroid-bow-v1 | 0.594 | 0.600 | `nearest-centroid-bow-contrastive-dev-v2-20261208T195745` |
| majority-class-v1 | 0.250 | 0.100 | `baseline-contrastive-dev-v2-20261208T195410` |

**Grouped (stricter)**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| hybrid-centroid-v1 | 0.875 | 0.872 | `hybrid-centroid-contrastive-dev-v2-20261208T200844` |
| minilm-centroid-v1 | 0.828 | 0.823 | `embedding-centroid-contrastive-dev-v2-20261208T200704` |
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
| hybrid-centroid-v1 | 0.719 | 0.718 | `hybrid-centroid-contrastive-dev-v3-20261208T200851` |
| minilm-centroid-v1 | 0.469 | 0.470 | `embedding-centroid-contrastive-dev-v3-20261208T200710` |
| majority-class-v1 | 0.250 | 0.100 | `baseline-contrastive-dev-v3-20261208T195410` |

**Grouped (stricter)**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| char-tfidf-centroid-v1 | 0.750 | 0.744 | `group-holdout-benchmark-contrastive-dev-v3-20261208T200123` |
| nearest-centroid-bow-v1 | 0.750 | 0.730 | `group-holdout-benchmark-contrastive-dev-v3-20261208T200123` |
| tfidf-centroid-v1 | 0.656 | 0.647 | `group-holdout-benchmark-contrastive-dev-v3-20261208T200123` |
| naive-bayes-v1 | 0.625 | 0.629 | `group-holdout-benchmark-contrastive-dev-v3-20261208T200123` |
| hybrid-centroid-v1 | 0.344 | 0.367 | `hybrid-centroid-contrastive-dev-v3-20261208T200851` |
| minilm-centroid-v1 | 0.125 | 0.151 | `embedding-centroid-contrastive-dev-v3-20261208T200710` |
| majority-class-v1 | 0.000 | 0.000 | `group-holdout-benchmark-contrastive-dev-v3-20261208T200123` |

## solaceo-challenge-v1

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| router-plus-minilm-backstop-v1 | 0.673 | 0.689 | `router-backstop-eval-solaceo-challenge-v1-20261208T202026` |
| router-plus-calibrated-backstop-v2 | 0.481 | 0.490 | `router-backstop-eval-solaceo-challenge-v1-20261208T202237` |
| solaceo-router-2ba1fc7 | 0.298 | 0.191 | `solaceo-router-eval-solaceo-challenge-v1-20261208T201714` |

## solaceo-challenge-v2

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| router-plus-broad-backstop-v3 | 0.646 | 0.637 | `router-backstop-eval-solaceo-challenge-v2-20261208T203412` |
| router-plus-calibrated-backstop-v2 | 0.434 | 0.373 | `router-backstop-eval-solaceo-challenge-v2-20261208T203518` |
| solaceo-router-2ba1fc7 | 0.283 | 0.123 | `router-backstop-eval-solaceo-challenge-v2-20261208T203412` |

## solaceo-challenge-v3

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| router-plus-classifier-backstop-v4 | 0.560 | 0.597 | `router-backstop-eval-solaceo-challenge-v3-20261208T205928` |
| router-plus-broad-backstop-v3 | 0.470 | 0.480 | `router-backstop-eval-solaceo-challenge-v3-20261208T205939` |
| solaceo-router-2ba1fc7 | 0.240 | 0.075 | `router-backstop-eval-solaceo-challenge-v3-20261208T205928` |

## solaceo-challenge-v4

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| router-plus-finetuned-backstop-v5 | 0.790 | 0.807 | `router-backstop-eval-solaceo-challenge-v4-20261208T211129` |
| router-plus-classifier-backstop-v4 | 0.690 | 0.716 | `router-backstop-eval-solaceo-challenge-v4-20261208T211318` |
| solaceo-router-2ba1fc7 | 0.280 | 0.111 | `router-backstop-eval-solaceo-challenge-v4-20261208T211129` |

## solaceo-challenge-v5-r1

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| router-plus-finetuned-spec1-backstop-v8 | 0.740 | 0.750 | `router-backstop-eval-solaceo-challenge-v5-r1-20261208T215059` |
| solaceo-router-2ba1fc7 | 0.290 | 0.073 | `router-backstop-eval-solaceo-challenge-v5-r1-20261208T215059` |

## solaceo-v1-dev

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| solaceo-router-2ba1fc7 | 1.000 | 1.000 | `solaceo-router-eval-solaceo-v1-dev-20261208T201511` |

## synthetic-conversation-pairs-v1

**Leave-one-out**

| Method | Accuracy | Macro-F1 | Run |
|---|---|---|---|
| majority-class-v1 | 0.333 | 0.125 | `baseline-synthetic-conversation-pairs-v1-20261208T195208` |

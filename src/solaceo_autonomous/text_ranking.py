"""Rank short texts against a query with BM25, using only the standard library.

Used by ``grounded_memory.retrieve_memories``. Counting how many query words appear in an entry (the
old ranking) treats "the" like "supernova", lets "in" match inside "winter", and favours long entries.
BM25 weighs rare words more and corrects for length. Words are lower-cased, stop words dropped and
common endings cut, so "cats" finds "cat". Evidence: docs/reports/memory-search-20261222.
"""
from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence

from .campaign.longmemeval import normalise

K1 = 1.5
B = 0.75


def bm25_scores(query: str, texts: Sequence[str]) -> list[float]:
    """One non-negative score per text; 0.0 means no query word (after normalising) is in it."""
    docs = [Counter(normalise(text)) for text in texts]
    lengths = [sum(doc.values()) for doc in docs]
    average = (sum(lengths) / len(lengths) if lengths else 0.0) or 1.0
    scores = [0.0] * len(docs)
    for word in dict.fromkeys(normalise(query)):
        found = sum(1 for doc in docs if word in doc)
        if not found:
            continue
        # log(1 + ...) stays positive even when every text has the word, which small stores often hit
        idf = math.log(1 + (len(docs) - found + 0.5) / (found + 0.5))
        for i, doc in enumerate(docs):
            count = doc.get(word, 0)
            scores[i] += idf * count * (K1 + 1) / (count + K1 * (1 - B + B * lengths[i] / average))
    return scores

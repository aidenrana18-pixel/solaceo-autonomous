# Research-memory search: BM25 instead of word counts (2026-12-22)

**Result:** on 89 held-out LongMemEval questions, Solaceo's memory search put every needed past session in
its top five for **73 (82%)**, up from **58 (65%)**. 16 questions were gained and 1 lost (p = 0.0003). No model,
no network, $0.

`grounded_memory.retrieve_memories` ranked entries by how many query words appeared in them, anywhere, even
inside other words. It now ranks by BM25 on normalised words (`text_ranking.py`, standard library only).
Which entries a caller may see (scope, kind, expiry, status) is unchanged. Words that differ only by ending
now also match, so a search can return a few more entries than before.

| All evidence in top 5 | Before | After | Official BM25 baseline |
|---|---:|---:|---:|
| Development half (90) | 66 | 80 | 67 |
| Held-out half (89) | 58 | 73 | 67 |

The gain over the official BM25 baseline on the held-out half (8 gained, 2 lost) is not significant (p = 0.11).

Reproduce (about 6 seconds): `python scripts/eval_memory_search.py --data DIR --out docs/reports/memory-search-20261222`

## Limits

- This measures finding the right sessions, not answering questions. It is not a campaign result, so the
  Phase 4 rating stays 7. The campaign track still needs its paid run.
- LongMemEval is about personal chat history. Solaceo's own memory entries are shorter, and no labelled set of
  those exists.
- The held-out half was read twice: once for a prototype using rank_bm25's weights (also 73 of 89), then for the
  shipped code, whose weights stay positive in very small stores. Nothing was tuned between the two.
- The 179 questions used here are now left out of any future LongMemEval campaign (`campaign/longmemeval_seen.py`).
  240 unseen questions remain, exactly what the campaign's default sizes need.

## Tried, not shipped

Adding MiniLM embeddings on the CPU (weights 0.5 word score + 1 embedding, chosen on the development half) reached
77 of 89 held out. That is 6 gained and 2 lost against the word-only version (p = 0.29), not enough to justify
making the memory store depend on a downloaded model. It is worth retesting on more questions.

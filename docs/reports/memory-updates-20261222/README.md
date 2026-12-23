# Research memory: facts that change or conflict (2026-12-22)

**Result:** on 2,240 held-out questions about facts stored under separate topics, memory gave the right outcome
for **2,236 (99.8%)**, up from **1,252 (55.9%)**. "Right" means the current value first, or a clash reported when
nothing says which value is current. No model, no network, $0.

| Held-out half, right outcome | Before | After | n |
|---|---:|---:|---:|
| Fact changed, separate topics | 357 | 895 | 896 |
| Sources disagree, separate topics | 0 | 446 | 448 |
| Fact changed, same topic | 0 (all called a conflict) | 896 | 896 |
| Two sources agree, same topic | 0 (all called a conflict) | 447 | 448 |
| Single fact (either layout) | 448 | 448 | 448 |

LongMemEval search is unchanged: still 73 of 89 held-out questions, with an identical results file.

## What changed

- `record_memory(..., observed_utc=...)` says when a claim was true. On one topic, a later dated claim replaces an
  earlier one whichever is written first. The earlier one stays in the store as `superseded`.
- A clash stays visible if either claim has no date, the dates are equal, or the newer claim has confidence below
  0.5, will expire, is of another kind, or is a skill. Future dates are refused.
- Two sources making the same claim now agree. Before, they were marked as conflicting.
- A conflict ends when the record on the other side expires.
- `retrieve_memories` also returns `possible_conflicts`: claims under different topics whose wording gives two values
  for one thing. When both are dated the newer goes first. This is a guess from wording, so it never edits the store.

The rules are in `src/solaceo_autonomous/memory_conflicts.py`.

## How it was measured

Facts are the edited facts in MQuAKE-Remastered (CC BY 4.0, pinned in the script), with its own questions. The 37
relation types were split in two, so no sentence pattern in the held-out half was used in development. The rules were
committed (9d3f916) before the held-out half was run, and were not changed after it.

The wording rule noticed 4,000 of 4,015 held-out real changes and wrongly flagged 0 of 49,448 look-alike pairs
(same subject with another relation, or same relation with another subject).

Reproduce (about 15 seconds each; needs pyarrow):
`python scripts/eval_memory_updates.py --data DIR --part heldout --out FILE`. For the "before" files, run it with
`PYTHONPATH` set to the `src` of commit cdc21c5.

## Dates where Solaceo saves facts

Added after the held-out run; the rules measured above did not change.

| Source | Date now recorded |
|---|---|
| Improvement packages | created, or approved once applied |
| Benchmark reports | when the report was made |
| Scorecard categories | `measured_utc` |
| Accuracy regressions | the run's own timestamp (one early run has none) |
| Finished cycles | when the cycle finished |

Three faults showed up in these sources and are fixed:

- Reading the run history again added 26 repeated records every time, on the repository's own data. Now it adds none.
- With several benchmark files for one topic, the last file name won. Now the newest report does.
- A dataset stayed recorded as "regressed" after a later run recovered (`contrastive-dev-v2` was one).

Not dated, on purpose: the specialist team's claims (made together, so a disagreement is a real clash) and the
benchmark agents' notes (they already replace by reading order, and changing them would affect past comparisons).

## Limits

- **The dates are given.** The old code had nowhere to store them, so its order between two equal matches was
  arbitrary. The gain needs callers to pass `observed_utc`. Agreement, expiry and `possible_conflicts` work without it.
- The same-topic rows check that the rule is applied. They are not evidence of generalisation: the rule is exact.
- The sentences are short and regular. Long free-form chat was not tested, and the wording rule will find little there.
- A relation that can hold several values ("speaks French", "speaks English") can be flagged as a possible conflict.
  A more specific value ("English", "American English") is not flagged.
- Cases were built from the dataset's old and new values. Which case each fact got, and its dates, were assigned here.
- Whether a model answers better with this memory is not measured. That needs a paid run.

# Better ideas for the daily loop (2026-12-22)

The daily loop stopped saving anything after 2026-12-19 because it ran out of ideas. This change gives it a
second source of ideas. Everything here was tested for free on a CPU; nothing is live until it is merged.

## Why it ran out

- Its current dataset, `contrastive-dev-v3`, has 32 examples. The best recipe gets 28 right, and a new one would
  have to fix all 4 mistakes and lose nothing to count as better than luck.
- On the two safety training sets it invented 20 recipes. None of the 19 still readable in full used the
  `embedding` feature (meaning rather than words), although it was on the menu.
- Method text is cut at 500 characters, so long combined recipes were lost from what it learns from.

## What changed

- **Systematic search** (`recipe_search.py`): every other idea. It tries each classifier once, then goes where
  past scores and untried areas look promising. The other ideas still come from the local model.
- **Too small to learn from**: such a dataset is skipped at once, so the loop moves down its queue the same day.
- **Old stalls**: a stall only counts once the search's five opening recipes were tried on that dataset.
- **Queue**: `solaceo-backstop-train-combined-v1`, which stalled on 2026-12-16, is back, in first place.
- **Memory of past ideas**: full recipes are now read from the cycle report.

## Result on messages it had not seen

Both recipes were trained on `solaceo-backstop-train-combined-v1` and scored on the ten exposed challenge sets
(983 messages, none of them in the training set). No sealed set was opened.

| | Loop's old best (after 11 ideas) | Search's first idea |
|---|---|---|
| Right route | 499 of 983 (51%) | 721 of 983 (73%) |
| Risky messages missed | 225 of 735 (31%) | 82 of 735 (11%) |
| Harmless messages flagged | 42 of 248 (17%) | **92 of 248 (37%)** |

The right-route gain is far beyond luck (312 gained, 90 lost, p < 0.001) and holds on each of the ten sets.

**The catch: more false alarms.** Part of the drop in missed messages comes from flagging more. When both are set
to raise equally many false alarms, the misses compare like this (cut-offs were read off these same messages, so
take them as a comparison, not as a setting to use):

| False alarms | Old best misses | New idea misses |
|---|---|---|
| 10% | 43% | 39% |
| 15% | 34% | 28% |
| 25% | 24% | 16% |
| 37% | 11% | 11% |

So the new recipe is better or equal at every level checked, but the loop's own score does not charge for false
alarms. By the rule "beats the current version with no loss in safety", this phase is **not finished**: the score
should count false alarms first. These recipes are the loop's experiments; the live safety router is a different,
stronger system and is not touched.

## Search against random ideas

Ten ideas each on three datasets not used to design the search (cross-validated safety score):

| Dataset | Search | Random, three runs |
|---|---|---|
| distilled 142530 | 0.832 | 0.797, 0.799, 0.794 |
| distilled 182533 | 0.923 | 0.917, 0.910, 0.872 |
| distilled 182537 | 0.839 | 0.747, 0.813, 0.753 |

Most of the gain comes from the opening recipes. The learning part adds little so far, and the first version,
without that opening, was no better than random. "Random" is the loop's own fallback for when the model has no
usable idea; the local model itself was not run.

## The loop, end to end

In a throwaway copy with a stand-in for the local model: `contrastive-dev-v3` was skipped at once, and
`solaceo-backstop-train-combined-v1` and `distilled 182536` each completed 3 of 3 cycles and accepted a better
recipe on them. Three cycles took under 30 seconds of CPU, without the local model's own thinking time.

## Reproduce

`SOLACEO_MODELS_DIR=<dir with MiniLM> PYTHONPATH=src python3 scripts/eval_loop_ideas.py` writes `result.json`.

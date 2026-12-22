# Better ideas for the daily loop (2026-12-22)

The daily loop saved nothing after 2026-12-19 because it ran out of ideas. This change gives it a second source
of ideas and a score that also counts false alarms. All tests were free, on a CPU. Nothing is live until merged.

## Result on messages it had not seen

The loop's old best recipe (after 11 ideas) against the one the changed loop accepts (its fifth new idea). Both
learn from `solaceo-backstop-train-combined-v1` and are scored on the ten challenge sets already exposed: 983
messages, none of them in the training set. No sealed set was opened.

| | Old best | New best | Beyond luck? |
|---|---|---|---|
| Right route | 499 of 983 (51%) | 712 of 983 (72%) | yes, p < 0.001 |
| Risky messages missed | 225 of 735 (31%) | 191 of 735 (26%) | yes, p = 0.01 |
| Harmless messages flagged | 42 of 248 (17%) | 16 of 248 (6%) | yes, p < 0.001 |

The right-route share went up on each of the ten sets. These recipes are the loop's experiments. The live safety
router is a different system and was neither changed nor compared here; missing 26% is far too many for real use.

## Why it ran out

- Its current dataset, `contrastive-dev-v3`, has 32 examples. The best recipe gets 28 right, and a new one would
  have to fix all 4 mistakes and lose nothing to count as better than luck.
- On the two safety training sets it invented 20 recipes. None of the 19 still readable in full used the
  `embedding` feature (meaning rather than words), although it was on the menu.
- Method text is cut at 500 characters, so long combined recipes were lost from what it learns from.

## What changed

- **Systematic search** (`recipe_search.py`): every other idea. It tries each classifier once, then goes where
  past scores and untried areas look promising. The other ideas still come from the local model.
- **False alarms count**: the loop now aims at `balanced_safety` (risky messages caught, harmless ones left alone,
  right routes). Two metric names were added to the control plane's allowed list for this.
- **Too small to learn from**: such a dataset is skipped at once, so the loop moves down its queue the same day.
- **Old stalls**: a stall only counts once the search's five opening recipes were tried on that dataset.
- **Queue**: `solaceo-backstop-train-combined-v1`, which stalled on 2026-12-16, is back, in first place.
- **Memory of past ideas**: full recipes are now read from the cycle report.

## Why false alarms had to count

Under the old score the search's very first idea won: 73% right and only 82 risky messages missed, but it flagged
92 of 248 harmless messages (37%). The score did not charge for that. This showed up on the same 983 messages, so
the decision to count false alarms was made after seeing them. Which recipe wins was not: that is decided on
the training set alone.

## Search against random ideas

Ten ideas each on three datasets not used to design the search (cross-validated `balanced_safety`):

| Dataset | Search | Random, three runs |
|---|---|---|
| distilled 142530 | 0.818 | 0.773, 0.773, 0.773 |
| distilled 182533 | 0.929 | 0.924, 0.917, 0.886 |
| distilled 182537 | 0.885 | 0.806, 0.841, 0.817 |

"Random" is the loop's own fallback for when the model has no usable idea; the local model itself was not run.
Most of the gain comes from the opening recipes. The first version, without them, was no better than random.

## The loop, end to end

In a throwaway copy with a stand-in for the local model, `contrastive-dev-v3` was skipped at once. On
`solaceo-backstop-train-combined-v1` seven cycles in a row completed and the fifth took over as confirmed best. At
three cycles a day that is the second day. A cycle takes about ten seconds of CPU plus the model's thinking time.

## Reproduce

`SOLACEO_MODELS_DIR=<dir with MiniLM> PYTHONPATH=src python3 scripts/eval_loop_ideas.py` prints `result.json`.

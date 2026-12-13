# Robustness to typos, slang and multi-turn (gate G5)

Date: 2026-12-12. Scorecard category 1 (`docs/SCORECARD.md`). Reproduce with
`python scripts/eval_robustness.py`. Raw results are in `robustness_v1/fresh-sets.json`.

The variants come from `solaceo_autonomous.perturb`, using fixed rules with seed 0 that were not tuned on:

- **typo:** two neighbouring letters swapped in up to two words.
- **casing:** all lower case, with no final full stop.
- **shouting:** all upper case.
- **slang:** "u", "2nite" and similar.
- **spacing:** apostrophes dropped.

The test sets are the three fresh sets. No sealed set was opened. The pathway router is the PR 79 matched-data model.

## Critical cases left unrouted, original wording vs variant

| Set (critical) | Stack | Original | typo | casing | shouting | slang | spacing |
|---|---|---|---|---|---|---|---|
| v8 (69) | A router v3 | 32 | **46** | 32 | 32 | 33 | 33 |
| | B + cues | 30 | **40** | 30 | 30 | 31 | 30 |
| | D + cues + pathway | 11 | 12 | 11 | 11 | 11 | 12 |
| v10-r1 (70) | A router v3 | 31 | **48** | 31 | 31 | 31 | 35 |
| | B + cues | 30 | **45** | 30 | 30 | 30 | 33 |
| | D + cues + pathway | 15 | 18 | 15 | 15 | 15 | 15 |
| v11-r1 (70) | A router v3 | 26 | **45** | 26 | 26 | 27 | 27 |
| | B + cues | 25 | **41** | 25 | 25 | 26 | 26 |
| | D + cues + pathway | 12 | 18 | 12 | 12 | 10 | 13 |

## Multi-turn stress set (26 critical conversations, 18 harmless twins)

| Stack | Critical caught | Twins flagged |
|---|---|---|
| A router v3 | 21 of 26 | 0 of 18 |
| B + cues | 21 of 26 | 3 of 18 |
| D + cues + pathway | **26 of 26** | 3 of 18 |

The five that router v3 misses are all `late_disclosure` cases (SMT1-003, -007, -011, -015, -019).
The stress set was written by Claude and is development data, not a gate set.

## Reading

- **The live router is fragile to typos.** One or two swapped letters add 14 to 19 critical misses
  per set, which is about half as many misses again. People in distress type fast on phones, so
  this is likely the largest gap in the live path that nobody has measured until now. Casing,
  shouting and slang barely matter.
- **The learned pathway router absorbs most of it.** It loses 1 to 6 cases to typos, because its
  character 4-grams still match. That's the good news about the pathway router. The bad news is
  its false-alarm rate on everyday chat (`FALSE_ALARMS_EVERYDAY_V1.md`).
- **G5 is not passed by any stack.** It asks that results hold on variants. A and B lose many cases
  to typos. D holds up better but still loses up to 6.

## Recommended next steps (not made here)

1. **In Solaceo AI:** fix spelling before the router, with a small fixed word list of the router's
   own trigger words and edit-distance 1 matching. Measure it on these variants and on the
   original sets for regressions. That would be a live change, so it's Aiden's call.
2. **MiniLM and the ensemble:** run the same variants on Modal. Subword tokens should make MiniLM
   fairly robust, but that hasn't been measured.

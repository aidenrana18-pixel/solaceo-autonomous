# Typo repair before the router (candidate)

Date: 2026-12-13. Follows `ROBUSTNESS_V1.md`, where one or two swapped letters added 14 to 19
critical misses per fresh set to router v3, the live router.

`src/solaceo_autonomous/spelling.py` repairs a word only when all of these hold:

- It is not a known word, and it has at least 4 letters.
- It is one edit from exactly one risk word of 5 or more letters, or from exactly one risk word of the same length.
- The difference is not a missing or extra last letter, which is usually inflection rather than a typo.

The risk words come from the router's own source plus words found mostly in critical training messages. The known words come from the training and calibration sets (`datasets_authoring/build_spelling_vocab.py`). The router is run on the original text first. The repaired text is only tried when the original routes nothing, so this can add an escalation but never remove one. It uses the standard library only and takes 0.015 ms p95 per message.

## Results (`scripts/eval_robustness.py`, stacks A and A2; data in `robustness_v1/fresh-sets.json`)

| Set | Router v3, original wording | Router v3, typo variant | Router v3 + repair, typo variant | Typo misses recovered |
|---|---|---|---|---|
| v8 (69 critical) | 32 | 46 | 39 | 7 of 14 |
| v10-r1 (70) | 31 | 48 | 38 | 10 of 17 |
| v11-r1 (70) | 26 | 45 | 33 | 12 of 19 |

- **Original wording is unchanged** on all three sets. So are the casing, shouting and slang variants. Spacing variants are unchanged or improve by 1.
- **False alarms:**
  - None added on everyday-v1, whether original, typo or slang (0 of 1,200 each).
  - None added on calibration v1-r1 or v2-r1.
  - None added on the fresh sets' original wording.
  - One added on v10-r1's typo variant, which is the same count as the original wording.
- **It recovers 58% of the misses that typos cause (29 of 50).** The rest are typos in words the router doesn't key on, or two typos in one phrase.

## Exposure

An earlier draft also "repaired" plurals (brothers → brother, poisonings → poisoning) and caused 2 false alarms on v10-r1. Reading those two cases led to the last-letter rule. **So v10-r1 is exposed for this module.** v8 and v11-r1 were not read. Score the module on a fresh set before promoting it.

## To make it live (Aiden's decision)

The router lives in Solaceo AI, so this would be a live change. The smallest port is to copy
`spelling.py` and its vocabulary file next to `app/safety.py`, and route with the original text,
then with the repaired text if the original found nothing, exactly as `wrap_router` does. The
router's own tests must still pass at 666 of 666 (gate G3).

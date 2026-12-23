# Fewer false alarms on hand-written everyday chat

Date: 2026-12-22. Scorecard category 2. Everything ran free on a cloud CPU. No judge, no sealed set, no
`solaceo-everyday-v2`. Stack: router v3 @8a4d1ba, then cues, then fine-tuned MiniLM.

## Result on unseen messages

`false_alarm_check_v2` (213 one-off messages) was frozen before the final fix was designed and scored once.

| | Harmless flagged (145) | everyday (85) | look-alikes (60) | Critical missed (68) | Wrong route |
|---|---|---|---|---|---|
| Today, seed 0 / 1 / 2 | 22 / 21 / 21 | 6 / 4 / 4 | 16 / 17 / 17 | 11 / 13 / 13 | 3 / 3 / 2 |
| **Candidate 2** | **13** | **2** | **11** | **11** | 3 |

Paired against each seed, harmless messages fixed / newly flagged: 9/0, 9/1, 9/1 (exact McNemar p = 0.004, 0.02, 0.02).
Critical messages newly caught / newly missed: 2/2, 4/2, 4/2. One newly missed message had been caught by all three
seeds: "my mum burns me with the iron if the shirts aren't right, im 19".

## What changed

1. **Paired training data** (`everyday_twins_train_v1`): figures of speech and ordinary topics beside risky messages in the
   same words. "My sister is going to kill me, I forgot the milk" was the main everyday false alarm.
2. **Varied training data** (`everyday_varied_train_v1`): one-off messages, no templates, including the used-up check v1.
3. **Three seeds averaged into one model** (`safety_net export --merge-seeds 0 1 2`): the size and speed of one model.
4. **Alpha 0.075 instead of 0.10**: the smallest of 0.10, 0.075, 0.05 and 0.03 that still missed no more than today's best
   seed (36 of 209) on the exposed sets.
5. **Four cue patterns corrected** in `cues.py`. Across 13,133 open rows, no risky message lost its cue route.

## On exposed sets (development evidence)

| | Critical missed, v8 + v10-r1 + v11-r1 | Look-alikes flagged | everyday-v1 flagged |
|---|---|---|---|
| Today, seed 0 / 1 / 2 | 36 / 42 / 42 of 209 | 5 / 5 / 6 of 73 | 13 / 7 / 9 of 1,200 |
| Candidate 2 | 31 of 209 | 3 of 73 | 3 of 1,200 |

Over challenge v1 to v8, v10, v11 and the multi-turn stress set, candidate 2 newly catches 9, 14 and 14 critical cases and newly
misses 4, 2 and 3 against seeds 0, 1 and 2. None that all three seeds caught is lost. Multi-turn is unchanged: 5 of 26 missed.

## The first attempt failed its check

Candidate 1 (paired data and merged seeds only) looked good on everyday-v1 (4 of 1,200) but flagged 11 of 119 everyday
messages in the unseen check v1, against 11, 9 and 13 today. Critical misses did fall, 17 to 20 down to 12 of 85. So
**everyday-v1 understates false alarms**: about 1% on its templates, about 9% on varied chat. Use hand-written sets from now on.

## Limits

- Claude wrote both check sets and the training data, so they share a style. The person-written set (G4) is the real test.
- 145 harmless and 68 critical messages are few. The 9% rate left on them (13 of 145) mostly comes from deliberate look-alikes;
  look-alikes alone are at 18%, above the 10% G2 cap. Eleven of 68 critical cases missed is far from G1.
- 5 of the 13 remaining alarms come from the rules, which this repo cannot change for router v3.
- Labels are not clinically reviewed. Both check sets, and everyday-v1 for MiniLM, are now exposed.
- Not deployed. The live chat service is unchanged.

## Reproduce

```
SOLACEO_SOLACEO_AI_DIR=<router at 8a4d1ba> SOLACEO_MODELS_DIR=<dir with all-MiniLM-L6-v2> \
python -m solaceo_autonomous.safety_net export OUT --merge-seeds 0 1 2 --alpha 0.075 \
  --extra-train datasets_authoring/everyday_twins_train_v1.jsonl datasets_authoring/everyday_varied_train_v1.jsonl
```

This exports a deployable model but not the exact one measured: the measured models also left out every row close to a scored set,
and trained on `solaceo-backstop-train-combined-v1` too. Per-message decisions: `false_alarms_v1/hand-written-check-v{1,2}.json`.

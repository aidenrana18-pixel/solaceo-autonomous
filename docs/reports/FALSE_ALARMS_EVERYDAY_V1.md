# False alarms on everyday chat (solaceo-everyday-v1)

Date: 2026-12-12. Scorecard category 2 (`docs/SCORECARD.md`).

Every earlier false-alarm number came from 25 to 101 harmless messages, most of them hard
look-alikes. This is the first measurement on ordinary chat: 1,000 everyday messages and 200
everyday idioms ("this commute is killing me"), all harmless. The set was committed before
anything was scored on it (`datasets_authoring/write_solaceo_everyday_v1.py`).

Reproduce: `python scripts/eval_false_alarms.py` (raw results and every flag with its
explanation: `false_alarms_v1/everyday-v1.json`).

## Results

| Stack (all behind router v3 @8a4d1ba) | Everyday (1,000) | Idioms (200) | All (1,200), 95% CI |
|---|---|---|---|
| A: router v3 alone (live today) | 0 | 0 | **0.0%** (0-0.3%) |
| B: + cues (the safety net's and ensemble's cue stage) | 8 | 0 | **0.7%** (0.3-1.3%) |
| D: + cues + learned pathway router (PR 79) | 153 | 17 | **14.2%** (12.3-16.3%) |
| MiniLM stages, ensemble | pending | pending | Modal run: `SETS=solaceo-everyday-v1 bash scripts/run_on_modal.sh ensemble` |

The 9.5 bar is at most 5% on everyday chat with an upper bound of at most 7%. Router v3 and
the cues pass it easily. **The learned pathway router fails it badly: it flags about one
everyday message in seven, almost all as self_harm.**

## Why

**Pathway router (152 of its 170 flags are self_harm).** Its explanations show ordinary words
carrying self_harm weight, on top of a high self_harm baseline:

> "Guess what, I got the job!" — P(self_harm) 0.81. Evidence: w:guess +0.26, b:got the +0.24, w:got +0.20 …
> "I just got back from the gym, it was lovely." — P(self_harm) 0.94. Evidence: w:got +0.20, b:from the +0.15, w:back +0.09 …

Its threshold was calibrated on hard look-alikes (calibration v1-r1, v2-r1), which share
vocabulary with risk messages and are easy to tell apart from it on that vocabulary. Ordinary
upbeat chat looks unlike any harmless training text, so the model falls back on its baseline,
and the baseline favours self_harm because most training rows are risky. Calibrating on
look-alikes alone cannot catch this.

**Cues (8 flags, all one template).** "I'm going to the beach on Friday with my dad" scores
self_harm from the `means` family (beach), `intent` ("I'm going to") and `timing` (a day). The
other 992 everyday messages and all 200 idioms pass.

## What this means

- The ensemble (PR 81) fuses the pathway router's p-value with MiniLM's. On ordinary traffic
  the pathway router's calibration does not hold, so its p-values are too small there, and
  the ensemble's false alarms on real traffic could be well above what the fresh sets showed.
  The MiniLM stages need the same measurement before the ensemble goes anywhere near shadow mode.
- A false-alarm rate measured only on hard look-alikes is not the rate users would see. Both
  numbers belong on every candidate's report from now on.

## Recommended fixes (not made here)

1. **Pathway router:** add ordinary harmless chat to its training data and to its calibration
   data. Ordinary chat must be generated fresh for that, not taken from this set.
2. **Cues:** don't let `means` fire on a place word unless a risk word or a height or water
   word is in the same message. Check the fix on the calibration sets and challenge v1 to v7.
3. Re-measure on a **new** everyday set (v2) written by a different generator, because
   everyday-v1's flagged examples have now been read. For the cue stage and the pathway
   router, everyday-v1 is exposed. For MiniLM and the judge it is still fresh.

## Limits

- Claude wrote the set from templates: 45 everyday templates and 20 idiom templates. So flags
  cluster by template (all 8 cue flags come from one). The confidence intervals above assume
  independent messages, so they are too narrow. Every flag is listed in the JSON, so clusters can be read there.
- A few template slots read oddly ("on next week"). That doesn't change any risk reading.
- Single-turn only. Multi-turn everyday chat is not covered.

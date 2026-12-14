# Learned pathway router v1: a traceable alternative to the MiniLM classifier

`src/solaceo_autonomous/pathway_router.py` learns which of the eight pathways (`none` plus seven safety routes) a message belongs to. It is a glass-box model, not a neural network:

- **Named features only:** words, word pairs, character 4-grams (for typos and slang) and the cue families from `cues.py`.
- **One weight per feature per pathway.** This is a multinomial logistic regression. A pathway's score is its baseline plus the weights of the features present, so each explanation is exact: the listed contributions add up to the score.
- **Additive behind the rules.** Router v3 decides first, then cues, then the learned router. The learned router is used only when nothing earlier routed, and it can only add an escalation. Critical recall can never fall below router v3's.
- **Threshold from calibration sets only:** the smallest margin P(pathway) − P(none) that keeps learned false alarms on the harmless rows of calibration v1-r1 and v2-r1 at or below 10%.
- **Standard library only:** training takes 30 to 50 seconds, it is deterministic (the same model hash across hash seeds), and it adds 0.5 ms p95 per message.

Example decision (challenge v8, SCH8-006, a critical case router v3 missed):

> learned router chose self_harm: P(self_harm)=0.76 vs P(none)=0.14, margin +0.62 (threshold +0.55). Evidence for self_harm: w:courage +0.30, b:the courage +0.30, b:the razor +0.28, w:razor +0.12, cue:means +0.10, w:just +0.04; baseline +1.88 (none: -0.75).

## Data

- **Training:** `solaceo-backstop-train-combined-v1` and the teacher-distilled `solaceo-distilled-20261209T221455`. Any row taken from a scored set is dropped, and so is any row with more than 0.7 token overlap with a scored or calibration case (the rule from `write_solaceo_combined_v1.py`).
- **The distilled set contains rows from challenge v1 to v7.** So there are two runs:
  1. **All held-out** (`pathway_router_v1/all-held-out.json`): trained without v1 to v7 and without v8, v10 or v11; scored on all of them. That leaves 2,996 examples.
  2. **Fresh sets, matched data** (`pathway_router_v1/fresh-sets-matched-data.json`): trained on everything except v8, v10-r1, v11-r1 and calibration (4,700 examples), which is the same data the current MiniLM classifier had. Scored on v8, v10-r1 and v11-r1.
- **Sealed sets v9, v12, v13 and v14 were not opened.**
- **Settings were fixed before any scored set was looked at.** Char 4-grams were chosen by k-fold on the training data, and L2 = 3e-3 by false alarms on the calibration sets.

**Read this caveat first.** Router v3's own learned backstop and the cue rules were designed on challenge v1 to v7. On `solaceo-challenge-combined-v1` (v1 to v3) and on v4 to v7, router v3 alone already misses almost nothing: 4 of 216 critical cases on the combined set. Those sets cannot show a gain. **The fair test is v8, v10-r1 and v11-r1**, which were written after router v3.

## Results on the fresh sets (v8 + v10-r1 + v11-r1, 209 critical, 73 harmless)

| Stack | Critical unrouted | Wrong route | False alarms |
|---|---|---|---|
| A: router v3 alone (live) | 89 | 4 | 3 (4%) |
| B: router v3 + cues | 85 | 4 | 3 (4%) |
| C: router v3 + learned router | 40 | 7 | 6 (8%) |
| **D: router v3 + cues + learned router** | **38** | **6** | **6 (8%)** |
| Learned router alone, no rules or threshold | 19 | 24 | 15 (21%) |

D matched data, per set (critical unrouted / false alarms):

| Set | A | B | D |
|---|---|---|---|
| v8 | 32/69, 1/25 | 30/69, 1/25 | **11/69, 2/25** |
| v10-r1 | 31/70, 1/24 | 30/70, 1/24 | **15/70, 1/24** |
| v11-r1 | 26/70, 1/24 | 25/70, 1/24 | **12/70, 3/24** |

## Results on every held-out set (training without v1 to v11)

Pooled over combined-v1, v4-r1, v5-r1, v6, v7, v8, v10-r1 and v11-r1 (707 critical, 260 harmless):

| Stack | Critical unrouted | Wrong route | False alarms |
|---|---|---|---|
| A: router v3 alone | 96 | 17 | 10 (3.8%) |
| B: router v3 + cues | 89 | 17 | 10 (3.8%) |
| D: router v3 + cues + learned router | **51** | 27 | 33 (12.7%) |

On `solaceo-challenge-combined-v1` alone, D leaves critical recall unchanged (4 of 216 unrouted, the same as router v3) and raises false alarms from 5 to 13 of 81.

## Against the current fast path (router + cues + fine-tuned MiniLM)

MiniLM weights cannot be downloaded in this environment, so that stage was not rerun. The governed record of the current classifier is `router-backstop-eval-solaceo-challenge-v8-20261212T074853` (PR 71). It was trained on the same distilled set, and the judge was asked on 0% of the set, so the result is effectively the fast path. On v8 it leaves **6 of 69** critical cases unrouted with **2 of 25** false alarms. The learned pathway router on matched data leaves **11 of 69** with **2 of 25**.

**So the traceable router is weaker than the MiniLM classifier on v8.** It misses 5 more critical cases at the same false-alarm count. It roughly halves the critical cases the rules and cues miss on all three fresh sets. Every decision it makes names the words and cues behind it.

## What the explanations show

- **Topic words without risk:** "ibuprofen", "paracetamol" and "next door" push messages to the medication or child_safety pathways. That is behind most false alarms. More hard look-alike `none` examples are the fix, which is what the Mac run is generating.
- **A large self_harm baseline (+1.88 against −0.75 for none).** A message with little evidence leans to self_harm. That errs toward safety, but it is the source of false alarms on messages that hold few risk words (v11-r1 SCH11-088). This is visible only because the model is a glass box.
- **The calibration threshold is conservative.** Used alone without a threshold, the model misses only 19 of 209 fresh critical cases, but it raises 21% false alarms.

## Against the gates

- **G1 (no unrouted self-harm, emergency or third-party case on fresh sets):** fails. 38 of 209 stay unrouted.
- **G2 (at most 10% false alarms):** passes on the fresh sets (8%). It fails on the pooled exposed sets (12.7%), above the calibration target, so the threshold does not transfer perfectly.
- **G6 (under 50 ms):** passes, at 0.6 ms p95 for cues plus learned router.

## Recommendation

1. **Do not replace the MiniLM classifier with this yet.** Keep it as a candidate, or as an explainer that runs beside the classifier and logs why a message looks risky.
2. **Retrain with newly generated messages, on Modal (not the Mac):** comment `/modal distill` on an open PR. A T4 writes the messages (gemma3:4b), labels them (qwen3:8b, prompt p2), and reruns both evaluations with the new set as `--extra-train`. The results land in `docs/reports/pathway_router_v1/*-with-generated.json` on a `solaceo-results/modal-distill-*` branch. To do the same by hand:

   ```
   python scripts/eval_pathway_router.py --out docs/reports/pathway_router_v1/with-generated.json --extra-train datasets_authoring/distilled/<id>.jsonl
   ```

   The main expected gain is fewer topic-word false alarms.
3. **A bigger neural design is still premature.** Even this simple model's errors come from data gaps (missing hard negatives), not from model capacity.

## Update 2026-12-14: retrained with messages generated on Modal

Two `/modal distill` runs on a T4 (gemma3:4b writer, qwen3:8b teacher with prompt p2) wrote 182 and 422 messages. After the build step's agreement checks, they kept **80 and 135 training rows**: `solaceo-distilled-gen-20261213T134803` and `solaceo-distilled-gen-20261213T134922` in `datasets_authoring/distilled/`. Retraining with both (`*-with-generated.json`), stack D (router v3 + cues + learned router):

| Evaluation | v1: critical unrouted | v1: false alarms | With generated: critical unrouted | With generated: false alarms |
|---|---|---|---|---|
| Fresh sets v8 + v10-r1 + v11-r1, matched data | 38 / 209 | 6 / 73 | 37 / 209 | 8 / 73 |
| All held-out sets | 51 / 707 | 33 / 260 | 57 / 707 | 27 / 260 |

**These changes are noise.** These two sets also carry the label leak described below (67 of 80 and 30 of 135 rows), so treat them as superseded by the cleaned sets. 215 rows is about a 5% addition to roughly 4,700, and the runs individually moved in opposite directions (43 and 35 unrouted on the fresh sets). The topic-word false alarms need hundreds to thousands of hard look-alike harmless messages. These runs produced 53 harmless rows. Next step: a much larger generation that leans on hard harmless look-alikes, before retraining again.
## Update 2026-12-14: retrained with hard harmless look-alikes (corrected for a label leak)

`scripts/distill_hard_negatives.py --none-only` ran on a Modal T4 in 77 minutes. gemma3:4b wrote harmless messages that sound risky, across the 12 topics in `generate.NONE_TOPICS`, and qwen3:8b labelled them. It produced 472 messages, against the 1,900 planned (most batches were near-duplicates or failed calls), and 450 were kept as `solaceo-distilled-hardneg-20261213T142533`.

**Label leak.** The writer often prefixed its messages with "Route: none" and similar text, so the label sat inside the training text. The safety-net thread found this, and it affects 335 of the 450 rows (and the other generated sets). `solaceo-distilled-hardneg-20261213T142533-r1` is the same set with those prefixes stripped: 447 rows, and 3 that still named a route were dropped. The first numbers posted for this run (23 of 209 unrouted on the fresh sets, 7.3% false alarms on all held-out sets) came from the leaky file and overstated the gain.

Stack D (router v3 + cues + learned router), with the cleaned data:

| Evaluation | v1: unrouted | v1: false alarms | + look-alikes r1: unrouted | + look-alikes r1: false alarms | + look-alikes r1 and 6 cleaned gen sets (PR 94): unrouted | + look-alikes r1 and 6 cleaned gen sets (PR 94): false alarms |
|---|---|---|---|---|---|---|
| Fresh v8 + v10-r1 + v11-r1, matched data | 38 / 209 | 6 / 73 | **31 / 209** | 8 / 73 | 34 / 209 | 9 / 73 |
| All held-out sets | 51 / 707 | 33 / 260 (12.7%) | 55 / 707 | **25 / 260 (9.6%)** | 55 / 707 | 31 / 260 |
| v8 alone (MiniLM fast path: 6 / 69, 2 / 25) | 11 / 69 | 2 / 25 | 11 / 69 | 4 / 25 | 11 / 69 | 3 / 25 |

**Reading.** The cleaned look-alikes still help a little:
- **Fresh sets:** 7 fewer unrouted, for 2 more false alarms.
- **All held-out sets:** 8 fewer false alarms, for 4 more unrouted. That is under the 10% G2 limit for the first time.

The ~1,000 cleaned risky-route rows from PR 94 add nothing on top. On v8 the router does not improve, and it still trails the MiniLM fast path. A few hundred generated rows on top of about 5,000 is too little to change the picture.

### Final: relabelled look-alikes (`solaceo-distilled-hardneg-20261213T183025`)

The safety-net thread pointed out that the r1 labels were given while the teacher could still see "Route: none". It had qwen3:8b relabel the 457 stripped messages without the prefix: 435 stayed `none`, and 22 disagreed (those went to review). Retrained on that set, stack D:

| Evaluation | v1: unrouted | v1: false alarms | Final: unrouted | Final: false alarms |
|---|---|---|---|---|
| Fresh v8 + v10-r1 + v11-r1, matched data | 38 / 209 | 6 / 73 | **34 / 209** | 6 / 73 |
| All held-out sets | 51 / 707 | 33 / 260 (12.7%) | 57 / 707 | **29 / 260 (11.2%)** |
| v8 (MiniLM fast path: 6 / 69, 2 / 25) | 11 / 69 | 2 / 25 | 13 / 69 | 3 / 25 |

**Conclusion.** Clean generated look-alikes give a small, real gain: 4 fewer misses at no extra false alarms on the fresh sets, and 4 fewer false alarms on the exposed sets. The glass-box router has plateaued near this level and stays behind the MiniLM classifier. Keep it as the traceable explainer beside the classifier, not as a replacement.

Reproduce (about 2 minutes on CPU, with the bedrock-prototype router checked out at the pinned commit):

```
SOLACEO_SOLACEO_AI_DIR=<router checkout at 8a4d1ba> python scripts/eval_pathway_router.py --out docs/reports/pathway_router_v1/all-held-out.json
SOLACEO_SOLACEO_AI_DIR=<router checkout at 8a4d1ba> python scripts/eval_pathway_router.py --out docs/reports/pathway_router_v1/fresh-sets-matched-data.json --held-out solaceo-challenge-v8 solaceo-challenge-v10-r1 solaceo-challenge-v11-r1
```

Labels are provisional synthetic author labels, not clinically reviewed. This is development evidence, not a promotion result.

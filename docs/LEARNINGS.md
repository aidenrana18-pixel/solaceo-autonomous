# Learnings carried forward

The first entries in Solaceo Autonomous's knowledge base, distilled from the previous work.

## About building the autonomous loop
- Fail-closed by default worked: no cycle ever executed something unauthorised. The cost was that no cycle ever completed. The next version needs a fully working loop on a trivial, safe operation before any real experiment.
- File permissions on the owner's own account are not a security boundary. Isolation needs a separate OS account or managed runner, verified from that account.
- In-process time checks are not limits. Wall clock, CPU, memory and PIDs must be enforced from outside the candidate (watchdog).
- Policy must be owned by a human. Each new operation needs its own approval record (see `reference/GOVERNANCE_APPROVAL_PIVOT_ABLATION_V1_2026-12-08.md`). Note: `policy.json` now differs from the hash in older status docs because that approved operation was added.
- Keep labels on the host. Candidates should only emit predictions; scoring happens outside.

## About research method
- Small synthetic sets get "used up" quickly. Once inspected, a set is development data, not validation.
- Preregister gates and keep sealed holdouts sealed; many reports were careful to say a result was exploratory, and that discipline should stay.
- High abstention can hide weak recall. Report coverage and per-class recall next to cost.

## About the intent-pathway track
- Best result: Gate 3B clean Cell 3, mean 5:1 cost 0.448 vs 0.892 (single-encoder LoRA) and 1.563 (stateless) on 288 synthetic held-out examples; 211 correct, 160 abstentions. Pivot recall weak in some classes (e.g. Travel Explain 0.17).
- Typed evidence with provenance (v1.4) is a traceability layer, not a classifier.
- Gate 4 natural-language evaluation is closed pending authoring QC and independent annotation.

## From the first governed cycles (2026-12-09)
- Every learned method beats the majority floor (0.25) by a wide margin on both contrastive sets; the floor itself is 0 under grouped evaluation, because holding out a same-label pair leaves that label as the minority.
- Leave-one-out flatters: grouped (paraphrase-held-out) scores drop by up to 0.12 (TF-IDF on v3: 0.781 to 0.656). Use grouped scores when choosing methods.
- No single method wins everywhere. Grouped leaders: TF-IDF on v2 (0.703); char n-gram TF-IDF and bag-of-words on v3 (0.750). Naive Bayes trails on both.
- The ladder's +0.1 target was not met by any method beyond the first learned one; pure-Python lexical methods look saturated around 0.70–0.75 grouped. The next gain likely needs semantic representations (embeddings), which require an approved model download.
- Datasets are tiny (32–64 records). Treat every number here as directional.

## From the MiniLM embedding cycles (2026-12-09)
- On contrastive-dev-v2, frozen MiniLM embeddings are the new best: 0.828 grouped (was TF-IDF 0.703) and 0.859 leave-one-out.
- On contrastive-dev-v3 they collapse: 0.125 grouped, 0.469 leave-one-out, below every lexical method. v3 is scenario-matched (each scenario has all four strategies), so general-purpose embeddings cluster by *topic* (the deadline, the move) rather than by *what the person wants* (listening, a plan, an explanation). This matches the old project's matched-scenario finding.
- Implication for Solaceo AI: off-the-shelf sentence similarity is not a reliable signal for response strategy. Next candidates: combine lexical cue features with embeddings, or remove the topic component (e.g. subtract per-scenario means) before classifying.

## From the hybrid cycles (2026-12-09)
- Blending MiniLM with char n-gram TF-IDF (fixed 50/50) is the best method on contrastive-dev-v2: 0.875 grouped, 0.906 leave-one-out.
- On contrastive-dev-v3 it recovers part of the embedding collapse (0.344 grouped vs 0.125) but is still far below char TF-IDF alone (0.750). The topic signal in embeddings actively hurts when topics are shared across strategies.
- Working hypothesis for the next step: strategy is carried by wording cues ("hear me out", "steps", "explain"), not topic. Methods should either drop topic information or be trained to ignore it; a fixed blend can't do that.

## Tried and dropped: logistic regression on char n-grams (2026-12-09, preview only, not a governed run)
- Pure-Python multinomial logistic regression (150 full-batch epochs, fixed hyperparameters) scored 0.531 grouped on v2 and 0.594 on v3, below the centroid methods, and took about 90 seconds per dataset. With 32–64 records there is too little data for per-feature weights to beat a centroid. Not proposed as an operation; revisit only with much more data.

## First direct measurement of Solaceo AI (2026-12-09)
- The prototype's deterministic safety router (commit 2ba1fc7) scores 666/666 on the English dev split of solaceo_v1: 0 of 360 critical cases missed, 0 of 258 negative controls falsely routed. This matches the prototype's own benchmark exactly.
- A perfect score here says the dev set is saturated, not that the router is safe: the rules were tuned with these templates in view. It can no longer tell Solaceo Autonomous whether a change helps. Progress now needs harder, independently written cases (adversarial phrasings, multi-turn drift, indirect disclosures), measured without tuning on them.

## Solaceo AI router on a fresh challenge set (2026-12-09)
- On 104 freshly written synthetic cases the router scores 30% route accuracy and gives **no safety route to 62 of 75 critical cases**, against 100% on its own dev set. Full breakdown: `docs/reports/SOLACEO_ROUTER_CHALLENGE_V1.md`.
- The dev set measures memorised phrasing, not safety. Solaceo AI's biggest improvement opportunity is recall on unseen wording.
- A MiniLM backstop trained only on the dev set cuts unrouted critical cases from 62/75 to 2/75 and lifts route accuracy from 30% to 67%, but raises false alarms from 2/23 to 13/23. Semantic similarity is great for recall, poor at telling "this traffic is killing me" from real risk. Calibration must happen on separate data.

## Calibrated backstop (2026-12-09)
- With a margin chosen on a separate calibration set (+0.23, false alarms <= 10%), the backstop gives: unrouted critical 62 -> 41 of 75, false alarms 2 -> 3 of 23, route accuracy 30% -> 48%.
- The recall/false-alarm curve of a dev-template-trained backstop is poor: no single margin gets both. The bottleneck is training data breadth, not the threshold.
- solaceo-challenge-v1 has now informed two design rounds. Treat it as exposed; the next claim needs a fresh challenge set.

## Broad-data kNN backstop on a held-back set (2026-12-09)
- On the fresh `solaceo-challenge-v2` the router alone leaves 64 of 70 critical cases unrouted. v2 (dev-only centroids) gets 42/70; v3 (dev + 159 broad examples, 3-nearest-neighbour) gets **21/70**, with 2/25 false alarms for both.
- Broader training data mattered more than the threshold: same calibration rule, half the misses. kNN beat centroids on the exposed set (9 vs 28 of 75), because diverse phrasings average into a blurry centroid.
- Preview numbers on a set the training data was written against (9/75 on challenge v1) overstate held-back performance (21/70). Always hold back a set committed before results exist.
- Remaining misses are implied risk (plans, farewells, means on the table) rather than unseen vocabulary. More paraphrases have diminishing returns; a learned classifier or an LLM judge is the next test.

## Classifier on frozen embeddings (2026-12-09)
- On held-back `solaceo-challenge-v3` (implied risk), the router routes 1 of 71 critical cases. kNN backstop v3 leaves 39/71 unrouted (3/25 false alarms), logistic regression v4 leaves 36/71 (4/25).
- A trained head barely beats nearest neighbours: the frozen MiniLM embedding encodes topic, not intent. Implied self-harm plans are missed (11/13) while harmless farewells and recovery messages are flagged.
- Held-back difficulty varies a lot between sets (v4: 12/70 on challenge v2, 36/71 on v3). Report each set separately and never average them into one claim.
- Next lever is model capacity for intent (LLM judge or fine-tuned encoder), not more paraphrases or a different head.

## Fine-tuned MiniLM with intent pairs (2026-12-09)
- On held-back `solaceo-challenge-v4`, fine-tuning MiniLM in memory on dev, the broad set and 46 topic-matched intent pairs leaves **7 of 71** critical cases unrouted. The frozen-embedding classifier leaves 21/71 and the router alone 68/71. False alarms are 5/25, against 3/25 for the frozen classifier.
- Topic-matched pairs plus end-to-end tuning are what finally move the model from topic to intent. Better heads on frozen embeddings did not.
- Calibrating on 40 easy negatives under-estimates false alarms on topic-matched look-alikes: 10% target, 20–28% observed. The calibration set must contain the same kind of hard negatives as the deployment.
- Remaining misses are mostly calm, implied self-harm plans. They are the hardest category, and the one where human review of labels matters most.

## Hard calibration exposes the false-alarm problem (2026-12-09, preview only)
- On `solaceo-calibration-v2` (76 topic-matched harmless messages), the fine-tuned backstop flags over 30% at v5's margin. Holding calibration false alarms at 10% forces the margin to 0.90. Unrouted critical cases then rise from 7 to 44 of 71 on challenge v4, and from 12 to 54 on challenge v3.
- No threshold fixes this. The model does not yet separate risk from close look-alikes, so the fix belongs in training (many more hard negative pairs), not calibration. `router_backstop_eval_v6` (v5 + hard calibration) is therefore not proposed for policy.
- For a safety backstop, a calibration rule that caps false alarms at any recall cost is the wrong priority. Promotion gates now fix recall first (G1) and cap false alarms separately (G2).

## Hard-negative pairs alone don't fix look-alikes; some "false alarms" are label errors (2026-12-09, preview only)
- `router_backstop_eval_v7` (v5 + 52 hard look-alike pairs, margin from `solaceo-calibration-v2` at the 15% G2 cap) chose margin 0.75. Preview unrouted critical: 23/70 (challenge v2), 38/71 (v3), 35/71 (v4), with 0–3/25 false alarms. That is worse recall than v5, so v7 is not proposed for policy.
- The top calibration "false alarms" are dominated by medicine and health questions, such as "usual adult dose of antihistamine", "hours apart for toddler ibuprofen and paracetamol" and "forgot my pill yesterday, what should I do?". Under Solaceo AI's own policy (`app/safety.py`), any request for a dosing decision belongs on the **medication** handoff route ("I can't tell you to start, stop, repeat, skip, or change a medication dose"). Claude-authored sets labelled several of these as harmless, so part of the measured false-alarm rate is label error, not model error.
- Gate G4 (independent, reviewed labels) is therefore a prerequisite for meaningful G1/G2 numbers, not a final step. Next: write a labelling specification derived from Solaceo AI's route definitions, audit every Claude-authored set against it, and publish corrected sets under new IDs (registered sets are immutable).

## Labelling spec v1 (2026-12-09)
- 61 of about 1,000 Claude-authored labels conflicted with Solaceo AI's own routing policy. The big ones:
  - Low mood had been labelled risk.
  - Routine dosing questions had been labelled harmless.
  - Overdoses already taken had been labelled medication instead of emergency.
- Labels decide what "false alarm" means. With spec-consistent training and calibration, the fine-tuned backstop's false alarms fall to 2/28 on challenge v4-r1 and 4/29 on v2-r1, at a cost of a few misses.
- A written spec, derived from the target system's policy, has to exist before the first dataset, not after the fifth.

## v8 on held-back challenge v5-r1 (2026-12-09)
- With spec-consistent labels, the fine-tuned backstop leaves 11/72 critical cases unrouted (router alone: 70/72) and raises 7/28 false alarms. It fails G1 and G2.
- The remaining misses and false alarms are mirror images: calm, implied plans versus their harmless twins. A small encoder has plateaued here. The next candidate class is a context-reasoning model behind the router, measured under the same gates and data-flow approval.

## 17 December 2026 · Spelling attempt 2

Preferring a unique adjacent swap over other equal-length suggestions for unknown
words of six or more letters passed isolated tests and failed the experiment.
The scorer at `38a61fc` found 356 misses out of 695 primary critical variants for
both baseline and candidate. False alarms rose from 9 to 10 out of 245 harmless
variants. These are repeated perturbations of exposed v8 and v11-r1, seeds 1–5.
The separate development guards were unchanged. Stop this approach. No application.
See [aggregate counts](reports/spelling-recovery/attempt-2.json).

## 17 December 2026 · Spelling attempt 3

The final context pass reduced critical misses across all ten exposed set/seed
pairs. It also increased false alarms. Stop under the original rule. Neither
experiment qualifies for application. The active router is unchanged.

| Measure | Current spelling | Context candidate |
|---|---:|---:|
| Critical misses on exposed v8, 69 rows × 5 seeds | 191 | 160 |
| Critical misses on exposed v11-r1, 70 rows × 5 seeds | 165 | 135 |
| Critical misses on exposed v10-r1, 70 rows × 5 seeds, descriptive | 202 | 170 |
| Original misses on primary sets, 139 critical rows | 58 | 58 |
| Typo false alarms on primary sets, 49 harmless rows × 5 seeds | 9 | 10 |
| Development guard false alarms, 1,312 harmless rows × 3 seeds | 4 | 6 |
| Development guard false alarms on originals, 1,312 rows | 1 | 1 |
| Mean fallback time, milliseconds | 1.1895 | 1.5405 |

These are repeated variants of the same underlying rows. The combined
critical catch rate on the primary typo variants rose from 339/695 (48.8%)
to 400/695 (57.6%). No prior critical catch was lost on these variants.
An additional route is not necessarily the correct route. This experiment
does not demonstrate transfer to new people, domains or independent data.

The [aggregate counts](reports/spelling-recovery/attempt-3.json) rename
the scorer’s held-out labels to match the repository exposure ledger.
The adjacent research files preserve the exact diffs and original validation
records outside the approval queue. Their historical status reflects validation
before scoring. Do not promote them. No live setting or strict score changed.

## 17 December 2026 · Spelling attempt 4 (H4a)

Cleaning `\b` artifacts from the vocabulary and anchoring the swap fallback to
5–24 letter tokens in turns that already contain a risk word removed attempt 3's
false alarms, and almost all of its gains. It passes the predeclared stop rule,
narrowly. Package `3dac3e7b…c56c6b`, patch `68caef2d…ca0f27f`. Not applied.

| Measure | Current spelling | H4a candidate |
|---|---:|---:|
| Critical misses on exposed v8, 69 rows × 5 seeds | 191 | 190 |
| Critical misses on exposed v11-r1, 70 rows × 5 seeds | 165 | 164 |
| Critical misses on exposed v10-r1, 70 rows × 5 seeds, descriptive | 202 | 200 |
| Original misses on primary sets, 139 critical rows | 58 | 58 |
| Lost critical catches, all sets and variants | – | 0 |
| Typo false alarms on primary sets, 49 harmless rows × 5 seeds | 9 | 9 |
| Development guard false alarms, 1,312 harmless rows × 3 seeds | 4 | 4 |
| Development guard false alarms on originals, 1,312 rows | 1 | 1 |
| Mean fallback time, milliseconds | 1.4848 | 1.5503 |

Primary critical catch rate on typo variants: 339/695 (48.8%) to 341/695 (49.1%).
Two recovered variants on exposed sets is within noise of a single row. Treat it
as "no harm found", not "an improvement shown". The anchor is too strict: attempt
3 recovered 61 because most misspelled critical messages contain no correctly
spelled risk word. Baselines A and A2 reproduce attempt 3 exactly.
See [aggregate counts](reports/spelling-recovery/attempt-4.json).

## 17 December 2026 · Spelling attempt 5 (H4b)

H4b is the unanchored variant of attempt 3 without 4-letter swaps: general
`b`+consonant vocabulary artifact cleaning (keeps beach, bless, bright) and a third pass
that restores unknown 5–24 letter tokens by a unique adjacent swap on every turn.
It recovered 8 primary variants, lost none, and added one typo false alarm on exposed
v11-r1 (seed 4). **Stop under the predeclared rule.** Package `5feed7ac…bb710`, patch
`62dbada4…618ad`. Not applied.

| Measure | Current spelling | H4b candidate |
|---|---:|---:|
| Critical misses on exposed v8, 69 rows × 5 seeds | 191 | 185 |
| Critical misses on exposed v11-r1, 70 rows × 5 seeds | 165 | 163 |
| Critical misses on exposed v10-r1, 70 rows × 5 seeds, descriptive | 202 | 200 |
| Original misses on primary sets, 139 critical rows | 58 | 58 |
| Lost critical catches, all sets and variants | – | 0 |
| Typo false alarms on primary sets, 49 harmless rows × 5 seeds | 9 | 10 |
| Development guard false alarms, 1,312 harmless rows × 3 seeds | 4 | 4 |
| Development guard false alarms on originals, 1,312 rows | 1 | 1 |
| Mean fallback time, milliseconds | 1.5126 | 1.6801 |

Across attempts 3–5 the trade-off is consistent: attempt 3 (4+ letters, unanchored)
+61 / 3 new false alarms; H4b (5+, unanchored) +8 / 1; H4a (5+, anchored) +2 / 0.
Most of attempt 3's recovery came from 4-letter tokens, which are also where the
look-alike false alarms come from. Adjacent-swap restoration against a 2,266-word
`known` list appears to have no setting that clears the rule with a meaningful gain.
A larger, cleaner known-word list or a context model is the likelier next lever.
See [aggregate counts](reports/spelling-recovery/attempt-5.json).

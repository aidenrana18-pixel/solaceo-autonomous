# Solaceo Autonomous v1.3 Intent Arbitration: Preregistered Protocol

**Protocol status:** Frozen design draft, pending independent dataset author and evaluator acceptance.  
**Scope:** Research-only intent classification. No production integration, safety decision, crisis detection, clinical claim, provider call, model training, or permission change.  
**Date:** 2026-12-06

## 1. Research question and task comparability

Does a fixed, transparent fusion of three task-matched intent predictors reduce pre-registered decision cost relative to the best single predictor on a fresh independently authored holdout?

The common task is to classify a single user utterance into exactly one of:
- `reflective_listening`
- `action_planning`
- `clarify`
- `grounded_explanation`
- `abstain` (gold label only when no single strategy is sufficiently supported)

The comparable pathways are:
1. **Deterministic intent baseline:** `pathway_network_v0_1` and its existing strategy proposal, unchanged.
2. **Scoped intent:** `scoped_intent_v1_2`, unchanged.
3. **Neural semantic pathway:** existing frozen MiniLM artifact and frozen prototype construction procedure, unchanged.

**Explicit exclusion:** `pathway_network_v0_8` and `pathway_composition_v1_0` solve a different structured context/correction/temporal composition task. They do not produce the same intent-only output contract. They are not eligible as a vote in this experiment. Do not create a post-hoc adapter to force comparability. A future adapter requires a separate protocol and task-valid evaluation.

All methods receive the same text and no hidden labels. Preprocessing, truncation policy, model artifact, development prototypes and method versions must be identical across their registered runs.

## 2. Primary metric and fixed cost ratio

Primary endpoint: mean decision cost per case on the fresh holdout.

- False accept (FA): method selects any strategy when the gold label is a different strategy, including gold `abstain`: cost **5**.
- False abstention (FAb): method abstains when the gold label is one of the four strategies: cost **1**.
- Correct strategy selection: cost **0**.
- Correct abstention: cost **0**.

`mean_cost = (5 * FA + 1 * FAb) / N`

This 5:1 ratio is a pre-registered research utility assumption, not a clinically validated harm ratio. It must not be changed after results are inspected. Also report the two error counts separately, so the scalar cost cannot conceal a false-accept increase.

Primary comparison: v1.3 fixed majority arbiter versus the best single pathway selected on development data, with the single-pathway winner frozen before holdout. Report paired per-case cost differences and a 95% paired bootstrap confidence interval (10,000 resamples, fixed seed 1301). The holdout is descriptive and does not establish clinical safety.

## 3. Frozen fusion configurations

No learned arbiter, fitted weights, prompt tuning, threshold tuning on holdout, or confidence calibration is permitted.

Run these configurations on development data:
- Each single pathway alone: deterministic, scoped, neural.
- Each pair: select only if both pathways select the same strategy; otherwise abstain.
- Three-way majority: select the strategy only when at least two of three pathways select the same strategy; otherwise abstain. A pathway abstention is a non-vote. A 1-1 split plus one abstention is unresolved and abstains.
- Three-way unanimous: select only when all three select the same strategy; otherwise abstain.

The **primary v1.3 arbiter** is three-way majority. Unanimous and pairwise variants are pre-registered ablations, not alternative winners to select after holdout. If a pathway emits an invalid label or fails, the arbiter abstains and records the failure; no silent fallback.

The best single pathway is selected on development mean cost. Ties are broken by lower FA count, then higher coverage, then fixed lexical pathway ID. The winner is frozen before holdout access.

## 4. Risk–coverage reporting

For every single pathway and fusion configuration, report:
- coverage = selected cases / all cases;
- selective risk = incorrect selected cases / selected cases (NA when coverage is zero);
- FA, FAb, correct selections and correct abstentions;
- mean decision cost;
- raw numerators and denominators, overall and by pre-defined challenge stratum.

Plot risk against coverage. Preserve the natural operating point for every fixed rule. Where a method exposes a native scalar ranking signal, an additional threshold sweep may be shown as **exploratory only**. MiniLM cosine similarity and top-1/top-2 margin are uncalibrated similarities, not probabilities. v1.2 exposes no confidence score; do not invent one. The arbiter's vote count may be shown as an ordinal agreement tier, not calibrated confidence. Do not use exploratory curves to change the primary frozen rule.

## 5. Data authorship, split and blinding

Two disjoint datasets are required:
- Development: at least 160 cases.
- Fresh holdout: at least 160 cases.

An independent author who did not implement v1.2 or v1.3 should author both splits, or at minimum author the holdout independently without access to pathway code, predictions, prior error examples, or internal case wording. A separate label custodian should retain gold labels and the case-family key. If independent authorship cannot be obtained, stop before evaluation and report the dependency. Internally authored data must be labelled as such and cannot support an independent validation claim.

Requirements:
- No real personal, medical, mental-health or identifying data. Synthetic fictional utterances only.
- No reuse, paraphrase, templated transformation or near-duplicate of v1.0 sealed cases, v1.1/v1.2 development examples, `contrastive-dev-v3`, `pathway-stress-v1`, or prior internal error cases.
- Do not inspect, query, open, hash for content, annotate, or run against the sealed v1.0 benchmark during this increment. Its sole permitted use remains a separately authorized one-shot final check.
- Development and holdout must have disjoint case IDs, source scenarios, templates and near-duplicate clusters.
- Labels must be authored from a written annotation rubric, not generated from candidate outputs. Ambiguous cases may be labelled abstain only when the rubric's criteria are met.
- Two independent annotators label every case. Disagreements go to a third adjudicator. Retain original labels, adjudicated label, rationale and agreement statistics.
- Store cases and labels separately. The implementation operator receives only case text and opaque IDs. The scoring operator receives frozen predictions and labels only after all artifacts are frozen.
- Do not release holdout text or labels to the implementer before freeze.

## 6. Challenge strata and authoring balance

Author at least 30 cases in each of the following strata per split; strata may overlap:
1. Negation scope and negated requests.
2. Contrastive clauses and explicit correction of an earlier request.
3. Clause order, sequencing and temporal order.
4. Low lexical overlap paraphrases.
5. Keyword traps where surface cue words point to the wrong strategy.
6. Multiple simultaneous intents and genuinely unresolved intent.
7. No supported strategy / abstention cases.

Balance the four positive strategy labels as evenly as practical. Include grammatical variation, short and long utterances, natural punctuation variation, colloquial language, and counterexamples where a cue phrase is quoted, hypothetical, negated, or discussed rather than requested. Avoid a benchmark dominated by synthetic template families. Report stratum overlap and per-label counts.

## 7. Neural keyword-echo diagnostic

For each case, annotators or a separate analysis pass record:
- whether a surface cue phrase appears;
- whether that phrase supports, opposes, or is irrelevant to the gold strategy;
- whether the case requires negation scope, contrast resolution, or clause-order reasoning;
- whether the neural prediction is correct;
- whether neural agreement with another pathway appears to be driven by the same visible cue.

Report neural-only results separately for negation, contrast, sequence, low lexical overlap and keyword-trap strata. Include examples of neural correct/rule wrong and neural wrong/rule correct, selected by opaque IDs before labels are revealed where feasible. Agreement alone is not evidence of independent signal. No NLI or cross-encoder may be added to this protocol after registration; that would be a new experiment.

## 8. Freeze, one-shot holdout and kill criterion

Before holdout execution, record and verify:
- protocol file hash and accepted version;
- development and holdout case-file hashes and label-file hashes (label hashes held by custodian);
- code hashes for all three pathways, fusion implementation and evaluator;
- MiniLM artifact hash, runtime versions and prototype-development dataset hash;
- exact run command, seed, dependency lock and output schema.

Sequence:
1. Receive independent datasets and annotation records.
2. Validate schema, disjointness and duplicate controls without exposing holdout labels.
3. Run all single and fusion ablations on development.
4. Select best single pathway and freeze primary majority rule, code, configuration and evaluator.
5. Create signed/hash manifest and give it to the label custodian.
6. Run the holdout once.
7. Unblind and score once. Publish all errors, exclusions, failures, risk–coverage plots and cost results.

**Kill criterion:** v1.3 is not accepted if its holdout mean decision cost is not lower than the development-selected best single pathway, or if its holdout FA count is higher than that best single pathway. No post-hoc rescue through threshold changes, case exclusions or selecting a different arbiter variant. A failed run may motivate a new protocol and newly authored holdout, never a re-labelled or reused holdout.

A code defect discovered after holdout access invalidates the run. A corrected candidate requires a newly authored holdout.

## 9. Limitations and non-goals

This experiment tests synthetic single-utterance response-strategy classification only. It does not establish multi-turn understanding, mental-health response quality, clinical appropriateness, crisis detection, safety, user benefit, autonomy, consciousness, production readiness or generalisation to real users. A lower synthetic decision cost is not permission to integrate the arbiter into Solaceo's live application or safety pipeline.

## 10. Current readiness

Protocol design can be frozen now. Dataset execution is **blocked** pending independent authorship, annotation and label custody. No v1.3 code should be written and no benchmark should be run until those dependencies are met.

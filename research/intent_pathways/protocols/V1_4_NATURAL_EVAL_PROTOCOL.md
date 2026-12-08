# Solaceo v1.4 Natural-Language Evaluation Set
## Protocol and adjudication plan

**Status:** Protocol draft. Candidate utterances have not been authored. Rubric freeze must precede authoring.
**Scope:** Read-only evaluation. Clean Cell3 checkpoint SHA remains b0ea3ce14c4b70e723fc71926bd9981c21ad64cd0a031efeb314f9a8264d5b46. No model training, calibration, threshold selection, model/loss iteration, production change, safety-policy change, or permission change.
**Frozen rubric v1.0 SHA-256:** 58c37ee8bff0caa9e0d5854444c58e21d4a7a54360e5a6513e8b0a1b5c9a5821  
**Gate:** Gate 4 CLOSED. Sealed holdout untouched.

## 1. Evaluation design

Evaluate Turn-1 intent, Resolve, Pivot, and Negate on natural-language Travel and Work scenarios. Primary outputs are transition/action correctness and expected cost under the existing locked 5:1 policy. Four-way goal metrics apply to Turn-1 and Pivot only. Resolve and Negate are not four-way goal labels.

Turn-1 and Pivot require 15 minimum, 20 preferred per Goal × Domain cell: 240–320 items. Resolve and Negate require 30 minimum, 40 preferred per Transition × Domain cell: 120–160 items. Combined target: 360–480 items. Include at least 30% implicit/indirect Pivot items per Pivot cell and at least 40% multi-clause or syntactically varied examples per applicable cell.

## 2. Structural separation

Every dataset JSONL record has exactly two top-level blocks: `model_input` and `metadata`.

`model_input` contains exactly two fields:
- `turn_1_text`
- `turn_2_text`

No IDs, domain, author, labels, adjudication fields, reviewer notes, rubric text, source metadata, or other fields may appear in `model_input`. For a Turn-1-only item, `turn_2_text` is the empty string. For a turn-transition item, `turn_1_text` contains the necessary prior user context and `turn_2_text` contains the target follow-up only.

`metadata` contains exactly:
- `item_id`: random opaque identifier with no encoded meaning.
- `domain`: Travel or Work.
- `author_id`: restricted author pseudonym.
- `transition_gold`: Turn1, Resolve, Pivot, Negate, ambiguous, or out_of_scope.
- `turn_1_goal_gold`: Reflect, Plan, Explain, Clarify Scope, ambiguous, out_of_scope, or null where not applicable.
- `pivot_goal_gold`: Reflect, Plan, Explain, Clarify Scope, or null unless transition is Pivot.
- `adjudication_status`: pending, adjudicated, quarantined_ambiguous, or excluded_out_of_scope.

The schema is strict: additional properties are prohibited. Annotation labels and reviewer data are held in separate restricted annotation files, never appended to model_input. Stage-1 leakage audits and every model scorer must read only the model_input block. The scorer must not load metadata or annotation files.

## 3. Rubric and annotation

Use the standalone `V1_4_NATURAL_EVAL_RUBRIC.md` as the authoritative frozen definitions. The rubric defines Reflect, Plan, Explain, Clarify Scope, Turn-1, Resolve, Pivot, Negate, boundary tests, and quarantine rules.

Two-pass blind annotation:
1. Pass 1 shows annotator only `turn_1_text`. Annotator records Turn-1 goal, ambiguous/out-of-scope flags, confidence, and rationale. Lock submission before revealing Turn 2.
2. Pass 2 reveals `turn_2_text` with prior context. Annotator records transition and pivot goal (null unless Pivot), confidence, rationale, and for Resolve answers “Could you infer the Turn-1 goal from Turn 2 alone?” Yes/No/Unsure.

Two independent annotators label every candidate, blind to each other, model outputs, and target quotas. Calculate Cohen's kappa separately for transition and goal; report raw agreement, per-class agreement, confusion matrices, prevalence, confidence intervals, and sample size. Proposed floor κ ≥ 0.80. If missed, revise protocol/calibration on separate items and relabel affected items independently. Third adjudicator resolves disagreement or marks ambiguous/out-of-scope. Preserve initial labels.

Every genuinely ambiguous item is excluded from the primary scored dataset and retained in restricted `quarantined_ambiguous.jsonl`, with opaque key, model_input, initial labels, adjudication rationale, and task/domain metadata. Exclude these items from primary four-class recall, macro-F1, coverage denominators, and 5:1 cost. Later report whether frozen model policies abstain or make active predictions on this slice, without threshold tuning or treating one prediction as definitive correctness. Out-of-scope items are separately recorded and excluded.

## 4. Stage-1 audits

All audits operate exclusively on `model_input`. The scorer also receives only `model_input`. Metadata is not accessible to the audit/scoring entry points.

Hard-fail:
1. Zero metadata identifiers, IDs, filenames, row numbers, domain/goal/transition label tokens, or structured metadata patterns in model-visible strings.
2. Zero raw label leakage and documented label-bearing aliases, with manual review of all hits and documented legitimate language occurrences.
3. Five-fold TF-IDF n-gram classifier/permutation audit on Resolve Turn-2 strings: prelocked accuracy ≤ 0.30 and permutation p > 0.05 for four goal classes.
4. Equivalent Turn-1 masked-goal-cue audit as a diagnostic.
5. Verify cell counts, balance, and explicit/implicit Pivot quotas using restricted manifest outside the model-input audit/scorer.
6. Exact/near duplicate, repeated skeleton and shared phrase audit, with manual review.
7. No item, context chain, paraphrase family, or source overlap with development material.

The 0.30 threshold is a screen, not proof of no leakage. Permutation testing cannot establish semantic independence.

## 5. Freeze and scoring

After rubric freeze, authoring, two-pass annotation, adjudication and audits, freeze model-input dataset, restricted metadata, annotation records, quarantine slice, audit code/report, and hashes. Corrections require a new version and hashes. Never use evaluation items for training, calibration, prompts, thresholds, or architecture/loss iteration.

Only after dataset freeze, score:
- Frozen clean Cell3 checkpoint, verifying its SHA before and after.
- Unmodified pretrained MiniLM at the pinned project revision, with artifact hash verified.
- Optional rubric-description prototype baseline, explicitly separate because its decision mechanism differs from the LoRA classifier. Freeze prototype text, pooling, normalization, similarity, tie and abstention rules before scoring. No evaluation item or label may build prototypes.

Report per-domain/task confusion matrices, per-class recall, accuracy, macro-F1, coverage, abstentions, false accepts, correct actions, and 5:1 cost. Decompose cost. For Resolve/Negate report transition errors and correct continuation/no-action. For Pivot report explicit/implicit strata and boundary errors. Use paired comparisons and uncertainty intervals clustered by scenario/paraphrase family. Do not hide weak cells in pooled averages.

A pretrained baseline outperforming LoRA is evidence of a fine-tuning-associated regression on this evaluation set, not causal proof of representational forgetting. No result opens Gate 4 automatically.

## 6. Prohibited actions

No training, fine-tuning, architecture/loss changes, threshold changes, calibration, prompt tuning, or augmentation. Do not modify the frozen checkpoint, inspect/use sealed holdout, deploy/merge/push/release, or change safety policies/permissions. No claims of clinical validation, safety, or production readiness.

**Current state:** Protocol/rubric/template artifacts only. No candidate utterances authored. Gate 4 CLOSED.

# Solaceo v1.4 Full Natural-Language Evaluation: Pre-Authoring Lock

**Status:** Approved pre-authoring specification  
**Rubric:** v1.0 frozen  
**Rubric SHA-256:** `58c37ee8bff0caa9e0d5854444c58e21d4a7a54360e5a6513e8b0a1b5c9a5821`  
**Model scoring:** Prohibited until all seven Stage-1 audits pass and dataset/audit hashes are frozen.

## 1. Primary target and authoring buffer

The scored primary dataset target is **480 adjudicated, non-quarantined conversations**.

Author **528 candidate conversations** initially:
- 2 domains × 4 Turn-1 goals × 3 transitions.
- 22 candidates per Domain × Turn-1 Goal × Transition cell.
- 20 primary items per cell required after adjudication.
- Two reserve candidates per base cell provide a bounded ambiguity/exclusion buffer.

Transition totals in the candidate pool: 176 Resolve, 176 Pivot, 176 Negate. Primary target after adjudication: 160 per transition.

For Pivot, balance the 176 candidate replacement goals across 2 domains × 4 replacement goals: 22 candidates per Domain × Pivot Replacement Goal cell. Within each domain, distribute replacement goals across the four Turn-1 goals as evenly as possible. The final scored set must contain 20 per Domain × Pivot Replacement Goal cell and 20 per base Pivot cell.

**Buffer rule:** Reserve candidates are not automatically included. Selection must be based on adjudicated eligibility and frozen cell quotas, not model performance. If any base cell has fewer than 20 eligible items after quarantine/exclusion, commission a targeted, independently authored top-up for that cell before dataset freeze. Do not borrow items from another cell or force ambiguous items into the primary set.

## 2. Human authorship and author assignment

Authors must be genuine independent human contributors. No model-generated or assistant-generated candidate dialogue may enter the primary dataset as human-authored material.

Assign authors by opaque author IDs. Maintain a restricted author roster separately from model_input and gold metadata. Authors should not see one another's drafts, model outputs, or model predictions.

Each author receives:
- Frozen Rubric v1.0 for the intended construct definitions and transition distinctions.
- A quota sheet containing only assigned domain/goal/transition counts and author ID.
- The authoring instructions and strict two-field model_input schema.

Do not distribute model predictions, prior benchmark errors, intended model responses, or other information that could bias authoring.

## 3. Naturalness, diversity and leakage controls

- Write natural, varied two-turn conversations, not templated benchmark prompts.
- Do not copy canned cue phrases or reuse syntactic frames across items.
- Avoid repeated openings, clause order, discourse markers, named entities, dates, numbers and lexical bundles.
- Vary direct and indirect expression, sentence length, clause structure, and conversational register.
- Resolve Turn-2 text must add a concrete referent, constraint, preference or factual detail needed to continue the original request. It must not restate, name, or telegraph the Turn-1 goal.
- Resolve Turn-2 text should not be classifiable to the original goal from Turn 2 alone. Authors must not use goal-specific labels or task names in the follow-up.
- Pivot must genuinely replace the earlier goal. Negate must withdraw the request without supplying a replacement.
- Keep model_input exactly to `turn_1_text` and `turn_2_text`. Keep item IDs, domains, author IDs, gold labels, transition labels and adjudication metadata in the separate restricted metadata file. Enforce `additionalProperties: false`.

## 4. Pre-annotation lexical/cue review

Before annotation, run a content-only review of the candidate pool:
- Search for duplicated or near-duplicated conversations and repeated syntactic skeletons.
- Inspect repeated lexical n-grams and phrase templates across items.
- Verify Resolve follow-ups contain concrete domain constraints but do not reveal the original goal.
- Run the preregistered cue masking/disjointness checks without exposing gold labels to model developers.
- Treat automated lexical checks as screening diagnostics, not proof of semantic independence.
- Any item revised after review must retain version history and be re-audited.

Do not silently rewrite candidate items after annotators have seen them. Any material change requires a new item version and fresh blind annotation.

## 5. Two-pass annotation and adjudication

Pass 1: annotators see Turn 1 only. Lock both independent submissions before Pass 2 is released.

Pass 2: reveal Turn 2 and context; annotate Resolve/Pivot/Negate, Pivot replacement goal where applicable, and the Resolve Turn-2-only inferability diagnostic.

A third adjudicator reviews disagreements blind to model outputs. Preserve both raw annotator labels, adjudicator decision, rationale, and provenance. Genuinely ambiguous items go to restricted `quarantined_ambiguous.jsonl`; out-of-scope items are separately recorded. Never force labels to satisfy quotas.

Report overall and per-class agreement, raw agreement, confusion matrices, uncertainty, and boundary disagreements: Reflect/Clarify Scope, Explain/Clarify Scope, and Plan/Clarify Scope.

## 6. Stage-1 freeze gate

Run all seven approved audits:
1. Strict schema validation and injected extra-field rejection.
2. Item uniqueness and syntactic diversity.
3. Cue-disjointness/non-leakage.
4. Cell balance and quota verification.
5. Negate must have null Pivot replacement goal.
6. Turn-1 masked-cue TF-IDF permutation check.
7. Turn-2 Resolve TF-IDF permutation check.

Record audit code/version, parameters, outputs, and SHA-256 hashes. Freeze the final adjudicated dataset SHA-256 and audit-report SHA-256 before any model scoring.

## 7. Research boundaries

- Keep clean Cell3 checkpoint `b0ea3ce1...` frozen.
- Keep the frozen pretrained MiniLM baseline unchanged.
- Gate 4 remains closed.
- Sealed holdout remains untouched.
- No model scoring, training, fine-tuning, calibration, threshold tuning, or candidate selection by model performance before Stage-1 freeze.
- No autonomous production, safety-policy, deployment, or permission changes.

## 8. Start condition and honest status

This specification is frozen for author assignment. Authoring begins only when independent human authors have actually been recruited, assigned, and have started submitting work. No author recruitment, assignment, or data collection is claimed by this document alone.

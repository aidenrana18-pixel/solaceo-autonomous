# Solaceo v1.4 Natural-Language Evaluation: Authoring Readiness Audit

**Date:** 2026-12-07  
**Scope:** Read-only audit of the four submitted author candidate files against the saved frozen rubric v1.0, pre-authoring lock, and QC framework. This is not Stage-1 clearance and not model scoring.

## Executive result

**Gate 4 remains CLOSED. Do not score models.** The 528 candidate records are structurally well-formed and satisfy the 22-item base-cell candidate quota, but authoring QC has material unresolved issues. Independent two-pass annotation and adjudication evidence is not present for the 528-item set. The 132 records marked `adjudicated` in AUTHOR_02 are not supported by independent annotator submissions or a third-adjudicator decision trail in the supplied packet.

## Submitted-file inventory

| Submission | Records | SHA-256 |
|---|---:|---|
| AUTHOR_01 | 132 | `2521a0deae02aae2642d1d2e9ddbb6a5873ac6c316dff173902f29975bcf10dd` |
| AUTHOR_02 | 132 | `d9490ae1eef96cdb5a269ea70aeb578d4916117fe3c6b75dfebf7ff36d4e79d3` |
| AUTHOR_03 | 132 | `66e0f364dd03bb1062d7c2fbd9550c6a065cf3639a2f9c9e5728d2a2d3b47c46` |
| AUTHOR_04 | 132 | `a99aab0463300d045ecf59e86684f6aeb66946955fa7e2a6e8aace81e1003f53` |

Total: **528 records**.

## Checks completed

| Check | Result | Evidence / interpretation |
|---|---|---|
| Record count | PASS | 132 per author, 528 total |
| Top-level schema shape | PASS | All records have exactly `model_input` and `metadata` |
| Model-input fields | PASS | All records have exactly `turn_1_text` and `turn_2_text` |
| Metadata fields | PASS | All records have exactly the seven protocol fields |
| Item IDs | PASS | 528 unique IDs; no duplicate IDs detected |
| Pivot-goal nullability | PASS | Pivot records have a replacement goal; non-Pivot records have null |
| Exact full-conversation duplicates | PASS | None detected |
| Base cell candidate quotas | PASS | All 24 Domain × Turn-1 Goal × Transition cells contain exactly 22 candidates |
| Transition/domain totals | PASS | Each author has 44 Resolve, 44 Pivot, 44 Negate; 66 Travel and 66 Work |
| Pivot replacement-goal candidate balance | FAIL / REVISE | Eight Domain × Pivot-goal cells are not 22 each: Reflect and Explain have 24 each in both domains; Plan and Clarify Scope have 20 each in both domains |
| Exact repeated Turn-1 text | REVIEW REQUIRED | 45 repeated-text groups involving 90 records: 44 groups are within AUTHOR_03, and one group is shared between AUTHOR_01 and AUTHOR_04 |
| Human annotation evidence | NOT PROVIDED | Full-set Pass 1 and Pass 2 independent annotator records were not supplied |
| Adjudication evidence | NOT PROVIDED | AUTHOR_02's 132 `adjudicated` status values have no supplied independent label pair, adjudicator identity/provenance, decision rationale, or audit trail |
| Seven Stage-1 audits | NOT COMPLETE | No complete full-dataset Stage-1 report and hash freeze evidence supplied |

## Material content and provenance flags

### 1. AUTHOR_03 repeated first turns

AUTHOR_03 contains **44 exact repeated Turn-1 groups**, each reused across two candidate records with different transition labels. This creates paired/context-overlap candidates rather than 88 independent first-turn scenarios. The saved author instructions explicitly require avoiding repeated openings and reused syntactic frames; the QC framework requires review of repeated skeletons and shared phrases. These records need authoring-QC review and likely replacement of one member of each pair before annotation. Do not silently edit them.

### 2. Cross-author repeated first turn

The exact first-turn prompt “Why do companies use performance improvement plans?” appears in:
- AUTHOR_01 item `0000000000018733` (labelled Pivot)
- AUTHOR_04 item `0000000000000119` (labelled Resolve)

The full two-turn conversations differ, so this is not an exact full-conversation duplicate. It is still a shared first-turn anchor across authors and needs provenance review. Do not infer misconduct or automatically exclude either item.

### 3. Same-goal Pivot cases

There are **44 Pivot candidates** whose replacement goal class equals the Turn-1 goal class:
- AUTHOR_01: 12
- AUTHOR_02: 12
- AUTHOR_03: 9
- AUTHOR_04: 11

A Pivot can legitimately retain the same broad goal class if the concrete task changes. Therefore, same-goal is a review flag, not an automatic failure. However, each case must satisfy the frozen definition: Turn 2 must replace what the user wants done, and the new intent must be supported by the follow-up in context. The nine AUTHOR_03 cases already flagged in the prior content review appear especially weak because several restate the same task rather than replacing it. Send all 44 through one consistent blind adjudication standard.

AUTHOR_01's flag file and AUTHOR_04's uncertainty CSV both disclose same-goal Pivot uncertainty. AUTHOR_04 additionally flags item `000000000000006a` for an Explain versus Clarify Scope boundary. Preserve these flags as review evidence, not gold labels.

### 4. AUTHOR_02 adjudication status

All 132 AUTHOR_02 records carry `adjudication_status: adjudicated`, but the submitted packet does not establish that the required two independent annotators completed the locked two-pass process or that a separate third adjudicator resolved disagreements. The status field alone is not sufficient evidence. Keep the labels provisional until the source annotation and adjudication trail is produced.

## Stage-1 gate readiness matrix

| Required gate evidence | Current status |
|---|---|
| 1. Strict schema validation and injected extra-field rejection | Candidate structure checked; full locked audit artifact not supplied |
| 2. Item uniqueness and syntactic diversity | Exact full duplicates absent; repeated Turn-1 clusters require manual review |
| 3. Cue-disjointness / non-leakage | NOT RUN / NOT EVIDENCED for the full adjudicated set |
| 4. Cell balance and quota verification | Base cells pass candidate quota; Pivot replacement-goal balance fails |
| 5. Negate records have null Pivot replacement goal | Structural nullability check passes; semantic Negate integrity still needs human review |
| 6. Turn-1 masked-cue TF-IDF permutation check | NOT RUN / NOT EVIDENCED for full set |
| 7. Turn-2 Resolve TF-IDF permutation check | NOT RUN / NOT EVIDENCED for full set |

The 24-item pilot dry run remains explicitly `PILOT_DRY_RUN_NOT_FULL_STAGE1_CLEARANCE`; its Resolve TF-IDF check was not run due to insufficient sample size, and human annotation had not started. It cannot be promoted to full-set clearance.

## Required next actions, in order

1. Freeze these four raw submission files and their hashes as immutable source snapshots. Preserve all author flags and uncertainty notes.
2. Return AUTHOR_03's 44 repeated Turn-1 pairs for authoring-QC disposition. Preserve the original versions and reasons. Replace materially invalid candidates with genuinely independent items before annotators see them.
3. Review the AUTHOR_01/AUTHOR_04 shared first-turn anchor and rebalance the Pivot replacement-goal candidate quotas to 22 per Domain × Pivot replacement goal. Do not move items between cells merely to make counts look correct.
4. Conduct independent two-pass annotation for every candidate. Pass 1 must be locked before Pass 2 is revealed. Keep both annotators blind to one another, model outputs, and quotas.
5. Audit AUTHOR_02's claimed adjudication status. Require the raw independent labels, confidence/rationales, pass-lock evidence, disagreement handling, and third-adjudicator decision provenance. Otherwise return those records to pending annotation.
6. Adjudicate all disagreements, including all 44 same-goal Pivot flags and the AUTHOR_04 boundary case. Preserve initial labels and rationales. Quarantine genuine ambiguity; separately record out-of-scope items.
7. Recompute eligible counts after adjudication. Target 20 primary items per base cell and 20 per Domain × Pivot replacement-goal cell. Commission targeted independent top-ups where a cell is short. Never force ambiguous items into the primary set.
8. Complete and publish all seven Stage-1 audits with code/version, parameters, flagged/reviewed counts, decisions, outputs, and SHA-256 hashes.
9. Freeze model-input data, restricted metadata, independent annotations, adjudication records, quarantine and out-of-scope outputs, audit code/reports, and hashes. Only then may the separately approved read-only scoring stage begin.

## Explicit non-actions

No model was scored. No checkpoint, threshold, prompt, loss, architecture, production code, safety policy, permission, credential, deployment, or sealed holdout was changed or accessed. This report does not open Gate 4.

# V1.4 Full Evaluation Authoring Quality-Control Framework

## Purpose and scope
Pre-annotation screening for the 528 human-authored candidate conversations. This is not model scoring and does not alter frozen Rubric v1.0.

## Required checks
1. Exact duplicate detection on normalized full conversations and separately on each turn.
2. Near-duplicate review using character/word n-gram similarity and semantic similarity as triage only. Similarity flags require human review; they are not automatic exclusion criteria.
3. Repeated syntactic skeleton review: clause order, opening pattern, discourse marker, question form, and turn relationship. Review clusters across all authors.
4. Lexical repetition review: distinctive phrase bundles, repeated named entities, dates, numbers, and domain-specific cue strings.
5. Goal-cue review: inspect whether Turn-1 expresses the intended goal through meaning rather than a copied keyword or canned phrase.
6. Resolve leakage review: inspect Turn 2 without Turn 1. It must add a useful concrete referent/constraint while not making the original Turn-1 goal inferable. Record human judgement separately from automated lexical diagnostics.
7. Pivot integrity: Turn 2 replaces the earlier goal and replacement goal is supported by the full context.
8. Negate integrity: Turn 2 withdraws the request without a replacement goal.
9. Cell balance: 22 candidate items per Domain × Turn-1 Goal × Transition cell; after adjudication, 20 eligible primary items per cell.
10. Provenance: every item has opaque item ID, author ID, revision history and restricted intended-cell metadata.

## Review outcomes
- PASS: no material issue identified.
- REVISE: author may revise before annotation; preserve prior version and reason.
- QUARANTINE: likely genuinely ambiguous under frozen rubric; keep out of primary set pending adjudication.
- EXCLUDE: out-of-scope, duplicated beyond repair, or invalid provenance.

Do not silently edit an item after annotators have seen it. Any post-exposure material revision requires a new version and fresh blind annotation.

## Human review protocol
Two reviewers independently inspect flagged clusters without seeing model outputs. Resolve disagreements through a third reviewer. Do not force examples into primary cells to hit quotas.

## Limits
Automated similarity, n-gram, cue-disjointness and classifier checks are screening evidence only. They cannot prove naturalness, semantic independence, or absence of leakage. The final Stage-1 audit must report thresholds, flagged counts, reviewed counts, decisions and uncertainty.

## Freeze rule
No model scoring until authoring QC, independent annotation, adjudication, quarantine routing, all seven Stage-1 audits, and dataset/audit SHA-256 freeze are complete.

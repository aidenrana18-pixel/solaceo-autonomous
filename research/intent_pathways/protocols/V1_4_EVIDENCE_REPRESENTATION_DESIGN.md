# v1.4 Evidence Representation Prototype

## Purpose

v1.4 begins with a typed evidence layer, not a new intent arbiter. It converts existing v0.1, v1.2 and MiniLM outputs into traceable evidence atoms. It does not change predictions, train a model, select a response strategy, or override safety controls.

## Evidence atom contract

Each atom records:
- stable per-bundle atom identifier;
- producing pathway and evidence kind;
- strategy label only when the source explicitly supplies it;
- source value and stance;
- clause index and span when supplied by the source;
- coordinate-space declaration;
- provenance path back to the source packet;
- explicit limitations.

The bundle also records pathway proposals, unresolved pathway disagreement, unresolved representation gaps, and a SHA-256 fingerprint of the input text. Raw input text is not copied into the bundle output.

## Source treatment

### v0.1
Feature identifiers and abstention reasons are preserved as categorical evidence. Heuristic strength values are not converted into confidence probabilities. The source does not provide text spans, so none are fabricated.

### v1.2
The v1.3 packet adapter now preserves each cue's strategy label in a separate `cue_strategies` field. This is a traceability addition to the research wrapper; it does not modify the frozen v1.2 classifier. Cue phrase, strategy, negation, clause and offset remain linked by array position. Offsets are explicitly marked as coordinates in v1.2 normalized text, not original-input offsets.

### MiniLM
Ranked similarities and proposed label are preserved as ranking evidence only. Cosine values and margins are not probabilities and are not calibrated confidence.

## Conflict semantics

Different non-null pathway proposals create an unresolved `pathway_proposal_disagreement` record. The bundle does not choose a winner. Negated cue evidence is preserved as negated and must not be treated as positive support.

## Current diagnostic run

The representation layer was applied to the existing 184 synthetic outer-fold OOF development cases. This was a descriptive smoke test only:
- 184 bundles;
- 3,012 evidence atoms;
- 138 explicit v1.2 cue atoms;
- 15 negated cue atoms;
- 34 pathway-proposal disagreement records across 34 cases;
- 91 cases carry at least one unresolved representation flag.

The diagnostic run did not tune thresholds, recalculate candidate metrics, change any prediction, access holdout data, or touch production or safety configuration.

## Known gaps before any arbitration experiment

1. v1.2 offsets need a reversible normalization-to-original offset map before they can be used to highlight original text.
2. v0.1 needs typed cue-level provenance if it is expected to contribute clause-local evidence; feature IDs alone are insufficient.
3. The pathways need a shared explicit representation for quote attribution, user endorsement/rejection, temporal status, correction ordering, and multi-intent structure. These fields must be emitted by source extractors, not guessed by the arbiter.
4. Evidence sufficiency and conflict-resolution rules require a new preregistration and a genuinely independently annotated development set.
5. The existing 184 cases must not be used repeatedly to tune and then described as independent validation.

## Safety and scope

Research-only, synthetic data only. No member data, provider calls, model fine-tuning, production integration, deployment, safety-policy changes, permission changes, or self-modification. This is not a clinical classifier or a validated mental-health safety control.


## Clause-scoped foundation implementation (2026-12-07)

The prototype now includes three additional research-only primitives:

- `normalize_with_offset_map`: mirrors the current v1.2 normalization operations (Unicode casefolding, curly-apostrophe normalization, `do not` to `don't`, `cannot` to `can't`, whitespace collapse and trim) while retaining a source span for every normalized character.
- `segment_clause_evidence`: conservatively segments punctuation and selected contrast boundaries and tags clauses as `active_current`, `negated`, `quoted_attributed`, `deferred_future`, `superseded_past`, `hypothetical`, or `unresolved`. It does not classify intent. Ambiguous quote boundaries and overlapping suppressor markers remain unresolved.
- `active_clause_text`: projects explicitly active clauses while preserving original source spans and listing excluded and unresolved clause indices. It is an input-preparation primitive, not a claim that active-only MiniLM embeddings improve decisions.

### Validation completed

- 17 tests passed across the existing v1.3 adapter tests and v1.4 representation tests.
- Ruff passed for the touched v1.3 adapter, v1.4 module and v1.4 tests.
- Normalization output matched the frozen v1.2 `_normalise` function on seven targeted examples, including curly apostrophes, Unicode casefold expansion, whitespace, and contractions.
- Every normalized character in those examples mapped to a valid non-empty original-input span.
- A small local microbenchmark over seven handcrafted examples repeated 100 times measured median normalization + segmentation + active projection at 0.0192 ms/item. This is a microbenchmark, not a representative 184-case benchmark or an end-to-end model latency result.

### Limitations retained

- The tagger is intentionally incomplete and conservative, not a parser for general English. It can miss embedded temporal scope, complex attribution, nested quotations, sarcasm, and cross-clause anaphora. It must not be treated as a reliable intent or safety classifier.
- The current quote handling is deliberately limited. Ambiguous boundaries remain unresolved; nested and mixed quote styles need dedicated tests before use beyond research.
- The active-only projection can discard antecedents or contrast context. No MiniLM comparison has been run and no representation variant is selected.
- No calibration model, arbiter, 5x4 evaluation, 184-case retuning, holdout access, or production integration was performed in this step.

## Adversarial clause suite and representation-comparison status (2026-12-07)

A separate domain-neutral adversarial suite now covers 24 authored probes across negation, contrast, attribution, quotation, temporal deferral, superseded intent, hypotheticals, ambiguous scope, correction, sequence, multi-intent wording, Unicode apostrophes, and anaphoric reference. The complete case matrix passes. The combined v1.3 adapter, v1.4 evidence and adversarial tests total 21 passing tests; Ruff passes.

A context-preserving projection was added. It retains active clauses and may additionally retain an immediately preceding unresolved clause as explicitly context-only when an active clause contains an anaphoric reference. Negated, quoted, deferred and superseded clauses are not reintroduced. Context-only status is preserved in the projection metadata and is not recast as positive intent evidence.

The three-way MiniLM comparison runner was prepared for full utterance, active-only and context-preserving inputs with five-fold out-of-fold prototypes and no threshold tuning. It could not be executed: the connected Mac currently lacks `numpy`, `scikit-learn`, `torch` and `sentence-transformers` in both the system Python and the repository virtual environment. No packages were installed and no model inference occurred. Consequently, there are no MiniLM comparison results and no representation variant is selected.

Important observed limitation: a partial quotation embedded inside an otherwise active request can cause the entire clause to remain unresolved. This conservative behavior can discard useful request context. It is a known false-exclusion risk to investigate, not a reason to relax quotation suppression without further tests.


## Exploratory MiniLM comparison and clause evidence frame (2026-12-07)

The prepared three-way comparison has now run offline on the already-inspected 184-case development set using five-fold stratified OOF prototypes (seed 20261207), CPU-only, with no threshold tuning or calibration:

| Representation | Mean 5:1 cost | False accepts | False abstentions | Coverage |
|---|---:|---:|---:|---:|
| Full utterance | 2.391304 | 88 | 0 | 100.0% |
| Active-only | 1.733696 | 58 | 29 | 78.26% |
| Context-preserving active | 1.733696 | 58 | 29 | 78.26% |

Active-only reduces MiniLM false accepts by 30 but introduces 29 false abstentions. Its cost remains worse than the previously observed v0.1 baseline of 1.250000. Context-preserving active is identical because no example triggered the explicit anaphoric-context retention rule. This is exploratory evidence only: the development set has already been inspected and its authoring/annotation independence limitations remain. No representation is selected or promoted. The sealed holdout remains untouched.

A separate `v1_4_clause_evidence_frame.py` prototype now defines a typed `ClauseEvidenceFrame` with explicit per-strategy supporting and opposing clause indices, active clause indices, an `active_conflict` diagnostic and a narrow `missing_referent` diagnostic. Strategy support is never inferred from raw words in this module: it must be supplied by a provenance-bearing upstream extractor. Opposing evidence must reference a clause already tagged `negated`; support must reference an `active_current` clause. Symmetric-priority markers are insufficient on their own: the conflict predicate also requires at least two distinct explicitly supported strategies. Empty active projection and fully opposed supported strategies are separately represented as conflict diagnostics.

The missing-referent detector is intentionally narrow and heuristic. It detects selected imperative forms followed by unresolved demonstratives/pronouns; it does not perform coreference resolution. These predicates are not a calibrated arbiter, response decision, or safety control.

Validation after this addition: 29 tests pass across the clause frame, adversarial suite, evidence representation and v1.3 adapter tests. Ruff passes for all touched research modules. No calibration model has been fitted. The proposed 5x4 calibrated-probability experiment is deferred until an independent, properly annotated development set and a leakage-safe calibration protocol are available. The current 184 examples may support exploratory diagnostics only and must not be used to claim confirmatory performance or justify a holdout run.

Runtime: isolated research virtual environment at `/Users/aiden/.venvs/solaceo-v1.4-research`; Python 3.12.16, Sentence Transformers 3.4.1, PyTorch 2.15.0, scikit-learn 1.6.1, NumPy 2.5.5. MiniLM inference ran offline on CPU. No production environment, source, model weights, safety policy, permissions, provider configuration or deployment state was changed.

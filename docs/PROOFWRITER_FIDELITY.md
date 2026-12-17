# ProofWriter translation fidelity (Phases 8 and 10)

Written 17 Dec 2026, before any model call on this sample.

## Question

The 18/18 ProofWriter result shows the Horn solver is right about the model's own formalization.
It does not show the formalization matches the English. This study measures that gap, using the
benchmark authors' structured theory (`triples`, `rules`, question `representation`) as the reference.

## What is already measured, with no model

- `translation_fidelity.py` parses the reference for all 20,030 questions in the official OWA
  depth-5 test split with no failures.
- Given the reference written as a formalization, `proofwriter_trial.classify` returns the gold
  label on all 20,030 questions (5,688 true, 5,688 false, 8,654 unknown). So the solver is not a
  source of error. Any wrong answer from the pipeline comes from translation.
- Reference rules mark "not" in a rule body with `~`; it is treated as explicit negation, which is
  what `-` means in the model's schema.

## Sample (frozen by `scripts/proofwriter_fidelity.py freeze`)

- Source: ProofWriter V2020.12.3, OWA depth-5 test split, release archive SHA-256
  `bbc5694901e8306d0bd659aa1ad53ccfd02c201864f4b320ffa3777827d1fc26`.
- Seed 20261217, 60 questions (20 true, 20 false, 20 unknown), one per theory.
- True and false items need proof depth 3 or more, as in the earlier trial.
- The 18 theories of the earlier 18-item trial are excluded by ID.
- Manifest hashes: questions `aecdd88b…d7e7`, references `c27a5b67…075f`.

## Run

One `claude-haiku-5-5` call per item with the same prompt and 5,000-token ceiling as the earlier
Solaceo arm. Budget about USD 0.02, hard cap USD 0.18 across four workers. No retries, no tuning.

## Outcomes, fixed in advance

1. Primary: the share of items whose formalization is faithful (every reference fact and rule
   present, nothing invented, no polarity flipped, no rule reversed, query exact), with a Wilson
   95% interval.
2. Label accuracy for faithful and for unfaithful formalizations. This shows how often the
   solver gives a confident wrong answer after a bad translation.
3. The error mix: missing, invented, flipped facts, missing, invented, reversed rules, query errors.

This study describes the translation. It has no pass or fail threshold for Solaceo. Prompts and
fixes are designed on the dataset's train and dev splits, never on this test sample, and a fix is
judged on a fresh test sample drawn afterwards.

## Limits

Surface forms are normalised (case, underscores, a leading `is_`, a plural `s` on relations), so a
different spelling is not counted as an error, but a different word is. The reference is the
benchmark's own annotation. Haiku's earlier exposure to this public benchmark is unknown.

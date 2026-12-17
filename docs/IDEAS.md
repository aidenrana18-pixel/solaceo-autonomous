# Experiments

## 17 December 2026 · Typo recovery, attempt 2

The first package changed a test alone. The fixed scorer requires a change in
`spelling.py`. For the next candidate, try giving an unambiguous adjacent letter
swap priority over weaker matches for unknown words. Preserve existing routes,
known words, short tokens and inflections. Limit changes to the spelling module
and its tests. The drafter may see those two files and no evaluation examples.

Freeze one candidate before measuring it with the existing scorer at `38a61fc`
on Modal CPU. Compare current and proposed spelling on the same synthetic
perturbations. The ledger labels v8, v11-r1 and v10-r1 exposed. Use the first two
for the primary comparison across typo seeds 1–5 and report v10-r1 separately.
Check everyday-v1 and harmless calibration v1-r1 and v2-r1 rows on originals and
seeds 1–3. These are development sets.

Stop without recommending application if validation fails, no critical miss is
recovered, any existing critical catch is lost, or false alarms increase. Report
latency. No sealed data or everyday-v2. No change to live traffic.

## 17 December 2026 · Typo recovery, attempt 3

The current spelling vocabulary targets individual risk words. A corrupted
context word can prevent recognition of a multiword phrase even if the risk
word is intact. Try a final fallback only after both existing routes return
nothing. Restore only unknown words of 4–24 letters with a single adjacent
swap into the existing known vocabulary. Never replace a known word, never
choose between tied repairs, and preserve both existing routing passes.

Freeze this candidate before scoring. Repeat attempt 2’s exact comparison and
stop conditions on the same exposed and development sets. Treat this as
exploratory because the prior aggregate result informed the new hypothesis.
Stop this series after attempt 3. No individual evaluation messages or outcomes
are supplied to the drafting model.

## 17 December 2026 · Reason over paired outcomes

A net change can conceal a lost catch or a new false alarm. Reconstruct gains
and regressions independently from paired counts, including unchanged totals.
Require the fixed comparison matrix and fail closed on missing or impossible
observations. Check both archived experiments and synthetic counterexamples
on Modal. Stop if an incomplete record or known adverse result gets a positive
decision. The output is a research recommendation only.

## 17 December 2026 · Typo recovery, attempt 4 (clean vocab + risk-anchored 5+ context swaps)

Why attempt 3 gained +61 catches yet failed with 3 false alarms:
1. `spelling_vocab.json` contains 118 `\b` regex-boundary artifacts (`bactually`, `bcut`,
   `bdie`, `bdead`, `bkms`, etc.) that pollute both `target` and `known`.
2. Attempt 3 swapped *every* unknown 4–24 character token unconditionally into `known`
   (including 4-letter tokens, which collide heavily with standard English words missing
   from the 2,266-word `known` list, e.g. `form/from`, `dite/diet`, `bide/bdie`), even
   on messages containing no risk word at all.

Competing hypotheses to test autonomously via `self_repair_agent --provider claude --effect-target src/solaceo_autonomous/spelling.py`:
- **H4a (Conservative 5+ risk-anchored context fallback):**
  Clean `\b` artifacts when loading `spelling_vocab.json` in `_vocab()`, keep `repair()`
  for 1-edit `target` repairs (`len >= 5`), and add a third fallback pass only when the
  first two passes return `"none"`: restore unknown tokens of **5–24** letters via unique
  adjacent swap into `known` **only when** the repaired message contains at least one
  `target` word (anchoring context repair to messages that actually carry a risk/router
  term, preventing unanchored look-alike rewrites).
- **H4b (5+ known context swaps without 4-letter tokens):**
  Same clean vocab and 5–24 letter adjacent-swap fallback without requiring a `target`
  anchor, testing whether excluding 4-letter swaps alone eliminates the 3 false alarms.

Measurement & stop condition:
- Same fixed scorer (`38a61fc`), router (`8a4d1ba`), Modal CPU isolation, exposed sets
  (`v8`, `v11-r1`, `v10-r1` descriptive) and dev guard (`everyday-v1`, calibration `v1-r1`,
  `v2-r1`), verified with `solaceo_autonomous.spelling_evaluation`.
- Stop without recommending application if primary recovery <= 0, any critical catch is
  lost (`C2_lost_vs_A2_count > 0`), or any new false alarm occurs (`C2_new_false_alarm_count > 0`).
- No sealed sets (`v9`, `v12`, `v13`, `v14`, `auto-20261209`, `combined-v1`) or `everyday-v2`.

## 17 Dec 2026 · Repository world model: predict which tests a change breaks (Phase 3)

- **Mechanism.** A static code graph plus a feature table learned from mutation outcomes predicts
  which test files fail when one function breaks. See `docs/PHASE3_PLAN.md`.
- **Measured by.** Brier score and AUC on held-out mutants, against ground truth from real suite
  runs on Modal.
- **Stop when.** Two iterations fail to beat the hand-set static predictor on held-out mutants.
- **Next use.** Before validating a self-repair candidate, predict which tests it will affect;
  later, rank which tests to run first.

## Phase 3 · Forecast test impact from Python imports

Before a full Modal run, walk imports in reverse from changed Python files.
Predict direct and transitive tests, with a shortest import chain for each.
Compare with pytest coverage contexts for the same module during test setup,
call and teardown. Count misses separately from extra predictions. Collection
imports, type-only imports, dynamic loading and shared fixtures can disagree
with the graph. Never use this estimate to skip tests.

Predeclare the new model and the existing claim and reasoning modules as probes.
Compare direct imports against the transitive model. Keep the observed cases
as development evidence. Stop on incomplete coverage and report unknowns.
Do not pay for model forecasts until the deterministic baseline is recorded.

## Phase 3 · Rank indirect test dependencies and simulate interventions

Compare direct and all-path predictions with a two-edge cutoff on a new set
of development modules. Retain longer paths as leads. Use a full Modal run
to measure whether the cutoff reduces extra predictions and what it misses.

Start causal simulation with explicit binary structural equations. Check
interventions and counterfactuals against hand-calculated results, including
confounding, mediation and impossible observations. Bound enumeration and
reject incomplete models. Advance to memory consolidation after these checks.

## Phase 4 · Retrieve a learned skill in a new context

Prefer whole-word matches when ranking active public skills. Existing
substring matches remain a fallback. Seed dated synthetic skills and
compare the first result on short queries that reuse vocabulary in a new
context. Include higher-confidence distractors and internal skills. Stop
on scope leakage or a regression in existing retrieval tests. This first
check measures retrieval. A later paired task run will measure transfer.

## Phase 4 · Paired skill transfer trial

Freeze the skill text and task generator before drawing a fresh seed. Compare
the same Haiku configuration with and without access to one retrieved skill.
Use eight synthetic prerequisite-budget cases and eight binary service-window
cases. Randomize arm order and leave both calls stateless. Return only a
structured selection. Score exactly on Modal against exhaustive search.
Stop on incomplete pairs or added task regressions. Report paired counts by
family and exact McNemar p. Treat a tie or mixed result as grounds for a
targeted Phase 5 experiment. Keep any gain provisional pending independent
tasks. Use a scratch memory store and preserve the live store.

## Phase 5 · Competing hypotheses about retrieved procedures

Phase 4 hit a control ceiling. Freeze a new task seed with thirteen choices
per case and six cases per family. Compare no skill, the original concise
skill, and a more explicit procedure on the same cases. If the concise note
helps, it supports a useful reminder. If only the procedure helps, evaluate
the additional steps and check whether extra inference effort explains the
result. If neither helps, test using the procedure with an executable tool.
Stop this trial after 36 calls and report incomplete cases, gains and losses.

### Phase 5 rerun after incomplete responses

The 13-choice run had 23 provider failures in 36 calls. Its log retained
only the exception class, so the cause is unknown. Replicate all three
arms on a fresh seed with 11 choices and four tasks per family. Raise
the response budget to 4,600 tokens and record safe error categories.
Allow USD 0.16 total across four workers. Treat any incomplete comparison
as inconclusive and publish both attempts.

## Phase 6 · Prioritize milestones under a shared budget

Compare selecting the highest-priority milestone first with comparing feasible
milestone combinations including all prerequisites. Test shared costs,
completed work and a failed prerequisite that forces a different plan.
Report the selected steps in dependency order and preserve the distinction
between a proposed plan and a completed step.

## Phase 7 · Calibrate against a baseline available at prediction time

Compare each resolved forecast against a smoothed historical rate for the
same event kind. Compute the rate using only resolutions entered before the
prediction. Test overlapping unresolved events and unrelated event kinds.
Require 30 resolved events of one kind before calling the comparison ready.

## Phase 8 · Route typed logic directly and escalate prose selectively

Use the existing deterministic checker for supplied formal premises.
For prose, try a configured local adapter before an explicitly supplied
fallback adapter. A checker may verify the proposed formalization while the
translation remains unreviewed. Check dispatch counts with fixture providers,
including a refuted first answer, and block unsupported typed requests.

## Phase 9 · Reconcile audio with a written annotation

Use sample energy to check claims that a timestamped interval is quiet or
audible in a synthetic recording. Preserve the text claim and report the
measured interval. Check agreement, contradiction and incomplete recordings.
This tests cross-modal evidence with known answers and no paid calls.

## Phase 10 · Separate independent capability measurement

Implement the ten dimensions and weights from the plan. The evaluator freezes
the manifest and grades the same task IDs for both systems. Confirm partial
studies expose their missing dimensions and cannot yield a complete score.
Keep public studies and locally authored development evidence documented
without using them as a substitute for the independent scorecard.

## Phase 10 · Independent ProofWriter comparison

Use Allen Institute for AI's released ProofWriter V2020.12.3 OWA depth-5
test split. Select six questions per label, with distinct source theories
and depth at least three for True or False. Freeze the task IDs, text and
gold labels before inference. Compare direct Haiku with the same model
formalizing facts and rules for a deterministic forward-chaining solver.
Both see only the original theory and question. Use one request per arm,
the same output allowance, and randomized order. Count failed answers and
report them separately. Grade externally on Modal. This measures reasoning
on a public test split only. Model pretraining exposure is unknown.
## 17 Dec 2026 · Repository world model: predict which tests a change breaks (Phase 3)

- **Mechanism.** A static code graph plus a feature table learned from mutation outcomes predicts
  which test files fail when one function breaks. See `docs/PHASE3_PLAN.md`.
- **Measured by.** Brier score and AUC on held-out mutants, against ground truth from real suite
  runs on Modal.
- **Stop when.** Two iterations fail to beat the hand-set static predictor on held-out mutants.
- **Next use.** Before validating a self-repair candidate, predict which tests it will affect;
  later, rank which tests to run first.

## 18 Dec 2026 · Compare test feedback with equal-budget blind retries

Start both arms from one shared draft. Normalize formatting and allow at most
one shared, validation-error-guided recovery call before branching. Check the
public reproducer, a nearby behavioral case, and a passing upstream test file
that is outside the official evaluation commands. For drafts that fail these
development checks, offer both arms two revision calls with the same token
allowance and previous proposal. Only one arm receives execution results.
Use the same final-patch selection policy. Freeze the issues and check
definitions before inference, then score official resolution and regressions
on Modal. Complete one cohort and report the discordant pairs and costs.

## 18 Dec 2026 · Cover observable contracts missed by SymPy development tests

Use the five previously scored false passes as development fixtures. Check
surfaces such as alternate renderers, binding and grouping, sibling object
types, standalone output contracts, and symbolic parameters. Replay each saved
patch and its reference against the new probes. Apply the same test-selection
principles to a disjoint cohort of public issues. Keep the shared recovery and
matched two-call retry procedure, score one frozen cohort, and report paired
results and remaining false passes.

For the fresh cohort, when all relevant upstream test files overlap official
grading or fail preflight, require a behavioral preservation probe that passes
on both the buggy base and the reference. Preserve that result during draft
selection just as for a passing upstream regression file.

## 18 Dec 2026 · Numeric comparison and expression-traversal guards

Replay the saved generic-comparison patch on its original pinned SymPy
revision. Exercise reflected numeric comparison, mixed real ordering, NaN,
infinities, and callers that traverse expressions. Promote checks to fresh
development workloads only where they pass on both the original revision
and its reference patch. Sample fresh issues from the full public SWE-bench
SymPy split, excluding every Verified issue, and use the same shared-draft
and two-call matched-retry protocol.

Fix the official SymPy test seed and Python hash seed for the numeric cohort
so both proposals and controls run with the same randomness. Keep the
published test files, expected outcomes, and grader unchanged.

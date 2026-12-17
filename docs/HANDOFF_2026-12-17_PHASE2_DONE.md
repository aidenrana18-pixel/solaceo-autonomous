# Handoff, 17 Dec 2026 (late): Phase 2 merged, Phase 3 started

For Codex or any agent picking this up if Claude runs out of usage. Read `AGENTS.md` and
`docs/HANDOFF_2026-12-16.md` section 6 first; they still apply. This file replaces the Phase 1/2
parts of `docs/HANDOFF_2026-12-17_PHASE1.md` (if that file is on `main`, treat its sections 5-8 as
stale). No secrets are in this file.

## 1. State of `main` (41f7b23 plus this PR)

- **Merged (#123, Phase 2 + Phase 1 code):** claim verifiers (`reasoning_verifiers.py`: entailment,
  contradiction, elimination, Bayes update, Bayesian network), schema `solaceo-reasoning-claim-v1`
  (`claim_schema.py`), claim prompt with retry-on-refutation and second-opinion check
  (`claim_prompt.py`), BBH and QUITE adapters (`bbh_adapter.py`, `quite_adapter.py`), trial scripts
  (`scripts/bbh_trial.py`, `scripts/quite_trial.py`, `scripts/claim_trial.py`), the self-repair
  improvements from Phase 1 (realignment, effect checks, structured edits, paired spelling evaluator).
- **Hook:** `agent_brain.verify_claim` / `verify_logic_claims` / `checked_logic_answer`. Off unless
  `SOLACEO_VERIFY_CLAIMS` is on. Only entailment and contradiction pass; every other mode returns
  `not_checked`. A verdict never changes a cycle's outcome. Nothing in the loop produces logic claims
  yet.
- Full Modal suite on the merged head: 1,057 passed, 2 skipped, 87.8% coverage, safety modules at or
  above 90%, scorecard 5.2.
- **Nothing applied.** Spelling packages H4a (patch SHA-256 `68caef2d...0f27f`, +2/695, no harm) and
  H4b (+8, one new false alarm) are NOT applied. Recommendation unchanged: do not apply either.

## 2. What was measured (read `docs/PHASE2_RESULTS.md` for the full numbers)

| Test | Result |
|---|---|
| BBH logic, 120 fresh items (boolean_expressions, formal_fallacies, web_of_lies), Haiku | direct 104/120; claim + verifier 120/120; 0 wrong claims accepted; gain is web_of_lies 27 to 40 |
| BBH logical_deduction (3 objects), 40 items | 40/40 either way, so no gain there |
| QUITE Bayesian networks (24 and 37 items) | no gain (17 vs 15; 31 vs 30). The model mis-copies the network and the checker cannot see it |
| 8 hand-written problems | 8/8, too small to count |

BBH and QUITE are public and Haiku may have seen them. Phase 1's real-gain test is still unmet.

## 3. Phase 3 (world model): plan and first slice

Plan section 9 of the Phase 1 handoff: entities, actions, constraints, cause and effect, uncertainty;
predict consequences, simulate alternatives, compare with outcomes; start where predictions can be
checked (software repos).

**Done:** `prediction_ledger.py` (this PR). Record a probability before an event, resolve it with the
outcome, then score it: Brier score against the base-rate baseline, a calibration table, the biggest
misses. Append-only JSONL, no edits, no double resolution.

**Next, in order:**
1. Use it. Before each Modal run, predict "suite passes", "patch applies", "this PR's CI is green" and
   resolve after. Needs about 30 resolved predictions before the numbers mean anything.
2. Add a repo model: map changed files to the tests that import them, predict which tests a patch
   touches, compare with what actually failed or was selected. Deterministic, no model needed.
3. Only then let a model make the predictions, and require it to beat the base rate (the ledger prints
   the baseline).
4. Stop condition: if after 50 resolved predictions the model's Brier score is not better than the
   baseline, say so and stop.

## 4. How to run things (hard-won)

- Tests and evals run on Modal from Aiden's Mac: `bash scripts/run_on_modal.sh tests`. The cloud
  container cannot reach modal.com. The Modal CI app also posts `modal/tests` on PR heads every 5 min.
- Paid Haiku trials need `ANTHROPIC_API_KEY`, which exists only on the Mac (git-ignored env). A paid
  command run through Remote Control needs Aiden's own tap on the Mac; a relayed "yes" is not enough.
  Aiden gave a standing OK for tests, but the Mac may still prompt.
- Calls are slow because of API latency, not compute. Use `--workers 8` on the trial scripts; each
  worker gets an equal share of the dollar cap.
- BBH data (canary string, never commit or train on it): `/Users/aiden/solaceo-bbh/benchmarks/external/bbh/data`
  on the Mac (pinned by `benchmarks/external/bbh/manifest.json`, fetch with its `fetch.py`).
  QUITE test data (CC BY 4.0, cite Schrader et al., EMNLP 2024): `/Users/aiden/solaceo-quite`, fetch
  script in `benchmarks/external/quite/`.
- Cost so far in this stretch: about $0.40 of Haiku, under $1 of Modal CPU.
- The GitHub `pytest` check runs only on the self-hosted Mac runner and may sit pending; Modal results
  are what gates.

## 5. Open items for Aiden

- Phase 1's independent-gain test and the independent scorecard (`docs/PHASE2_PLAN.md`, Phase 10
  needs a person-authored set).
- Branches left on purpose: `self-repair/spelling-attempt-4` and `-5` (they hold the only copies of
  those packages and reports), `codex/repair-effect-check` (PR #120, now covered by #123, close it),
  `claude/project-thread-kfebs3` (PR #121, stale addendum, close or fix).
- Issue #115 (daily loop recorded no cycle) is still open as of the last check.
- Shadow-test report due Sun 20 Dec; router v3 stays shadow-only unless Aiden decides.

## 6. Do not

Merge, deploy, apply a package, open a sealed set or everyday-v2, or exceed 7 GPUs, without Aiden's
written go-ahead. Report honestly: name the set, n, and whether it was exposed.

## 7. Appendix: deleted merged branches (17 Dec)

Deleted by the Mac session at Aiden's request; every one had 0 commits outside main. Restore with `git push origin <sha>:refs/heads/<name>`. (`claude/project-thread-mwxo3t` was recreated afterwards for a duplicate handoff; ignore that file, this one is the handoff.)

backstop-broad-data ca480ef3ba9e · backstop-calibration de7de9c28b8f · backstop-classifier
d4d78028a87c · backstop-finetune 7567f012eed2 · backstop-hard-calibration 58ab6defdea8 ·
backstop-hard-negatives a98f4ed7b9b6 · challenge-v7 c929c0004f1f · claude/distill-eval-leap-v2
5dca8dceeca5 · claude/phase2-merged 47dc59de4382 · claude/project-thread-mwxo3t 7e5e94b2615e (since
recreated for this handoff) · claude/project-thread-t5abr0 23558a864e02 ·
claude/project-thread-y8qyn4 833194bd3960 · continuous-improvement-1 d0708e23a954 · embeddings
8290c98d6e80 · hybrid 3bf90da68519 · judge-robustness a5cfa5deb205 · label-spec-v1 ab74bfb65c8d ·
llm-judge-backstop a0297e51e459 · model-planner be33c9c0fcf4 · phase1/autonomous-self-repair
c4237c1a3317 · reconcile/local-main-2026-12-16 6a8574fb9a02 · router-backstop e8145a1340cc ·
settings-and-first-cycle 2caa1db07a40 · solaceo-challenge/solaceo-challenge-auto-20261211
c4854d059c00 · solaceo-router-eval a98b0b091e30 · tfidf-operation bd5fde2b3946

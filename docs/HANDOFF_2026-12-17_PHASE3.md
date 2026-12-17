# Handoff, 17 Dec 2026 (09:15 Sydney): Phases 1–2 done, Phase 3 starting

Read this first, then `docs/HANDOFF_2026-12-16.md` section 6 (the standing Codex runbook, still
in force). Log your work in `POST_HANDOFF.md`. No secrets are in this file.

**Status at 22:12 UTC 16 Dec (09:12 Sydney 17 Dec):** Aiden paused Phase 3 ("Let's not start phase 3") after its first part had already run. **Do not do more Phase 3 work** until he decides between three options: keep it in PR #125, split it out of #125, or drop it. Claude stopped at Aiden's request because its usage limit is nearly reached. Codex takes over from here.

## 1. Where we are on the ten-phase plan

The plan is Aiden's ten phases (listed in full on PR #121, `docs/HANDOFF_2026-12-17_PHASE1.md`
section 9): 1 self-improvement, 2 reasoning engine, 3 world model, 4 continuous learning,
5 autonomous research, 6 long-horizon planning, 7 metacognition, 8 hybrid architecture,
9 multimodal, 10 independent general-capability evaluation.

| Phase | State | Evidence |
|---|---|---|
| 1 Self-improvement | **Done, no gain applied.** The loop ran end to end: package → isolated Modal scoring → verified stop-rule verdict. | Spelling attempt 4 (H4a) passes narrowly (+2/695, 0 lost, 0 new false alarms); attempt 5 (H4b) stops (+8/695, 1 new false alarm). Neither is applied. Recommendation: leave both unapplied. `docs/LEARNINGS.md`, branches `self-repair/spelling-attempt-4`, `-5` |
| 2 Reasoning engine | **Done, merged (PR #123, main 41f7b23).** | Claim + deterministic checker on 120 fresh BIG-Bench Hard logic items: Haiku 104 direct → 120 checked, 0 false passes. No gain on QUITE Bayesian networks. `docs/PHASE2_RESULTS.md` |
| 3 World model | **First slice done (PR #125, not merged).** It predicts which test files a code change breaks. Next: use it in the self-repair loop (section 3, 'Later slices'). | Two pre-registered runs (80 and 120 mutants) on Modal CPU. On held-out mutants the learned model with coverage and mutation kind scored Brier 0.0055, against 0.0416 for static. `docs/PHASE3_RESULTS.md` |
| 4–10 | Not started. | — |

## 2. State of the repos (17 Dec, 09:15 Sydney)

- `main` = 41f7b23. Full Modal suite on it: 1,057 passed, 2 skipped, coverage 87.8%, safety
  modules ≥ 90%, scorecard 5.2 (unchanged).
- Open PRs, none merged: #120 (Codex effect check; its change is already in main via Phase 1),
  #121 (17 Dec handoff addendum), #122 (AWS migration plan, planning only). Merging any of them is
  Aiden's call.
- Unmerged branches kept on purpose: `self-repair/spelling-attempt-4` and `-5` (packages and
  scoring reports for attempts 4–5), and `claude/project-thread-cyzcpb` (the coordinator's
  parallel BBH and QUITE adapter, superseded by what merged). `autonomous-results`, `codex/*` and
  all other unmerged branches are untouched.
- **26 fully-merged remote branches were deleted on 17 Dec at Aiden's request.** Every commit is
  in `main`. To restore one, run `git push origin <sha>:refs/heads/<name>`. The list is in
  appendix A.
- External data (git-ignored, not in any repo): BBH logic tasks at
  `benchmarks/external/bbh/data`, and QUITE at `benchmarks/external/quite/data`. Recreate them with
  each folder's `fetch.py`; it checks SHA-256 against the manifest. A copy of the QUITE test split
  is in `/Users/aiden/solaceo-quite`.
- Standing approval (Aiden, 17 Dec): **tests and small capped evaluations need no per-run
  approval.** That covers Modal CPU runs and Haiku trials with a budget cap. Merges, deploys,
  applying packages, sealed sets and everyday-v2, governance/gates and pushes to main still need
  his explicit OK.

How to run a Haiku trial without printing the key: `_setting()` reads the environment or the repo
root `.env`, not `assistant/.env`. So export it inline:
`export ANTHROPIC_API_KEY="$(grep '^ANTHROPIC_API_KEY=' assistant/.env | cut -d= -f2-)"`. The time
goes on the API, not on compute, so run trials on the Mac with `--workers 8`. Each worker gets an
equal share of the budget cap, so the total cap still holds. Run tests on Modal with
`MODAL=~/.venvs/modal/bin/modal bash scripts/run_on_modal.sh tests`.

## 3. Phase 3 plan: a world model for software repositories

Goal (from the plan): entities, actions, constraints, cause and effect, uncertainty. Predict
consequences, compare them with what actually happens, and learn from the errors. Start where
predictions can be checked: this repository.

**First slice, the "test-impact world model":**

1. *Entities and structure.* Parse `src/` and `tests/` with `ast`: modules, functions, imports,
   and which test file imports or calls what. No model calls.
2. *Action and prediction.* For an action "mutate function F" (a deterministic, synthetic
   mutation, e.g. flip a comparison or return a constant), predict which test files will fail,
   with a probability for each.
3. *Ground truth.* Apply the mutation in an isolated Modal CPU container, run the full suite,
   and record which test files actually fail. Fan out with `.map` over CPU containers (no GPUs).
4. *Learning from prediction errors.* Update a learned table (function → observed failing tests)
   from a training set of mutations. Measure on a held-out set of mutations of other functions.
5. *Measure* precision, recall, calibration (Brier score) of predictions on held-out mutations:
   - static import-graph baseline
   - static + learned model
   - a "predict everything" floor

**Success:** the learned model beats the static baseline on held-out mutations (recall at equal
precision, and Brier score), with predictions written down before the run.

**Stop:** if after two iterations the learned model does not beat the static baseline on
held-out mutations, record the negative result in `docs/LEARNINGS.md` and move on.

**Why this first:** it is cheap (CPU only, no paid model calls), the ground truth is exact, and
the system does not author it. It also plugs into Phase 1: the self-repair agent can predict a
patch's test impact before paying for Modal validation.

**Budget:** about 40–80 mutations, each a ~50 s CPU suite run, fanned out over Modal CPU
containers. That's well under US$1.

Later slices: predict a self-repair patch's validation outcome before running it, then compare
with the real outcome. After that, predict effects in a controlled simulation (the existing
benchmark worlds).

## 4. If you are Codex picking this up

1. `git checkout main && git pull --ff-only`, then read this file and section 6 of the 16 Dec
   handoff.
2. Check whether a Phase 3 branch exists: `git branch -r | grep phase3`. Continue on it, or start
   `codex/phase3-world-model` from `main`.
3. Build step 1 (pure Python, with tests), run the tests on Modal, then steps 2–5. Write the
   measurement and the stop rule into `docs/IDEAS.md` before running.
4. Open a PR and report to Aiden in one paragraph: result first, set and n, cost. Never merge.

## Appendix A: deleted merged branches (name, tip)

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

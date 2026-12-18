# Handoff, 18 Dec 2026 (Sydney): Codex's campaign and SymPy repair work

Codex ran out of usage before writing a handoff. Claude rebuilt this from PR #142 (branch
`codex/campaign-current-main`, head `c4b1061`, last push 17 Dec 17:13 UTC = 18 Dec 04:13 Sydney) and its
`POST_HANDOFF.md` entries. Read `AGENTS.md` first; its rules still apply. No secrets here.

## 1. Where the work is

- **PR #142, open, not merged.** 18 commits, +6,286/-1, 38 files, based on `main` at `3626b9b`.
  It contains all of PR #137 (campaign runner + campaign 1 results), so **#137 is superseded**: close
  it when #142 merges.
- Codex's Mac (`Aidens-MacBook-Air`) was offline to Desktop Commander at the time of writing, so
  **any uncommitted work after `c4b1061` was not checked.** On the Mac run
  `git -C ~/solaceo-autonomous status` and check Codex worktrees under `~/.codex/worktrees/`.
- No GitHub checks ran on #142 (CI is on Modal by rule). Codex's Modal run on `043372a`:
  **1,738 passed, 2 skipped, 95.16% coverage**, every safety-module floor passed. The later commits
  (`587c521`..`c4b1061`) add study scripts and one guard commit (`4352d42`) and were not re-run as a
  full suite: run the full Modal suite on `c4b1061` before merging.

## 2. What #142 adds

- Campaign runner on current `main`: `src/solaceo_autonomous/campaign/` (budget, guard, sandbox,
  worker, runner, receipts, stats, rating, publish, ProofWriter and QuixBugs tracks), CLI
  `scripts/campaign.py`, Modal no-network worker `scripts/modal/campaign_sandbox.py`, docs
  `docs/CAMPAIGN_PLAN.md` (Aiden's plan, verbatim) and `docs/CAMPAIGN_RUNBOOK.md`.
- Boundary tests: `tests/test_campaign.py`, `tests/test_campaign_boundaries.py` (sandbox dispatch,
  label visibility, budgets, model failures, dev feedback, promotion decisions).
- Campaign 1 report in `docs/reports/campaign-1/` (ProofWriter 149/150 both groups vs direct 136/134;
  QuixBugs saturated 28/28).
- **miniF2F pilot** (`scripts/minif2f_pilot.py`, `scripts/modal/minif2f_grade.py`, Lean kernel and axiom
  check, 12 frozen theorems) and **HumanEvalFix pilot** (`scripts/humanevalfix_pilot.py`, held-aside
  EvalPlus tests). **No results for either are recorded anywhere.** Phase 2 stays capped at 7 until
  miniF2F is measured.
- SymPy repair studies on public SWE-bench Verified issues (scripts `sympy_*.py`).

## 3. SymPy results (Haiku, Modal grading, all public issues that may be in training data)

| Study | n | Baseline | Loop / feedback | Note |
|---|---:|---|---|---|
| Pilot: one-shot vs campaign loop | 7 | 5/7 | 6/7 | Only win came on the loop's *first* draft (issue 24562), so feedback gave nothing. McNemar p = 1.0 |
| Shared first draft, ± test feedback | 27 | 16/27 | 16/27 | Feedback changed 3 patches, 0 official changes |
| Matched retry budget: shared / blind / test-guided | 20 | 11/20 | 11/20 blind, 11/20 guided | 1/4 on retry-eligible issues each; guided fixed an upstream regression on 20801 |
| Fresh disjoint cohort with stronger contract probes | 9 | 4/9 | 4/9 blind, 4/9 guided | 0/3 on retry-eligible issues; 13091 passed every dev check and failed official |

Plain reading: **test-execution feedback has not beaten equal-budget blind retries on any cohort.**
The main finding is that the development checks give false passes (5 diagnosed in the 20-issue study,
1 more in the fresh cohort), so the loop is limited by test quality, not by retries. Total recorded model
spend for the four studies is about **$0.19** (Modal compute not totalled). Manifest and dataset
SHA-256s are in `POST_HANDOFF.md`.

## 4. Decisions for Aiden

1. Review and merge #142 (after a full Modal run on `c4b1061`), then close #137.
2. Say whether the SymPy feedback line should continue. Codex's own stop rule in `docs/IDEAS.md` was
   "complete one cohort and report"; that is done, with a null result.

## 5. Next, in order (for whichever agent picks this up)

1. Check the Mac for uncommitted Codex work (section 1) and push it to a branch if any.
2. Run the miniF2F pilot (12 theorems, Haiku, Modal Lean grader) and record the result; it is what
   unlocks Phase 2 above 7 under the campaign plan.
3. Run or record the HumanEvalFix pilot.
4. Start campaign 2 per `docs/CAMPAIGN_PLAN.md` (PlanBench/VAL, CLUTRR, LongMemEval, ...). Paid calls
   need `paid_cap_usd` and `modal_cap_usd` in the campaign's `execution.json`, set by Aiden.
5. If SymPy continues: the useful lever is better development tests (contract probes, sibling
   classes, alternate renderers), not more retries.

Other open PRs unchanged: #139 (coverage, likely superseded by #140), #141 (rolling results),
#122 (AWS plan), #121, #120.

# miniF2F and HumanEvalFix pilots, 18 December 2026 (Sydney)

Run by Claude from PR #142 head `c4b1061` (scripts `scripts/minif2f_pilot.py`,
`scripts/modal/minif2f_grade.py`, `scripts/humanevalfix_pilot.py`), unchanged. Model
`claude-haiku-5-5` for both. Grading on Modal in network-blocked workers. Both sets are **public
benchmarks that may be in the model's training data** (exposure unknown). Neither is a sealed set.
Seeds were chosen as the run date, `20261218`, before any model call; Codex had recorded none.

## miniF2F (formal maths, Lean 4 + Mathlib, kernel and axiom check)

- Source: `google-deepmind/miniF2F` at `f0a20e14`, `MiniF2F/Test.lean`, SHA-256
  `8e135204947654a6f5234ee3da830ea7b72337f33dc29229fd8be6c69ac1c0b7`. 240 untouched theorems
  were eligible. The freeze drew 12 with seed 20261218 (`minif2f/study.json`).
- One proof attempt per theorem, max 4,000 output tokens, $0.04 budget per worker (4 workers).
  Reported model spend: **$0.0149**. The Lean grader smoke check passed (`2 + 2 = 4`; only `propext`).
- Modal run: `ap-64xVv0zktPgeewxCtXDaqV`.

| Arm | Verified (n = 12) |
|---|---:|
| Direct (Haiku proof) | **5/12** |
| Deterministic tactic portfolio (no model) | 3/12 |
| Hybrid (portfolio, else direct) | 5/12 |

Verified by direct: mathd_algebra_275, mathd_algebra_452, mathd_numbertheory_207,
mathd_numbertheory_1124, mathd_algebra_304. The portfolio proved 207, 1124 and 304, all of which the
model also proved, so the hybrid adds nothing on this sample.

Caveat on measurement: **5 of the 7 failures returned no proof at all**. The model hit the
4,000-token output limit (amc12_2001_p5, numbertheory_exk2powkeqapb2mulbpa2_aeq1,
mathd_numbertheory_618, amc12a_2008_p25, amc12a_2020_p15). Those count as failures, as the protocol
says. Only 2 proofs were tried and rejected by Lean (mathd_algebra_215, imo_1974_p3). The 5/12 is a
floor for this protocol, not a ceiling for the model. A raised output limit would be a new protocol
and needs a fresh sample. n = 12 is a pilot: the 95% Wilson interval for 5/12 is about 19%–68%.

## HumanEvalFix (Python "missing logic" bugs, EvalPlus inputs held aside)

- Pack: `bigcode/humanevalpack` Python split (164 rows), fetched through the Hugging Face
  datasets-server rows API. The repository now ships parquet, not the JSONL the script expects. The JSONL
  written from those rows has SHA-256 `40f97f2b…9256`. EvalPlus `HumanEvalPlus.jsonl.gz` v0.1.10,
  SHA-256 `272720b9…f101`.
- Preflight on Modal kept 12 of the 19 "missing logic" tasks it tried. It excluded 5 with no
  reproducible bug, 1 where the reference failed its tests and 1 with too few serialisable cases.
  Frozen SHA-256 `6b4304d0…9970` (`humanevalfix/manifest.json`).
- Arms: one-shot vs the campaign repair loop, run in a randomised order per task. Graded on the
  official tests plus 23–24 held-aside EvalPlus inputs per task. Reported model spend: **$0.0081**.

| Arm | Correct (n = 12) | Newly failing cases | Errors |
|---|---:|---:|---:|
| One-shot | 12/12 | 0 | 0 |
| Loop | 12/12 | 0 | 0 |

Discordant pairs 0/0, exact McNemar p = 1. Every loop run stopped after its first draft. **Saturated**:
like QuixBugs in campaign 1, this sample cannot separate the arms, so it gives no evidence for or
against the loop.

## What this means for the campaign plan

- miniF2F is now **measured** (5/12 direct on the frozen 12, public, exposure unknown). The runbook
  makes a miniF2F measurement the condition for Phase 2 to rate above 7. Whether this result
  justifies a higher rating is for Aiden to decide under `docs/CAMPAIGN_PLAN.md`; I changed no rating.
- The useful next miniF2F step is a feedback arm. Lean error messages go back to the model for a
  bounded number of retries, compared against equal-budget blind resamples, on a fresh frozen sample
  with a declared output limit. This is the formal-maths version of the SymPy question, but here the
  checker has no false passes.
- HumanEvalFix "missing logic" is too easy for Haiku to be a useful track. Harder bug types or
  a harder benchmark are needed.

Total recorded model spend for both pilots: **about $0.023**. Modal compute was not totalled.

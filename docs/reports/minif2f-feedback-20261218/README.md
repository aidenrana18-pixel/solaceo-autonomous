# miniF2F: higher output cap, blind retries vs Lean-error feedback (18 December 2026, Sydney)

**Set:** miniF2F test (`google-deepmind/miniF2F` at `f0a20e14`, `MiniF2F/Test.lean`, SHA-256
`8e135204…c1c0b7`). It is **public**, and exposure in the model's training data is unknown. It is not a sealed set.
**Sample:** 24 theorems drawn with seed **20261219** from the 228 eligible theorems that were not among the 12
seen in the morning pilot (`docs/reports/pilots-20261218/`). The sample (`study.json`, SHA-256
`32bd7f10…f24e1`) was committed and pushed in `a107faa` before any model call.
**Model:** `claude-haiku-5-5`, effort low, same prompt as the pilot. **Output cap 16,000 tokens** (the pilot used 4,000).
**Checker:** Lean 4 kernel and axiom check on Modal in network-blocked CPU workers. It uses the same image,
forbidden-token filter and axiom rule as `scripts/modal/minif2f_grade.py`. The smoke check passed before the run.
Code: `scripts/minif2f_feedback.py`, `scripts/modal/minif2f_feedback_grade.py`.

## Design

Each theorem gets one first attempt, shared by all arms. That attempt alone is the **direct** arm. If it fails,
two arms each get **up to 2 more attempts** (equal budget) and stop at the first verified proof:

- **blind:** resample the same prompt.
- **feedback:** show the previous proof and Lean's error messages, then ask for a corrected proof.

## Results (n = 24)

| Arm | Verified | 95% Wilson interval | Extra calls |
|---|---:|---|---:|
| Direct (1 attempt) | **17/24** (71%) | 51%–85% | 0 |
| Direct + blind retry ×2 | **22/24** (92%) | 74%–98% | 9 |
| Direct + Lean-feedback retry ×2 | **22/24** (92%) | 74%–98% | 11 |

- **Truncations: 0** across all 44 calls. The 16k cap removed the pilot's main failure, which was
  5 of 12 theorems cut off at 4k. One first attempt (mathd_algebra_142) failed with a provider error rather
  than truncation. Both retry arms then solved it.
- **Feedback vs blind:** 0 theorems solved only by feedback, 0 only by blind. Exact McNemar p = 1. Both arms
  rescued the same 5 theorems (amc12b_2002_p7, mathd_algebra_484, algebra_amgm_sum1toneqn_prod1tonleq1,
  mathd_algebra_392, mathd_algebra_142). Blind needed fewer calls: 9 against 11.
- Both arms failed mathd_numbertheory_175 and imo_1997_p5.
- **Spend:** $0.039 reported model spend for the whole study. Modal CPU only, not totalled; well under the $2 caps.

## Reading

- The higher output cap plus two retries takes Haiku from 71% to 92% on this fresh sample. The useful levers
  here are **room to finish and more attempts**.
- **Lean-error feedback did not beat equal-budget blind resampling** (22 vs 22, no discordant theorems). This matches the
  SymPy studies: with this model at low effort, extra samples matter, and showing the error adds nothing
  measurable yet. n = 24 with 5 retry-eligible theorems cannot detect a small effect.
- Do not compare 17/24 with the pilot's 5/12 as a gain: the theorems differ, and the cap differs. The fair
  comparison is the truncation count, 5/12 at 4k against 0/24 at 16k.

## Possible next steps (none run)

- A bigger fresh sample, with more retry-eligible theorems so the feedback vs blind comparison has power. The
  remaining test pool is 204 unseen theorems. At about $0.002 per theorem this is cheap.
- A best-of-k blind baseline at k = 5 or 8, to see where plain sampling saturates.
- Feedback with a stronger mechanism: Lean goal states at the failing line, or tactic-level search, rather
  than whole-proof regeneration.

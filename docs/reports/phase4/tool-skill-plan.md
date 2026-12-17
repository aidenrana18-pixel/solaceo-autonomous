# Phases 4–5 follow-up: does a skill transfer better as advice or as a tool?

Pre-registered 17 Dec 2026, before any answers were collected.

**Why a new trial.** In Codex's two trials both arms scored near 100%: 16/16 vs 15/16, and 7/8
in every arm. A test that easy cannot show a gain in either direction.

**Tasks** (`scripts/skill_tool_trial.py`):
- 40 fresh tasks: 20 prerequisite-budget and 20 service-window.
- Each task has 14 items instead of 9, which gives 16,384 possible subsets.
- Each is written as English sentences, so the model cannot copy a JSON block.
- The seed was drawn after this script was committed.
- The tasks file has SHA-256 `e03747de…ffa0`; the seed and that hash are recorded here.

**Arms** (one Haiku call each, order randomized within each task):

| Arm | What the model gets |
|---|---|
| control | The task only |
| advice | The task plus Codex's stored text checklist for that family |
| tool | The model only transcribes the task into JSON; a stored exact solver chooses the items |

**Grading.** Deterministic, against the exact optimum, including its tie-break rules. An error
or an unusable answer counts as wrong.

**Measures.** Correct per arm, plus exact McNemar tests for advice vs control, tool vs control
and tool vs advice.

**Success** (tool skill transfers):
- tool beats control with p < 0.05 and no more than 2 control-only wins;
- tool beats advice with p < 0.05.

**Stop.** If tool doesn't beat control, solver-backed skills aren't worth wiring into memory for
these task families. I'll record that and drop it.

**Cost cap.** US$0.40 (8 workers × $0.05).
Seed: 254838666183

## Result (17 Dec 2026): success rule not met

| Arm | Correct (n = 40) | Prerequisite-budget | Service-window |
|---|---|---|---|
| control | 38 | 19 | 19 |
| advice | 38 | 18 | 20 |
| **tool** | **40** | 20 | 20 |

- **Tool vs control:** 2 tasks only tool got right, 0 only control (p = 0.5).
- **Tool vs advice:** 2 vs 0 (p = 0.5).
- **Advice vs control:** 2 vs 2 (p = 1.0).
- There were no errors or unusable answers. Spend was US$0.061.

**Reading.**
- Even with 14 items in prose, Haiku solved 95% of these tasks unaided, so the test still can't
  separate the arms.
- The tool arm was never worse: it made no transcription mistakes and was always optimal.
- The text advice did nothing measurable. That is now the third null result for advice-style
  skills, after Codex's two trials.

**Decision, per the stop rule.**
- I am not claiming a transfer gain, and I am not tuning these task families further.
- Lesson for Phase 5: synthetic optimization tasks of this size are too easy for the base
  model. A future skill trial needs tasks where the base model is measurably below 80%, checked
  on a pilot before freezing.

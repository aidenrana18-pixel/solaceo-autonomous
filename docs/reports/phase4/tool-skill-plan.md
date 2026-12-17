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

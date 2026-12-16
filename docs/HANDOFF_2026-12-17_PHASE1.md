# Handoff addendum, 17 Dec 2026: Gemini and Phase 1 work

Read `docs/HANDOFF_2026-12-16.md` first, especially section 6 (runbook while Claude is out of
credits) and `AGENTS.md`. This file logs work done after Codex ran out of credits and Gemini ran
out of usage before writing its own handoff. It was written from a Claude thread, with the
Phase 1 details taken from Aiden's message and the Mac's branch state as reported in that thread.

No secrets are in this file.

**Nothing in this file has been applied, merged or deployed.** No self-repair package has been
applied, and no PR has been merged. Every item below is marked as verified or not verified.

---

## 1. Summary

Gemini continued after Codex ran out of credits and started Phase 1 on the Mac in
`/Users/aiden/solaceo-autonomous`, on the local branch `phase1/autonomous-self-repair`. Phase 1
has three parts:

1. Unified effectiveness-check and paired-evaluation updates, plus a new evaluation module and
   an ideas log.
2. Autonomous self-repair attempts at typo recall (`spelling.py`), driven by
   `self_repair_agent`, with a run of its own that is still open.
3. Harder safety checks on the self-repair path, so that a patch cannot pass by touching only
   dead code or tests.

The most recent self-repair cycle (task-312, Hypothesis H4a) was still running when this was
written. It has not been scored.

## 2. What was built on `phase1/autonomous-self-repair`

Source: Aiden's report of the Mac branch. **Not verified from this container**: the branch is
local to the Mac and is not on `origin`. `git cat-file` on `072fb34` and `4aa3e6c` fails in the
clone of `origin/main` used for this PR.

| Item | Where | Status |
|---|---|---|
| Commits `072fb34`, `4aa3e6c`: unified effectiveness-check and paired-evaluation updates | Mac branch | Not verified here; not pushed |
| `spelling_evaluation.py` (paired scorer for spelling candidates) | Mac branch | Not verified here; not on `origin/main` |
| `docs/IDEAS.md` (ideas log, with how each idea is measured and its stop condition) | Mac branch; also present on the Mac's working tree | Not verified here; not on `origin/main` |
| `--- LINES a-b ---` anchors in `source_context` for small files | `src/solaceo_autonomous/self_repair_agent.py` | Present on `origin/main` (around line 304). Whether it matches the Mac commits is not verified |
| Stronger pre-Modal AST reachability check, so a diff that only touches dead code is rejected before Modal | Mac branch | Not verified here |
| `--effect-target` wired into `prepare_validated_durable` and `agent_brain.py` | Mac branch | Not on `origin/main` (grep finds no `effect_target` there); not verified here |
| `draft_patch` token budget 12,000, with a retry at 16,000 | Mac branch | Not verified here |
| Hunk-header realignment when a hunk's old context matches uniquely | Mac branch | Not verified here |
| Blank-line handling: preserve blank lines in `_numbered_chunks` (an `.rstrip("\n")` had stripped a blank line at line 30); tolerate Haiku's collapsed PEP 8 blank lines between top-level functions | Mac branch | Not verified here |
| Structured search-and-replace `edits`, compiled into a diff with `difflib` | Mac branch | Not verified here |
| `SOLACEO_CLAUDE_TIMEOUT=240` (the run at 180 s hit a transient API timeout) | Mac environment | Not verified here |

## 3. Tests: what passed, and what must be re-run

**Modal test suite, app `ap-bOz8appPtQUAgafAytBdRP`:** 981 passed, 2 skipped, 87.8% overall
coverage, every safety module at or above 90.0%, scorecard 5.2.

Caveat: this run was launched early in Phase 1. Later changes to `self_repair_agent.py`
(realignment, blank-line handling, structured edits, the timeout and the test changes that
followed) came after it. **The suite must be re-run on the final head of the Phase 1 branch
before anything from it is merged.**

Earlier intermediate Modal results reported in the thread, for the record:
- 971 passed, with one failure in the realignment unit test (`test_draft_patch_realigns_unique_miscounted_hunk_headers`). The test was then changed to use miscounted hunk counts (`@@ -99,9 +99,9 @@`). The fixed version has not been re-run in a full suite.

## 4. Self-repair runs (H4a, typo recall in `spelling.py`)

Hypothesis H4a: strip `\b`-prefix artifacts from the vocabulary, and add a fallback that swaps
one adjacent letter in an unknown 5 to 24-letter word, only when the message already contains a
risk word. The aim is to improve typo recall on the exposed challenge sets without new false
alarms.

| Task | Result | Notes |
|---|---|---|
| task-216 | Ran; draft hit the old 8,000-token output cap | Budget raised to 12,000 |
| `improvement-20261216T163037Z-87eb2bfb5876` | **Passed Modal validation, but partial** | Real `spelling.py` change (`_vocab()` artifact cleanup). It did not add the `wrap_router()` context pass or tests. Not applied |
| task-224, 237, 248, 252, 260, 275, 281, 300, 308 | Failed or superseded in turn | Each failure led to one of the fixes in section 2 (preflight on a miscounted hunk, blank-line loss, collapsed blank lines, `git apply` rejecting the diff) |
| task-308 | Stopped on a transient API `TimeoutError` at 180 s | Re-launched with the longer timeout |
| **task-312** | **Still running at the time of writing. Not scored.** | Do not treat it as a result. Do not touch it until it has finished |

No candidate from these runs has been scored on the held-out spelling evaluation, and none has
been applied. Scoring needs the `spelling_evaluation.py` scorer, which is on the Mac branch and
not yet on `origin/main`.

## 5. State of `origin/main` when this was written (17 Dec, 04:08 Sydney)

- `main` is at `f2b232b` (PR #116, safety-net documentation). It contains PR #118 (reconcile of
  local main) and PR #119 (the Codex handoff and `AGENTS.md`).
- Section 3 of `HANDOFF_2026-12-16.md` still lists PR 118 as awaiting merge. On `origin/main` it
  is already merged (`279a2a5`). Treat section 3 as stale on that point.
- The Phase 1 commits are not on `origin`. They exist only on the Mac, as far as this thread
  knows.

## 6. Branch status and what is waiting on Aiden

- **Pushed:** `phase1/autonomous-self-repair` is on origin at `c4237c1`, based on `main` at
  `f2b232b`. Aiden confirmed the Mac's local branch is at the same commit. The four commits on it
  are `68b9c49` (preserve blank lines in chunks, 60-line anchors), `202f0be` (tolerate collapsed
  blank lines), `450d9f6` (structured edits compiled with difflib) and `c4237c1` (realignment test
  with miscounted hunk counts). The earlier commits `072fb34` and `4aa3e6c` are not on origin under
  those names; their content is not verified here.
- **Untracked on the Mac:** `improvement_packages/improvement-20261216T165736Z-a2a88377f1d8.json`.
  It is not in git, has not been applied, and has not been approved. Aiden has not yet said what it is.
- **Waiting on Aiden:**
  1. Say whether the untracked improvement package should be kept, reviewed or removed.
  2. Decide whether this addendum should be merged. It is documentation only.
  3. Before any self-repair candidate is applied: approve the exact SHA-256 of that package.
  4. Before any merge of Phase 1 code: re-run the Modal suite on `c4237c1` (section 3).

## 7. Standing rules (unchanged, from `AGENTS.md` section 6.4)

- Tests and evaluations run on Modal, not on the Mac and not on GitHub Actions.
- Fewer than 8 GPUs at once.
- No sealed sets (v9, v12, v13, v14, `solaceo-challenge-auto-20261209`,
  `solaceo-challenge-combined-v1`) and no `solaceo-everyday-v2` without Aiden's written go-ahead.
- No merges, deploys or Render changes without Aiden's OK.
- Self-repair packages are applied only by exact SHA-256 approval.
- Report honestly: name the set, n and whether it was exposed. Unmeasured work scores 0.

## 8. Not done in this addendum

- No new self-repair runs or Modal runs were started.
- task-312 was not touched.
- No code was changed on `main`. This addendum only adds this file.

---

## 9. Roadmap proposal from Aiden (17 Dec, logged as a proposal only)

Aiden asked for the next development stage to focus on independent knowledge acquisition,
reasoning on unfamiliar problems, learning from experience and self-improvement. He agreed
with the assessment in this handoff: the engineering foundation is stronger than the
demonstrated general intelligence. **This is a proposal. No new work has been started on it.**

Capability gap (his table, summarised): reasoning, learning, planning, memory, tool use,
self-repair, evaluation, autonomy and metacognition each have a working base, but the missing
part is demonstrated transfer to unfamiliar problems, and independently authored evaluation.
The current benchmarks are small, largely self-authored and saturated, so a perfect score does
not establish general intelligence.

Ten phases:

1. **Prove genuine self-improvement.** Identify a weakness, investigate causes, generate
   competing hypotheses, design an experiment, build a candidate, validate on Modal against a
   baseline, record what worked, request approval of the exact change, keep the verified lesson.
   Add an effectiveness check before validation (the test-only first attempt showed the need).
   *Success:* an measurable gain on an evaluation the system did not author, with no
   unacceptable regressions.
2. **Multi-strategy reasoning engine.** Deductive, inductive, abductive, causal, counterfactual,
   probabilistic, analogical, spatial/temporal, symbolic, uncertainty handling, contradiction
   detection, hypothesis elimination. Combine LLM reasoning with deterministic solvers and
   independent verification.
3. **World model.** Entities, actions, constraints, cause and effect, uncertainty. Predict
   consequences, simulate alternatives, compare with actual outcomes. Start in software
   repositories and controlled simulations where predictions can be checked.
4. **Continuous learning and consolidation.** Working, episodic, semantic, procedural and
   metacognitive memory. Periodically extract reusable strategies from past runs, test them on
   new problems, keep only repeatable gains, retire ineffective skills, resolve contradictions.
5. **Autonomous research.** Find knowledge gaps, generate hypotheses, compare architectures,
   design budgeted experiments with a recorded baseline and stop condition, record negative
   results, and change direction when justified. Addresses the invention plateau.
6. **Long-horizon planning.** Hierarchical goals, dependency-aware plans, replanning, recovery
   from interruption, recognising impossible objectives, knowing when to ask a human.
7. **Metacognition and calibration.** A continuously updated capability profile built from real
   performance, with stated reliability per capability and a recommended behaviour. Targets the
   confidence-calibration weakness in the earlier signed evaluation. Figures in the proposal are
   illustrative, not measurements.
8. **Hybrid architecture.** One coordinator routing among Claude, local models, symbolic solvers
   and Solaceo-owned models, choosing the cheapest adequate option. Prefers one coordinator with
   specialised modules over expensive swarms. Solaceo-owned models only through controlled
   training and independent evaluation.
9. **Multimodal and interactive.** Documents, diagrams, screens, audio, video, datasets,
   repositories and simulations, combined into one understanding of a problem.
10. **Independent general capability evaluation.** A separate General Capability Scorecard,
    alongside the Solaceo AI safety scorecard. Proposed weights: reasoning 15, learning 15,
    transfer 15, planning 10, memory 10, tool use 10, self-improvement 10, causal 5,
    metacognition 5, multimodal 5. Evaluation families proposed: ARC-AGI, SWE-bench, GAIA, GPQA,
    BIG-Bench Hard, interactive planning, human-authored challenges. Unmeasured capabilities get
    no credit. Report performance against the underlying model alone, improvement after
    learning, retention, cost per successful outcome, and human intervention rate.

Waves: Wave 5 is self-improvement, independent measurement and loop reliability. Wave 6 is
reasoning, world model and consolidation. Wave 7 is research, metacognition and long-horizon
planning. Wave 8 is hybrid intelligence, owned models and multimodal work. Independent evaluation
starts in Wave 5 and continues through every wave.

Aiden's first five priorities, if he authorises implementation: (1) prove autonomous
self-improvement on an independently defined measurement; (2) build the separate general
capability scorecard; (3) a reasoning and metacognition engine that recognises uncertainty,
contradictions and ineffective strategies; (4) continuous learning with independently verified
transfer; (5) a world model that learns from prediction errors.

Throughout: keep the operational rules in section 7, use Modal, control spend, protect sealed
sets, and respect Aiden's approval boundaries.

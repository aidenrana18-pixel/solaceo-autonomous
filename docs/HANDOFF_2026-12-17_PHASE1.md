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

## 5. State of `origin/main` when this was written

- `main` is at `f2b232b` (PR #116, safety-net documentation). It contains PR #118 (reconcile of
  local main) and PR #119 (the Codex handoff and `AGENTS.md`).
- Section 3 of `HANDOFF_2026-12-16.md` still lists PR 118 as awaiting merge. On `origin/main` it
  is already merged (`279a2a5`). Treat section 3 as stale on that point.
- The Phase 1 commits are not on `origin`. They exist only on the Mac, as far as this thread
  knows.

## 6. What is waiting on Aiden

1. Decide whether `phase1/autonomous-self-repair` should be pushed, and where. Nothing has been
   pushed from the Mac by this thread.
2. Decide whether this addendum should be merged. It is a documentation-only PR.
3. Before any self-repair candidate is applied: Aiden approves the exact SHA-256 of the package.
   Nothing has been approved.
4. Before any merge of Phase 1 code: re-run the Modal suite on the final head (section 3).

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

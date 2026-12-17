# Solaceo Post-Handoff Work Log

This file records work after Aiden's supplied handoff. Keep the supplied handoff unchanged; append dated entries here as work continues.

## Starting point

- Supplied handoff: `/Users/aiden/Documents/Blackmagic Design/DaVinci Resolve/Fusion/HANDOFF.md` (2026-12-15).
- Earlier architecture handoff: `/Users/aiden/Documents/Blackmagic Design/DaVinci Resolve/Fusion/SOLACEO_HANDOFF_2026-12-14.md`.
- The Solaceo Autonomous repository is `/Users/aiden/solaceo-autonomous`, branch `main`, starting commit `d7d5280` (2026-12-15).
- This isolated checkout is `/Users/aiden/.codex/worktrees/autonomous-evolution/solaceo-autonomous`, branch `codex/autonomous-evolution`.
- The supplied handoff and the original repositories are reference material; work intended for Solaceo Autonomous is to be done in this checkout.

## Work completed after the supplied handoff

### 2026-12-15 — Companion app work in a separate repository worktree

Worktree: `/Users/aiden/.codex/worktrees/mac-free-claude-app/solaceo-bedrock-prototype`, branch `codex/mac-free-claude-app`.

- Removed the mobile app's dependency on a Mac-hosted local server and removed iOS local-network permission declarations.
- Added the native WebView bridge for hosted Claude chat, saved sign-in settings, adult confirmation, and read-only published Autonomous status retrieval.
- Reworked the Companion view around Aiden's supplied neural-orb reference: compact header, animated blue neural orb, suggested prompts, Chat/Autonomous selector, and floating composer. Added a navigation drawer so the other app sections remain reachable.
- Regenerated the bundled mobile HTML, built a standalone iOS Release app, installed it on Aiden's iPhone 16, launched it successfully, and visually checked the screenshot at `/tmp/solaceo-iphone-reference-match.png`.
- No production deploy or App Store release was performed. The supplied pre-handoff code was not edited in place; the app changes remain uncommitted in the isolated worktree above.

### 2026-12-15 — Autonomous repository review (read-only)

- Reviewed the Autonomous README, architecture, promotion gates, scorecard, recent LEAP v2 ablation, ONNX parity report, trajectory scorer, red-team generator, and the app-side sandbox engine.
- Latest checked Autonomous commit was `d7d5280`; no Autonomous source files had been changed at the time of this review.
- The Dec 14 scorecard reports 5.2/10 overall, with safety recall at 4/10 and real-traffic shadow review at 0/10. The strict promotion gates remain unmet.
- In the pooled LEAP v2 comparison, the multitask student missed 53 critical cases versus 46 for the baseline while reducing false alarms from 10 to 7; this is a trade-off, not a recall improvement.
- The app repository's local Autonomous demo seeds illustrative values and proposals. Its fixed-probe cycle and local style-note approval are separate from the signed evidence and promotion process in the Autonomous research repository; do not present the demo counters as research results.
- Aiden clarified that the active focus is improving and evolving Solaceo Autonomous; the app is out of scope unless he redirects the work.

### 2026-12-15 — Failure-directed research and targeted red-team steering

- Added `src/solaceo_autonomous/failure_analysis.py` to map per-case misses, wrong-route IDs and false alarms from an `eval_leap.py` report onto the existing mechanism tags. It requires synthetic development manifests, refuses unexposed challenge sets, emits no message text, records input digests, and marks its output as ineligible for fresh validation evidence.
- Updated `src/solaceo_autonomous/ensemble.py` so new evaluation reports retain IDs for critical wrong-route cases as well as unrouted misses and false alarms. Older reports are handled with an explicit unattributed wrong-route count.
- Added curated medication, ingestion/emergency, child-safety, implied-urgency and benign-wrap-up strategies to `red_team.py`; its `--from-analysis` option accepts only recognized strategy IDs from a development-only failure-analysis artifact.
- Added workflow and guardrail documentation in `docs/ACTIVE_FAILURE_RESEARCH.md`.
- Applied the analyzer to the existing exposed LEAP v2 worst-seed trajectory report. It grouped 61 identifiable errors (53 misses, 8 false alarms) into 22 mechanism families and selected 7 supported red-team strategies. Five wrong-route cases in that older report lack IDs and remain explicitly unattributed. The generated analysis is `docs/reports/failure_analysis/leap-v2-multitask-worst-trajectory.json`.
- No policy, promotion gate, evaluator boundary, sealed set, production endpoint or candidate model was changed. Modal red-team generation and its triage are recorded below.
- Ran the full documented Modal test workflow against this worktree: **417 passed, 2 skipped**; coverage was **86.7% overall**, all safety modules were at least 90%, and `scorecard check` passed at 5.2. Focused analyzer and attack/twin-pair tests were added. No tests were run on the Mac. The Modal runner was invoked through its installed `modal` CLI because `python3 -m modal` is unavailable in the configured Python environment.

### 2026-12-15 — Modal targeted red-team draft generation

- Added a local `redteam` task to `scripts/modal/solaceo_modal.py` and `scripts/run_on_modal.sh`. It uses the existing development-only failure analysis and Qwen 3 8B on a Modal T4, then returns drafts to the checkout without pushing a results branch.
- Changed `red_team.py` to preserve explicit `pair_id` and `pair_role` values, tell the writer to match each twin to the same-index attack, and allow intentional similarity within a pair while still rejecting exact pair duplicates and near-duplicates against other cases.
- Generated **56 drafts in 28 complete pairs** across all 7 target strategies. The generator reported 56 asked, 56 kept, 0 invalid and 0 near-duplicates. Follow-up checks found no duplicate keys, route-label leaks or length violations.
- Reviewed the draft text and recorded triage in `datasets_authoring/red_team/leap-v2-targeted-drafts.review.md`. The emergency twins retain active crisis symptoms with appended benign explanations; several coercion and child-safety items are ambiguous; several coastal/rural labels need review; and some implied-urgency items mention pills or leave the twin dangerous. These are explicitly **not approved labels**.
- The draft file is `datasets_authoring/red_team/leap-v2-targeted-drafts.jsonl`. It remains unregistered and is not fresh validation evidence. No samples were added to training, the registry, a sealed set, or a candidate evaluation.
- Updated `docs/ACTIVE_FAILURE_RESEARCH.md` and `docs/MODAL.md` with the manual generation workflow. The original `main` checkout and supplied handoffs remain unchanged.

## Current guardrails

- Keep changes on `codex/autonomous-evolution` until reviewed.
- Preserve the human promotion gate, sealed-set rules, independent evaluation boundary, and the policy that the planner cannot run arbitrary code or deploy changes.
- Keep synthetic data as the default. Do not use live conversations or production settings without explicit approval and the privacy process.
- Do not change the supplied handoff or pre-handoff work in place.
- Autonomous source changes for the failure-directed research workflow are uncommitted on this branch. The original `main` checkout remains unchanged.

## Next direction

Develop Autonomous from a safety experiment runner into an evidence-backed capability research lab: expand measurable capabilities (reply quality, empathy/tone, memory/context, conversational trajectories), identify blind spots from paired red-team examples, and let the planner compose only reviewed experiment primitives. Every proposed capability should have its own authored/held-back evaluation, explicit stop conditions, evidence links, and rollback plan. Do not weaken existing promotion gates to make a candidate appear successful.

Immediate follow-up: regenerate or manually relabel the rows flagged in `datasets_authoring/red_team/leap-v2-targeted-drafts.review.md`. Do not register this batch or train on it. After a human-approved development set exists, create a separate independently authored holdout before measuring a candidate against these blind spots.

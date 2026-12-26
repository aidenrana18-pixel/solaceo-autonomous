# Solaceo Post-Handoff Work Log

This file records work after Aiden's supplied handoff. Keep the supplied handoff unchanged; append dated entries here as work continues.

> **Current checkout correction (2026-12-15):** the initial starting-point and earlier
> worktree notes below are historical. Aiden subsequently directed that Autonomous work
> happen directly in `/Users/aiden/solaceo-autonomous` on `main`; the current self-model,
> self-repair, Modal validator, and approval-package changes are being made there. The
> synced ChatGPT project sources remain read-only.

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

### 2026-12-15 — Evidence-based self-model and autonomous goal selection (main checkout)

- Aiden directed that new work happen directly in `/Users/aiden/solaceo-autonomous` on `main`; these changes are in that checkout. The earlier failure-directed research work above remains in its separately noted worktree and has not been ported into main.
- Added `src/solaceo_autonomous/self_model.py`. It summarizes the maintained scorecard, evidence age and source references, verified research-run and dataset inventory, policy mode/hash/allow-list, capabilities, limits, and a weighted research priority. It does not claim subjective consciousness.
- Added an `application-auto` goal mode to `cycle.ModelPlanner` and `continuous --planner application-auto`. It selects the highest weighted actionable weakness from the Solaceo AI downstream scorecard and scopes safety/false-alarm research to relevant datasets already classified as development, exposed, or used for selection. Sealed and fresh challenge sets are excluded from automatic goal evidence.
- An initial attempt to wire that application scorecard into the scheduled Modal loop was removed after Aiden clarified that the Autonomous program has a broader GAI goal. The scheduled loop stays on its configured application research task and does not claim to self-improve the GAI agent.
- Added `docs/AUTONOMOUS_SELF_IMPROVEMENT.md` documenting the distinction and the intended one-approval apply flow. Repeated sandbox experiments do not need Aiden's per-experiment approval. Applying a code/model change still requires a concrete review package and owner approval; existing independent safety/release gates remain in effect.
- This change does not yet generate an autonomous source-code patch or its final apply-approval package. No tests were run, no Modal job was launched, and no remote branch or deployment was changed in this step.

### 2026-12-15 — Clarified GAI program mission and application boundary

- Aiden clarified that Solaceo Autonomous's primary goal is General Artificial Intelligence, while Solaceo AI is the separate mental-health companion and a possible downstream beneficiary.
- Reframed `README.md`, `docs/ROADMAP.md`, package identity text, idea-generation context, and the promotion-gate heading to match that split.
- Expanded the self-model to report identity, architecture, verified state, a symbol-and-heading knowledge index for Python modules and Markdown docs, measured GAI capability gaps, and the separate Solaceo AI application scorecard. The index excludes dataset contents, run payload text, and secrets; it is structural awareness, not proof that the model understands every indexed file. Bounded research planners now receive a compact version of this self-model in their prompt.
- Reframed the immediate program-level gap as the missing self-repair pipeline: candidate workspace, autonomous code edits/checks, and a reviewable package for one owner approval to apply. This pipeline is still not implemented. No tests, Modal jobs, pushes, or deployments were run.
- Aiden reinforced that the program should aim for very broad self-improvement and ask for approval only to implement a concrete change. The roadmap now treats this as the design target while stating current limitations accurately; no claim of miracles or consciousness is treated as an achieved capability.

### 2026-12-15 — Self-repair candidate and one-approval apply pipeline

- Aiden asked for a swarm and requested that Autonomous work on itself, prepare changes, and ask only once to implement a concrete improvement. Three agents reviewed the sandbox, approval packaging, current Modal network isolation, and stale mission descriptions. The code edits remained in `/Users/aiden/solaceo-autonomous` on `main`; one agent initially wrote the Modal runner into the ChatGPT project mirror, so that newly created file was copied into main and removed from the mirror. No synced `sources/` file was changed.
- Added `src/solaceo_autonomous/self_repair_agent.py`: the configured local Ollama model selects a small allowlisted source set from the self-model index, drafts a unified diff, validates its paths/size, and can revise once after a failed Modal validation.
- Added `scripts/modal/solaceo_self_repair_runner.py`: a separate `include_source=False` Modal app accepts a bounded source ZIP and patch. Its single-use function has `block_network=True`, `restrict_modal_access=True`, `allow_pickle=False`, no secrets, CPU/memory/time bounds, safe ZIP extraction, fixed `git apply` commands, `compileall`, and full `pytest`. Candidate code cannot publish or call Modal APIs.
- Added `src/solaceo_autonomous/improvement_package.py` and `improvement_package.schema.json`. A passing candidate becomes a non-overwriting, hash-bound package with base commit, exact patch/archive/tree hashes, per-file base hashes, validation results, evidence, risks, and rollback. The separate apply CLI requires the exact approved patch SHA-256, rechecks the base and touched files, applies only that patch, and writes an approval record. It does not commit, push, or deploy.
- Candidate patch targets exclude the active policy, governance, control-plane, sandbox, approval package, secrets, generated data, and deployment controls. Solaceo AI transfer remains a distinct downstream gate.
- The candidate path also excludes `reply_tracks.py` and its held-back-data tests from patch targets, and its Modal snapshot omits fresh/sealed case payloads; the three holdout-reading tests are explicitly excluded from candidate execution.
- Updated the README and self-improvement document with the workflow and commands. The candidate self-repair flow has **not** been run on Modal, no tests were run by Codex, no package was created/applied, and nothing was pushed or deployed.

### 2026-12-15 — Claude coding provider and capability-state correction

- Added a no-tools Claude Messages API adapter with schema-constrained JSON output for bounded code proposals. `self_repair_agent.py --provider auto` prefers the Claude adapter when `ANTHROPIC_API_KEY` is configured and otherwise uses loopback Ollama; provider failures do not silently switch endpoints. Configure `SOLACEO_CLAUDE_MODEL` to choose an available Claude model. A Claude request includes the selected source context; only the filtered source snapshot and patch go to the restricted Modal candidate runner.
- Capped the model's source catalogue at 100 relevant files, and made the self-model enumerate both Autonomous and sandbox Python modules. The self-model now describes self-repair as implemented but not demonstrated until it finds an integrity-checked package recording passed Modal checks.
- Tightened the candidate snapshot after reviewing the repository's data layout: it omits fresh/sealed dataset payloads, run artifacts, research reports, dataset-authoring files, deployment content, credentials, and model weights. The Modal test command excludes the three existing tests that directly inspect held-back case contents and runs the rest of the suite.
- Corrected the roadmap/architecture/docs to match what is implemented and made package validation report integrity separately from current applicability. A stale or already-applied package can be sound as a record while no longer being applicable.
- The checkout has no configured `ANTHROPIC_API_KEY`, Claude model ID, or local Ollama server. Therefore no model proposal, Modal candidate run, validation package, or apply approval has been generated. No tests, Modal runs, pushes, commits, or deployments were performed in this update.
- Final static review parsed the nine changed Python modules successfully and `git diff --check` passed. The full Modal test suite has not been run.

### 2026-12-15 — Central brain coordinator

- Added `src/solaceo_autonomous/agent_brain.py` as the main decision-and-routing layer. It reads the operational self-model, stops for any validated package awaiting owner review, otherwise selects one program-level candidate task and routes it to the self-repair workflow.
- The default command is read-only and prints the next action. `--execute` performs at most one bounded coding/Modal validation cycle; it cannot apply, commit, push, or deploy. A validated result is returned as the single package awaiting the user's exact-digest approval.
- Added the coordinator to the self-model and documented the commands. Static AST parsing of the brain and its self-repair dependencies passed, and `git diff --check` passed. No tests or live model/Modal invocation were run; this checkout still lacks Claude API configuration and a running local Ollama server.

### 2026-12-15 — JARVIS-inspired brain console

- Reviewed Aiden's Stage 01 JARVIS build guide and the linked public repository as design and architecture references. Adapted the dark control-room layout, blue reactor/ring motif, live status display, and conversational surface to Autonomous's existing static neural site.
- Added `site/neural/console.html`, `console.css`, and `console.js`. The browser reads the generated coordinator decision and neural metrics, answers supported questions from those snapshots, shows whether an exact candidate package awaits review, and links back to the 3D neural map. Messages remain in page memory and are not sent to a model.
- Updated the neural publishing workflow to generate `brain.json` in read-only plan mode and publish the console alongside the existing map. Added the console link to the map and documented local preview/setup in `docs/NEURAL_PAGE.md`.
- The console is a first interaction layer, not general generative chat, speech recognition, or voice output. No Claude, microphone, or ElevenLabs service was connected because the request was for an interface and the Autonomous checkout has no configured model runtime. It has no action endpoint and cannot apply a package.
- `node --check` passed for the new JavaScript, the read-only coordinator and neural snapshot commands produced parseable JSON, and `git diff --check` passed. No tests, model invocation, Modal run, push, commit, or deployment were performed.

### 2026-12-16 — JARVIS interface and local-model bridge

- Replaced the rejected static brain console with the React/Vite/Three.js JARVIS interface adapted from `github.com/adewaskar/jarvis`, keeping its upstream MIT license. Removed the static console and its neural-page link; the published neural site remains a metrics map.
- Connected the local JARVIS bridge to Solaceo's central coordinator through bounded `brain_status`, `brain_plan`, and `brain_work` actions. Candidate work is limited to the existing self-repair flow and still stops at isolated validation plus the exact-digest owner-approval package; the interface has no package-apply, deploy, shell, or arbitrary project-edit tool.
- Added local Ollama chat as the default JARVIS provider, loopback-only, with `qwen3:4b` as the 8 GB Mac default. JARVIS chat and candidate generation can run locally; the existing candidate validator still uses the configured isolated Modal runner and receives its filtered source snapshot and patch. Claude API remains an explicit `SOLACEO_LLM_PROVIDER=claude` option, with credentials read only by the bridge from env or `.env`.
- Added `--provider auto|claude|local` to the central brain CLI and set its local model default to Qwen3 4B. The Mac already had Ollama.app and Qwen3 4B weights installed. Started Ollama and confirmed its loopback model list reports `qwen3:4b` (2.5 GB weights); no model inference was invoked. No API key was present, so Claude API was not invoked. No model was downloaded, no Modal candidate cycle was started, and no source package was applied.
- The JARVIS bridge syntax checks and Python compile checks passed. `npm run build` passed after removing one unused import. The build warns that the main and Kokoro bundles exceed 500 kB. `npm install` reported 20 dependency advisories (5 moderate, 13 high, 2 critical); no dependency audit fixes were applied.
- This change does not yet implement a persistent 24/7 self-repair scheduler or a multi-agent swarm. The existing `continuous.py` loop still runs governed research cycles, but does not orchestrate central self-repair or specialist agents. JARVIS now enables local conversation and one bounded candidate cycle; always-on self-improvement still needs a durable task queue, restart handling, serialized agent roles suitable for 8 GB RAM, resource budgets, and health/stop controls. The local JARVIS dev app is running at `http://localhost:5173/` in the current session; stopping the launcher ends that app.

### 2026-12-16 — JARVIS chat reply fallback

- Aiden reported that JARVIS was not replying. Direct runtime diagnosis confirmed the local bridge can stream a response from Ollama/Qwen3 4B, so the failure was in the interaction path: the interface depended on browser voice recognition and had no text entry.
- Added a visible text message field to the HUD and wired it directly to the existing brain request path. Typed messages now work without microphone permission, wake-word recognition, or the 9.2-second voice startup sequence. Replies stream into the conversation transcript; the existing voice path remains available after initialization.
- Kept the local-first route and existing bridge boundaries unchanged. `npm run build` passed; no automated tests, package application, Modal job, commit, push, or deployment occurred. The running Vite session should serve the update via hot reload at `http://localhost:5173/`.
- Aiden then asked to stop the local LLM. Unloaded `qwen3:4b` and booted out Ollama's `com.ollama.ollama` launch agent; confirmed `127.0.0.1:11434` no longer responds and `ollama ps` is empty. Local-model replies will resume after Ollama is started again.

### 2026-12-16 — General intelligence research roadmap

- Aiden redirected the work to Solaceo Autonomous's general-intelligence goal and asked how to build toward it. Replaced the short roadmap with staged milestones: prove the existing self-repair workflow; build independent capability benchmarks; make the agent runtime durable; add grounded memory and calibrated self-knowledge; improve reasoning/planning in measured slices; introduce bounded specialist agents only after a single-agent baseline; build evidence-led reversible self-improvement; and evaluate transfer across unfamiliar domains.
- The roadmap explicitly records current state: no verified end-to-end self-repair package and no general capability benchmark suite. The live coordinator's read-only plan command confirms its immediate next action is the first bounded candidate run. Ollama remains stopped per Aiden's request; no provider was started or model invoked.
- No tests, Modal runs, candidate packages, source applications, commits, pushes, or deployments were performed for this roadmap update.

### 2026-12-16 — General capability benchmark pilot

- Aiden asked to proceed on the GAI roadmap and explicitly requested a swarm. Three parallel workstreams audited the existing evaluator, drafted a capability benchmark protocol in `docs/GENERAL_CAPABILITY_BENCHMARK.md`, and reviewed self-repair readiness. No agents modified overlapping implementation files.
- Added `src/solaceo_autonomous/capability_benchmark.py`, a pure-Python, model-agnostic simulator and exact scorer for typed inventory tools, budget/order constraints, verification, and one injected transient supplier failure. Added a strict development-only task schema and eight hand-authored synthetic tasks. The loader refuses any split other than visible development; no private/held-back data is accepted by this runner.
- Ran the deterministic fixed baseline on all 8 development tasks. It completed 8/8, had 0 invalid calls and 0 constraint violations, averaged 3.75 tool calls, and recovered from 2/2 injected transient failures. The report is `benchmarks/results/tool_recovery_dev_v1_baseline.json`, bound to the task-suite and evaluator hashes. This is harness/baseline evidence only; no model was invoked and no GAI capability claim is supported.
- Updated `docs/ROADMAP.md`, `README.md`, `docs/GENERAL_CAPABILITY_BENCHMARK.md`, `self_model.py`, and `agent_brain.py` to describe the new narrow pilot accurately and keep the broad benchmark goal open.
- Readiness audit found the existing self-repair route cannot currently produce an approval package: Ollama is stopped and no Claude key is configured; the main checkout also contains broad pre-existing uncommitted changes while package creation binds to Git HEAD. We preserved that work and did not invoke Modal or model APIs. Next work is to expand the benchmark across independent task families and establish a clean, traceable candidate baseline when an approved model provider is available.
- Static Python compilation, JSON parsing, and `git diff --check` passed. No automated tests, Modal jobs, commits, pushes, deployments, or package applications were run.

### 2026-12-16 — Claude Haiku model and $5 run budget

- Aiden set a $5 Claude API limit and requested the cheapest Claude model. Current Anthropic pricing identifies `claude-haiku-5-5` as the lowest-priced Claude model; pinned JARVIS Claude calls and Python self-repair to this exact model ID. JARVIS now selects Claude automatically when an API key is configured; otherwise it retains the local-provider path.
- Set the Claude Agent SDK `maxBudgetUsd` to $4.50 per JARVIS query and permit only one nested `brain_work` action per query, with a separate $0.50 conservative Python self-repair budget. Together these budget the full JARVIS turn to at most $5 even when it invokes the brain. A standalone Python self-repair invocation has its own conservative $5 limit. Before each Messages API request, `ClaudeCodingProvider` reserves cost using request-byte and max-output-token upper bounds, then reconciles against Anthropic's returned token usage. Unknown dispatch failures consume the reservation to avoid optimistic overspend. Self-repair refuses non-Haiku Claude model IDs and reports measured usage when the run reaches a normal result.
- These are per-run application limits. They do not cap the API key's usage by other applications or provide an Anthropic account/monthly spend limit. A separate Anthropic Console limit is needed for account-wide protection. The key remains unconfigured; no secret was requested or written.
- Updated README and self-improvement docs. `python3 -m py_compile` and `node --check` passed; no API requests, tests, Modal jobs, commits, pushes, or deployments were run.
- Aiden added the API key to the Git-ignored `assistant/.env`. Verified only that a nonempty `ANTHROPIC_API_KEY` entry exists; its value was not displayed or recorded. Restarted the JARVIS launcher, which confirms the key is configured and selects `claude-haiku-5-5`. Vite is available at `http://localhost:5173/`, bridge at loopback port 8787. No API request has been made, so no usage cost was incurred.

### 2026-12-16 — First Claude self-repair experiment (in progress)

- API credential location: `assistant/.env` (`ANTHROPIC_API_KEY`); Git ignores this file. The key value is intentionally absent from this handoff. JARVIS was restarted and confirmed the key is configured. Claude calls use `claude-haiku-5-5`.
- Budget controls: JARVIS SDK query cap is $4.50 with at most one nested `brain_work` action capped at $0.50; a standalone Python self-repair invocation has a $5 cap. Per-run only; not an Anthropic account-wide limit.
- Relevant implementation paths: `assistant/bridge/server.mjs` selects Haiku and enforces the outer query cap; `assistant/bridge/brain.mjs` restricts nested work and passes its $0.50 cap; `src/solaceo_autonomous/planner_provider.py` enforces model, token-cost reservations, usage accounting, and safe response metadata; `src/solaceo_autonomous/self_repair_agent.py` constrains selected source context and coding output; `src/solaceo_autonomous/agent_brain.py` reports redacted failure details and token usage. Setup notes are in `README.md` and `docs/AUTONOMOUS_SELF_IMPROVEMENT.md`.
- First broad-goal attempts stopped safely before candidate validation: the initial API response was not parseable as structured JSON; subsequent diagnostics identified oversized selected source context and a draft that hit its 2,800-token output limit. Fixed provider response diagnostics/accounting, clipped file selections to the existing 38 KiB context bound, and raised the bounded patch response limit to 4,000 tokens. A small structured-output connectivity request succeeded and reported $0.0000283 usage. One later broad attempt reported $0.0040211 for 24,616 input tokens and 3,119 output tokens before stopping at its output cap.
- Current focused experiment goal: add per-task-family mean tool-call and transient-failure recovery counts to the general-capability benchmark report while preserving scoring. The source/candidate remains in the disposable Modal flow; nothing has been applied to the main worktree.
- The first focused Modal invocation used ephemeral app `ap-m1Pz8lOGiUuAqUHjF65M2X` and failed during worker startup with `ModuleNotFoundError: No module named 'solaceo_self_repair_runner'`. The trusted runner used `modal.App(include_source=False)`, which excluded its own module. Stopped the crash-looping invocation; the candidate was not validated or applied. Fixed the runner to include its trusted module while continuing to send candidate source only through the bounded ZIP argument. This retry requires a new Claude proposal; the interrupted attempt's API usage summary was not returned, though its provider enforced the per-run cap.
- Current focused experiment goal: add per-task-family mean tool-call and transient-failure recovery counts to the general-capability benchmark report. Candidate changes remain in the disposable Modal flow; nothing has been applied to the main worktree. Append the validation result, candidate patch digest, and reported Claude usage after the retry.
- `py_compile` and `node --check` passed for the budget/provider changes before this run. No API secret was printed or recorded. The first two structured-response failures occurred before usage reporting was added, so their exact token charges are not available in the local run output.

### 2026-12-16 — First Claude self-repair experiment (validated, awaiting owner approval)

- Diagnosed and fixed four pipeline blockers during the retry on `main`:
  - `agent_brain --execute` needs `assistant/.env` loaded into the shell environment and `~/.local/bin` on `PATH` for `modal` CLI.
  - Raised `draft_patch` output cap in `src/solaceo_autonomous/self_repair_agent.py` from `4000` to `8000` tokens (within `ClaudeCodingProvider`'s 16,000 limit) and added unified diff hunk/newline checks and format instructions.
  - Fixed `scripts/modal/solaceo_self_repair_runner.py` to pass a written patch file path to `git apply --check` / `git apply` (previously `stdin=subprocess.DEVNULL` with no file argument caused `No valid patches in input`), and excluded 4 archive-omitted tests (`tests/test_import_human_set.py`, `test_intent_ignores_the_loop_dataset_variable`, `test_all_gates_passing_is_approved_and_recorded`, `test_the_repository_page_matches_its_json`) that depend on `datasets_authoring/`, `runs/`, or `reports/`.
  - Fixed `src/solaceo_autonomous/improvement_package.py` `_repo_root` to decode `git rev-parse --show-toplevel` stdout bytes to UTF-8 before passing to `Path(...)`.
- Completed the focused experiment (`agent_brain --execute --provider claude --goal "Add per-task-family mean tool-call and transient-failure recovery counts to the general-capability benchmark report while preserving scoring."`) on attempt 1:
  - Validation result: **passed** in the network-blocked Modal worker (`git_apply_check` passed, `git_apply` passed, `compileall` passed, `pytest` `389 passed, 3 skipped, 6 deselected in 17.71s`).
  - Staged package: `improvement_packages/improvement-20261215T175040Z-9a204ff57192.json` (`status: awaiting_owner_approval`, `applicable: true`).
  - Candidate patch SHA-256: `ee438d6ba677da419d647e93de5d3f35ea4d14775f02cb8b7e835456099e14e8` (touches `src/solaceo_autonomous/capability_benchmark.py`).
  - Package SHA-256: `b6608b9328fb4f8bcc739d97e199364fb8aa03456d43250beef1c17b462869c6`.
  - Reported Claude API usage (`claude-haiku-5-5`):
    - Final passing run: 24,584 input tokens, 3,432 output tokens, \$0.0041744 spent (out of \$5.00 run cap).
    - Prior failed/diagnostic attempts in this session: \$0.0043167 (24,472 in / 3,739 out; `modal` not on `PATH`), \$0.0045775 (24,475 in / 4,260 out; 4,000-token cap), \$0.0075597 (39,592 in / 7,201 out; `git apply` stdin bug), \$0.0064594 (35,479 in / 5,823 out; `git apply` stdin bug), plus the Modal-passing run before the `improvement_package.py` `bytes` fix.
- Nothing has been applied to the `main` worktree, committed, pushed, or deployed. Read-only `agent_brain` now reports `owner_review_required` for this exact package.

### 2026-12-16 — Applied approved package `improvement-20261215T175040Z-9a204ff57192`

- Aiden approved the candidate patch (`ee438d6ba677da419d647e93de5d3f35ea4d14775f02cb8b7e835456099e14e8`).
- Applied via `.venv/bin/python -m solaceo_autonomous.improvement_package apply improvement_packages/improvement-20261215T175040Z-9a204ff57192.json --approve-sha256 ee438d6ba677da419d647e93de5d3f35ea4d14775f02cb8b7e835456099e14e8`:
  - `applied`: `true`, `changed_paths`: `["src/solaceo_autonomous/capability_benchmark.py"]`.
  - Approval record written: `.solaceo-approvals/improvement-20261215T175040Z-9a204ff57192.json`.
  - Not committed, pushed, or deployed.
- Verified after apply:
  - `.venv/bin/python -m solaceo_autonomous.capability_benchmark --run-baseline` succeeded; `by_family.inventory_restock` now includes `mean_tool_calls: 3.75`, `transient_failures_injected: 2`, and `transient_failures_recovered: 2` while preserving `task_success_rate: 1.0` (`8/8`).
  - Read-only `agent_brain` now recognizes the verified self-repair package and advances to the next priority: expanding the visible tool-recovery pilot into a broad, independent general-capability benchmark.

### 2026-12-16 — Expanded 5-dimension general-capability benchmark & Haiku evaluation

- Designed and implemented a multi-dimension, independently scored general-capability benchmark in `/Users/aiden/solaceo-autonomous`:
  - `src/solaceo_autonomous/general_benchmark_worlds.py`: Composable micro-worlds covering `tool_use` (`ToolRecoveryWorld` with retryable transient + permanent supplier faults), `reasoning` (`ConstraintLabWorld` with deduction + unsatisfiability/contradiction detection), `planning` (`DependencyPlannerWorld` with budgeted DAGs, decoy avoidance, and cycle/infeasibility detection), `memory` (`MemoryStoreWorld` with superseding updates, working-memory overflow, provenance, and `public`/`restricted` scope enforcement), and `transfer` (`isomorphic_tool_transfer` with renamed tool schemas/unit scaling, plus `ComposedMemoryPlannerWorld`).
  - `src/solaceo_autonomous/general_benchmark_stats.py`: Wilson 95% CIs, family-clustered bootstrap CIs, Brier/calibration summary, deterministic failure taxonomy, and exact two-sided McNemar paired comparisons.
  - `src/solaceo_autonomous/general_benchmark_agents.py`: `OptimalPolicyBaseline`, `SingleStepAblationAgent` (stateless ablation), `SeededRandomAgent`, and bounded `ClaudeBenchmarkAgent` (`claude-haiku-5-5`).
  - `src/solaceo_autonomous/general_benchmark.py`: Manifest SHA-256 verification (`benchmarks/general_capability/manifest.json`), split isolation (`development`, `validation`, and `--evaluator-mode` for `held_back`), and CLI runner.
  - Authored three manifest-registered suites: `general_suite_dev_v1.json` (20 tasks, 5 dimensions, 10 families), `general_suite_val_v1.json` (10 tasks), and `general_suite_stress_dev_v1.json` (6 harder tasks including 16-message working-memory overflow).
  - Added `benchmarks/` (excluding `results/`, `held_back`, and `holdout` filenames) to `self_repair_agent.py` candidate snapshots, and updated `self_model.py`, `docs/GENERAL_CAPABILITY_BENCHMARK.md`, and `docs/ROADMAP.md`.
- Measured results:
  - `general_suite_dev_v1.json`: `OptimalPolicyBaseline` **20/20** (Wilson 95% CI `[0.839, 1.000]`), `SingleStepAblationAgent` **0/20** (`p = 2e-6`), `SeededRandomAgent(0)` **1/20** (`p = 4e-6`), `ClaudeBenchmarkAgent` (`claude-haiku-5-5`) **20/20** (\$0.017036, 121,925 in / 9,687 out, mean 6.0 tool calls, 4/4 fault recoveries, saved in `benchmarks/results/general_suite_dev_v1_claude_haiku.json`).
  - `general_suite_val_v1.json` (`--allow-validation`): `OptimalPolicyBaseline` **10/10**, `SingleStepAblationAgent` **0/10** (`p = 0.001953`).
  - `general_suite_stress_dev_v1.json`: `OptimalPolicyBaseline` **6/6** (mean 12.17 calls, max 26), `ClaudeBenchmarkAgent` (`claude-haiku-5-5`) **6/6** (\$0.018272, 134,021 in / 9,739 out, mean 14.83 calls, reaching 40/40 steps on `stress-mem-001` working-memory overflow, saved in `benchmarks/results/general_suite_stress_dev_v1_claude_haiku.json`).
- Verification:
  - Added 7 unit tests in `tests/test_general_benchmark.py`.
  - Isolated Modal validation (`compileall` + `pytest`) passed: **396 passed, 3 skipped, 6 deselected in 11.03s**.
  - Unexposed `held_back` suite authoring and Milestone 3 (durable checkpointed agent runtime) remain the next open work.

### 2026-12-16 — JARVIS click-to-approve workflow

- Added owner click-to-approve and reject controls directly in the JARVIS interface (`assistant/`), keeping package application impossible for the LLM itself while allowing Aiden to review and click **Approve & Apply** or **Reject** on screen:
  - `src/solaceo_autonomous/agent_brain.py`: Added `pending_approval_details()` (read-only package metadata, diff, risks, rollback, and Modal check summary) and skipped `.rejected.json` records in `_pending_packages()`.
  - `assistant/bridge/brain.mjs`: Resolved `.venv/bin/python` and `~/.local/bin` on `PATH` for `modal`, added `listPendingApprovals()`, `applyApprovedPackage()`, and `rejectPendingPackage()` (non-overwriting `.solaceo-approvals/<id>.rejected.json`), and pushed approval updates when `brain_work` completes. Neither apply nor reject is exposed as an MCP tool to the model.
  - `assistant/bridge/local.mjs` and `assistant/bridge/server.mjs`: Broadcast `{ type: 'approvals', packages }` on WebSocket connect and after `brain_work`; added origin-checked HTTP routes `GET /brain/approvals`, `POST /brain/approve`, and `POST /brain/reject`.
  - `assistant/src/store.ts`, `assistant/src/lib/bridge.ts`, `assistant/src/lib/brain.ts`, `assistant/src/App.tsx`, `assistant/src/ui/ApprovalCard.tsx`, `assistant/src/ui/Hud.tsx`, `assistant/src/index.css`: Added the HUD approval dock with expandable diff/risk/rollback view, exact SHA-256 display, **Approve & Apply**, and **Reject** actions.
- Verification:
  - `node --check` on `server.mjs`, `brain.mjs`, `local.mjs` passed.
  - `node --test test/brain-approval.test.mjs test/bridge-network.test.mjs test/policy.test.mjs` passed **20/20** (note: pre-existing `test/mcp-allowlist.test.mjs` continues to fail looking for the upstream `[jarvis] offering` banner removed when Solaceo disabled personal MCP servers).
  - `npm run build` (`tsc -b && vite build`) passed cleanly.
  - `py_compile` on `agent_brain.py`, `git diff --check`, and `listPendingApprovals` all passed.

### 2026-12-16 — Held-back benchmark, durable runtime, grounded memory & clean checkpoint

- Completed Milestones 2–4 and checkpointed `main`:
  - **Held-back suite & stricter transfer (Milestone 2):** Authored `benchmarks/general_capability/general_suite_held_back_v1.json` (10 tasks across all 5 dimensions, registered in `manifest.json`) and removed `banned_steps` from `ComposedMemoryPlannerWorld`'s `inspect_workflow` response so memo tracking is required. Evaluated `ClaudeBenchmarkAgent` (`claude-haiku-5-5`) via `--evaluator-mode`: **10/10** (0 invalid calls, 0 constraint violations, 3/3 fault recoveries, mean 11.0 calls, \$0.021107, `exact_mcnemar_p_value = 0.001953` vs `SingleStepAblationAgent`, saved in `benchmarks/results/general_suite_held_back_v1_claude_haiku.json`).
  - **Durable runtime (Milestone 3):** Added `src/solaceo_autonomous/durable_runtime.py` (atomic checkpoint/resume, idempotency-key replay protection, bounded `RetryableStepError` retries, dollar/step budget caps, cancellation) and wired `agent_brain.py` `execute_one_cycle` to persist durable task state.
  - **Grounded episodic memory (Milestone 4):** Added `src/solaceo_autonomous/grounded_memory.py` (provenance-linked entries, staleness/expiry rejection, unmerged conflict detection, scope/privacy & instruction-poisoning guards, and `sync_repository_memory()`), synced repository evidence into `runtime_state/memory.jsonl`, and updated `self_model.py`, `docs/GENERAL_CAPABILITY_BENCHMARK.md`, and `docs/ROADMAP.md`.
  - **Verification:** Modal isolated `compileall` + `pytest` passed (**399 passed, 3 skipped, 6 deselected in 15.19s**, including `tests/test_durable_and_memory.py` and `tests/test_general_benchmark.py`). Added `runtime_state/` and `.solaceo-approvals/` to `.gitignore` and committed a clean local checkpoint on `main` (without pushing or deploying).

### 2026-12-16 — Phases 1–4 complete: frontier worlds, memory ablation, failure-driven brain, and specialist coordinator

- **Phase 1 (Non-saturated frontier benchmark worlds):** Added `AmbiguousSpecsWorld` (underspecified/conflicting abstention + Brier confidence scoring) and `CodeDebugWorld` (AST-sandboxed multi-file Python debugging with bounded test runs and hidden regression tests) to `src/solaceo_autonomous/general_benchmark_worlds.py`. Registered `general_suite_frontier_dev_v1.json` (8 tasks) and `general_suite_frontier_held_back_v1.json` (4 unexposed tasks) in `manifest.json`.
- **Phase 2 (Memory agent & JARVIS persistence):** Added `MemoryPlanClaudeAgent` (`+grounded-memory`) and `--run-memory-ablation` to `general_benchmark_agents.py` / `general_benchmark.py`. Added bounded session persistence (`loadSessionHistory` / `appendSessionHistory` in `assistant/bridge/brain.mjs` and `server.mjs`) so JARVIS retains recent turns across WebSocket reconnects.
  - Measured `frontier-dev` ablation: both `8/8`, `MemoryPlanClaudeAgent` reduced mean calls (`10.5 -> 9.5`), tokens (`119,979/9,044 -> 100,204/6,503`), cost (`$0.0165 -> $0.0133`), and Brier error (`0.0159 -> 0.0134`).
  - Measured `frontier-held-back` (`--evaluator-mode`) ablation: both `4/4`, `MemoryPlanClaudeAgent` reduced mean calls (`12.25 -> 11.25`), tokens (`75,177/4,450 -> 59,796/2,753`), cost (`$0.0097 -> $0.0074`), and Brier error (`0.0519 -> 0.0163`).
- **Phase 3 (Failure-driven goal selection):** Added `_goal_from_benchmark_evidence()` in `src/solaceo_autonomous/agent_brain.py`, choosing self-repair goals from development `failure_taxonomy`, calibration gap, or tool-call counts while strictly ignoring `held_back` reports.
- **Phase 4 (Bounded sequential specialists):** Added `src/solaceo_autonomous/specialist_team.py` with typed `Researcher`, `Planner`, `Implementer`, and `Critic` contracts over `durable_runtime`, citation enforcement, conflict escalation into `grounded_memory`, disableable single-agent fallback, and `SpecialistBenchmarkAgent`.
- **Verification:** Added unit tests in `tests/test_frontier_and_specialists.py` and `assistant/test/brain-approval.test.mjs`; Modal `compileall` + `pytest` (**404 passed, 3 skipped, 6 deselected**), Node bridge tests (**21 passed**), `npm run build`, and `general_benchmark --validate-only` all passed.

### 2026-12-16 — Hard non-saturated benchmarks, durable brain telemetry, skill synthesis, and downstream memory integration

- **Item 1 (Hard suites & specialist ablation):** Registered `general_suite_hard_dev_v1.json` (6 tasks) and `general_suite_hard_held_back_v1.json` (4 unexposed tasks) in `manifest.json` and added `--run-specialist-ablation` comparing raw Claude, grounded memory+skills, and `SpecialistBenchmarkAgent` (`+specialist-critic`). Raised structured-output `max_tokens` to `2400` in benchmark agents and caught non-budget `PlannerError`s per step.
  - Measured `hard-dev` (`n=6`): all 3 scored **5/6 (0.833333)**, failing `hard-debug-001` (`constraint_violation`); `specialist_claude_haiku` eliminated invalid calls (`0` vs `1` raw) and achieved the lowest `mean_tool_calls` (**7.8333** vs 8.0 raw / 8.5 memory), `brier_score` (**0.06905**), and `abs_calibration_gap` (**0.031667**).
  - Measured `hard-held-back` (`n=4`, `--evaluator-mode`): all 3 scored **3/4 (0.75)**, failing `hheld-debug-001`; `specialist_claude_haiku` again led on efficiency (`7.25` mean calls vs 7.5 raw / 7.75 memory) and Brier score (`0.096475` vs 0.10125 raw / 0.128575 memory).
- **Item 2 (Resumable `brain_work` + JARVIS Memory & Tasks drawer):** Added `prepare_validated_durable()` in `src/solaceo_autonomous/self_repair_agent.py` (`select_files` -> `draft_and_validate_1` -> `finalize_or_retry`), wired `execute_one_cycle()` and `brain_telemetry()` in `src/solaceo_autonomous/agent_brain.py`, and exposed `GET /brain/telemetry`, WebSocket `telemetry` updates, and the `MEMORY & TASKS` HUD drawer in `assistant/`.
- **Item 4 (Skill synthesis & retrieval):** Added `synthesize_skill()` and `retrieve_skills()` in `src/solaceo_autonomous/grounded_memory.py` (4 reusable checklists seeded into `runtime_state/memory.jsonl`) and injected retrieved skills into `MemoryPlanClaudeAgent`.
- **Item 5 (Downstream scorecard memory integration):** Fixed `sync_downstream_failure_memories()` in `grounded_memory.py` to ingest `docs/scorecard.json` categories into `scope="research_internal"`, and wired `cycle.ModelPlanner.plan()` (`application-auto`) to attach `grounded_downstream_failures` while strictly preserving promotion gates and sealed-set boundaries.

### 2026-12-16 — Sliced self-repair context, specialist namespace & budget discipline, skill pruning, JARVIS streaming/cancel, and downstream regressions

- **Self-repair context slicing (#1):** Added AST/keyword line-slice extraction (`_extract_relevant_slices` in `src/solaceo_autonomous/self_repair_agent.py`) so oversized source files up to 512 KiB stay selected and get exact line-ranged hunks instead of being omitted wholesale.
- **Specialist AST & budget discipline (#2) + cost/latency telemetry (#4):** Updated `SpecialistBenchmarkAgent` with virtual-namespace AST & `run_checks` budget discipline plus rejection-aware confidence calibration, added `duration_seconds` to `evaluate_agent()` in `general_benchmark.py` (alongside `agent_usage`), and removed the unreachable duplicate `--run-specialist-ablation` block.
- **Skill distillation & pruning (#3):** Added `distill_and_prune_skills()` in `grounded_memory.py` (refusing `held_back` splits). Running on `hard-dev` (`memory` vs `raw`) distilled `skill/tool_use-ast-debugging` and pruned 3 noisy skills (`reasoning-contradiction-audit`, `planning-dag-and-checks`, `transfer-double-fault`).
- **v2 Hard-Suite Ablation Results (`claude-haiku-5-5`):**
  - `hard-dev` v2 (`n=6`): `specialist_claude_haiku` rose from `5/6 -> 6/6 (1.0)` (`0` violations, `7.17` calls vs `9.5` raw, Brier `0.031483` vs `0.11625` raw, cost `$0.0125` vs `$0.0155` raw); `raw` and `memory` remained `5/6`.
  - `hard-held-back` v2 (`n=4`, `--evaluator-mode`): both `memory_claude_haiku` (post-prune) and `specialist_claude_haiku` rose from `3/4 -> 4/4 (1.0)` (`0` violations, `7.25` calls vs `8.0` raw; Brier `0.0633` memory / `0.042725` specialist vs `0.12875` raw).
- **JARVIS streaming, task cancellation, & approval sync (#5) + downstream regressions (#6):** Added `cancel_brain_task()` in `agent_brain.py`, `POST /brain/tasks/cancel`, live 2.5s telemetry polling during `brain_work`, post-approval/rejection `syncBrainMemory`, and HUD **CANCEL** controls in `assistant/`; extended `sync_downstream_failure_memories()` to ingest dev `research_history` metric regressions under `scope="research_internal"`.
- **Owner-approved package:** Applied and committed owner-approved `improvement-20261215T191329Z-02732e4f1da2` (`3172da3`), followed by checkpoint `8820477`.

### 2026-12-16 — Big Leap Upgrade: Unified Adaptive Agent, Local Patch Preflight, Recency Brain, & Tier-3 Hard-v2 Suites

Work since committed checkpoint `8820477` (currently uncommitted on `main` while final Tier-3 `hard_v2-dev` benchmark run completes):

- **Pre-Modal Patch Preflight (`src/solaceo_autonomous/self_repair_agent.py`):** Added `_local_patch_preflight(root, patch_data)` to dry-run `git apply --check`, apply cleanly into a temporary copy, and AST-parse all modified `.py` files before spending a Modal validation call, automatically triggering one `LOCAL_PREFLIGHT_ERROR` retry in `draft_patch(..., local_preflight=True)` if hunk lines or Python syntax fail locally.
- **Evidence-Recency Brain & Skill Lifecycle Telemetry (`src/solaceo_autonomous/agent_brain.py`, `assistant/src/store.ts`, `assistant/src/ui/ApprovalCard.tsx`):** Updated `_goal_from_benchmark_evidence()` to keep only the newest report per `(suite_id, agent_id)` so resolved `v1` failures no longer shadow current gaps, and added `pruned_skills_count` + `active_skills` to `brain_telemetry()` and the JARVIS `MEMORY & TASKS` HUD drawer.
- **Unified Adaptive Flagship Agent & Verification-Gated Calibration (`src/solaceo_autonomous/specialist_team.py`, `src/solaceo_autonomous/general_benchmark_agents.py`, `src/solaceo_autonomous/general_benchmark.py`):**
  - Added `CHECK_STATE` (`checks_used`, `last_checks_passed`, `edited_since_check`) and post-verification confidence calibration to `MemoryPlanClaudeAgent` and `SpecialistBenchmarkAgent`.
  - Added `UnifiedAdaptiveAgent` (`+unified-adaptive`), combining grounded episodic memory (`retrieve_memories` + supersession ledger), retrieved skills, virtual-namespace AST & `max_test_runs` guards, and two-stage `Researcher -> Planner -> Critic` verification.
  - Wired `unified_claude_haiku` into `--run-specialist-ablation` and automatic `distill_and_prune_skills(mem_claude, baseline_report=raw_claude)` on `development` splits (never on `held_back`).
- **Tier-3 Non-Saturated Suites (`benchmarks/general_capability/` & `manifest.json`):**
  - Registered `general_suite_hard_v2_dev_v1.json` (8 tasks: `max_test_runs=1` single-check debugging, 7-record conflict traps, 14-message memory overflow/scope/supersession, 5-memo composed DAGs, double-fault tight-budget recovery, 6-variable constraint cycle) and unexposed `general_suite_hard_v2_held_back_v1.json` (4 tasks).
  - Verified all 10 registered suites (`--validate-only`), 3 reference `code_debug` solutions, and `OptimalPolicyBaseline` (`4/4` non-LLM-only tasks on dev, `2/2` on held-back).
  - **Measured `hard_v2-held-back` (`n=4`, `--evaluator-mode`, `benchmarks/results/general_suite_hard_v2_held_back_v1_ablation.json`):** All 4 agents scored **4/4 (1.0)** (`0` violations): `raw_claude_haiku` took `14.0` mean calls (`31` max, `$0.01148`, `90.4s`), `specialist_claude_haiku` took `14.25` calls (`32` max, Brier `0.091075`, `$0.01723`, `148.6s`), `memory_claude_haiku` took `11.75` calls (`21` max, `$0.01019`, `73.2s`), and `unified_claude_haiku` took `11.75` calls (`22` max, `$0.01662`, `136.2s`, `brier_score=0.11335`). Confidence calibration prompt on abstention/recovery diagnosis was then tightened in `UnifiedAdaptiveAgent`.
  - **Initial `hard_v2-dev` run note & fix:** The initial `hard_v2-dev` run scored `7/8` (`0.875`) across all 4 agents (`0` constraint violations, passing all `max_test_runs=1` debugging, 14-message memory, composed DAG, tool recovery, and 6-var cycle tasks) because `hv2-ambig-001` mistakenly specified `"expected_outcome": "ambiguous"` instead of `"underspecified"` required by `AmbiguousSpecsWorld`. Fixed `hv2-ambig-001` to `"underspecified"`, updated its SHA-256 in `manifest.json`, deleted the stale initial `dev` ablation file, and launched the clean re-run (`general_suite_hard_v2_dev_v1_ablation.json`).
- **Verification before final edits & current state:**
  - Modal `compileall` + `pytest` prior to the `hv2-ambig-001` JSON fix passed (`413 passed, 3 skipped, 6 deselected` in `15.46s`, covering new tests in `tests/test_durable_and_memory.py` and `tests/test_frontier_and_specialists.py`).
  - `assistant/` Node tests (`21 passed`, `test/mcp-allowlist.test.mjs` excluded) and `npm run build` passed.
  - **Next / remaining actions:** Wait for the clean `hard_v2-dev` 4-way ablation (`general_suite_hard_v2_dev_v1_ablation.json`) to finish, inspect its numbers, re-run Modal `pytest` + `assistant/` build/daemon restart, update `docs/GENERAL_CAPABILITY_BENCHMARK.md` and `src/solaceo_autonomous/self_model.py`, commit cleanly on `main`, and optionally run one live `brain_work` cycle to demonstrate sliced Python code patching awaiting owner click-to-approve in JARVIS.

### 2026-12-16 — Phase 1 validation, `hard_v2-dev` planned & evidence-synthesis results, test-leak fix, and clean integration

- **Tier-3 `hard_v2-dev` planned follow-up (`n=8`, development only):**
  - `unified_planned` (`benchmarks/results/general_suite_hard_v2_dev_v1_unified_planned.json`): **8/8 (1.0)** (`0` invalid calls, `0` constraint violations, `10.375` mean calls, Brier `0.003663`, `$0.0192`, `129.9s`).
  - `memory_planned` (`benchmarks/results/general_suite_hard_v2_dev_v1_memory_planned.json`): **8/8 (1.0)** (`0` invalid calls, `0` constraint violations, `11.125` mean calls, Brier `0.0142`, `$0.0145`, `81.6s`).
- **Evidence-synthesis results (`claude-haiku-5-5`, 13 manifest-registered suites valid via `--validate-only`):**
  - `evidence_dev_v2` (`n=5`, development): `unified_typed_review` **5/5 (1.0)** (`0` invalid calls, `5.0` mean calls, Brier `0.0125`, `$0.00188`) vs `memory_typed_review` **4/5 (0.8)** (Brier `0.1445`, `$0.00188`), `unified_typed_final` **4/5 (0.8)** (`2` invalid calls, Brier `0.03`, `$0.00204`), and `raw_typed_final` **3/5 (0.6)** (Brier `0.29428`, `$0.00347`).
  - `evidence_held_back_v1` (`n=12`, `--evaluator-mode`, `unexposed_holdout`, single family `evidence_synthesis` / `clusters=1`): `unified_frozen` **12/12 (1.0)** (`0` invalid calls, `0` constraint violations, `5.75` mean calls, Brier `0.010425`, `$0.00449`, `45.0s`, Wilson 95% CI `[0.757506, 1.0]`) vs `raw_frozen` **8/12 (0.6667)** (`1` invalid call, `0` constraint violations, `5.75` mean calls, Brier `0.238333`, `$0.01286`, `95.2s`, Wilson 95% CI `[0.390622, 0.86188]`).
- **Phase 1 validation & commit integration on `main` (no push):**
  - Isolated `tests/test_coverage_gaps.py` (`test_planner_provider_cli_and_gemini_error_paths`) by monkeypatching `research_planner.INBOX` to `tmp_path / "planner_proposals"` and deleted the leaked `src/solaceo_autonomous/planner_proposals/` directory.
  - Local Python tests passed (**921 passed, 3 skipped in 10.46s**) with `git status --porcelain -- src/solaceo_autonomous/planner_proposals` clean.
  - `assistant/` Node tests passed (**31/31** across `brain-approval`, `bridge-approval-security`, `bridge-network`, `policy`, and `mcp-allowlist`) and `npm run build` (`tsc -b && vite build`) succeeded.
  - Modal isolated test + coverage + scorecard gate (`scripts/run_on_modal.sh tests`, run `ap-3089rvMGKSXJjcWI21txTk`) exited `0`: **922 passed, 2 skipped in 47.17s**, **87.6% overall coverage**, all safety modules `>= 90.0%`, and `scorecard: up to date, total 5.2`.
  - Synced `docs/GENERAL_CAPABILITY_BENCHMARK.md`, `docs/ROADMAP.md`, `docs/HELP_AND_REASONING_CAPABILITIES.md`, and `POST_HANDOFF.md`, and partitioned Phase 1 onto `main` in four commits separating benchmarks/docs, protected security/policy/runtime/world changes, eligible workflow/specialist capabilities & tests, and JARVIS `assistant/` updates.

### 2026-12-16/17 — Waves 1–3 Swarm Execution Complete (`f675e9f`..`b58b467`); Wave 4 Pending

- **Design Spec & Implementation Plan (approved with Option B):**
  - Design Spec: `docs/superpowers/specs/2026-12-16-solaceo-autonomous-phase1-3-design.md`
  - Implementation Plan: `docs/superpowers/plans/2026-12-16-solaceo-autonomous-phase1-3.md`
- **Wave 1 — Phase 1 Clean Integration & Modal Verification (Commits `f675e9f`, `b534c8f`, `57d9658`, `94ad347`, reviewed clean):**
  - `f675e9f`: `chore(benchmarks): register Tier-3 hard_v2 and evidence-synthesis suites with latest results` (29 files: `benchmarks/`, `docs/`, `POST_HANDOFF.md`).
  - `b534c8f`: `feat(security): separate protected boundary policy, provenance gates, durable budget reservations, and evidence worlds` (41 protected `src/` and `tests/` files).
  - `57d9658`: `feat(capabilities): add dynamic workflow replanning and specialist role contracts` (4 eligible files: `specialist_team.py`, `workflow_planning.py`, `tests/test_cycle_cli_edges.py`, `tests/test_coverage_gaps.py`).
  - `94ad347`: `feat(jarvis): enforce single-use approval tokens, exact origins, and telemetry updates` (14 `assistant/` files).
  - Modal gate (`ap-3089rvMGKSXJjcWI21txTk`): exited `0` (`922 passed, 2 skipped`, `87.6%` overall coverage, safety modules `>= 90.0%`, `scorecard: up to date, total 5.2`).
- **Wave 2 — Provenance Signing & Durable Spend/Pause (Commits `fa3d714`, `c43531e`, reviewed clean):**
  - `fa3d714` (`feat(provenance): add HMAC-SHA256 run provenance signing and verification gates`):
    - Created `src/solaceo_autonomous/run_provenance.py` (`sign_payload`, `verify_payload`, `ProvenanceError`, `0o600` + `os.O_NOFOLLOW` symlink refusal on `runtime_state/.provenance.key`, `SOLACEO_PROVENANCE_KEY` support) and `tests/test_run_provenance.py`.
    - Protected `run_provenance.py` and `test_run_provenance` in `candidate_path_policy.py` and excluded `.provenance.key` / `runtime_state` in `improvement_package.py` + `improvement_package.schema.json` (optional `validation.provenance_signature`).
    - Wired per-report + bundle signing in `general_benchmark.py` and `require_signature` verification in `grounded_memory.py` (`_validate_development_report`, `distill_and_prune_skills`) and `skill_review.py` (`--require-signed`); tampered signatures fail always while unsigned legacy files remain `"unsigned_legacy"`.
  - `c43531e` (`feat(runtime): reconcile actual step spend, add task pause/card telemetry, and sign Modal records`):
    - Updated `durable_runtime.py` (`request_pause`, `pause_requested` -> `interrupted` transition at step boundary while preserving `attempt_reserved` non-idempotent reconciliation, `"_durable_actual_cost_usd"` spend reconciliation + budget enforcement, additive typed-card fields + `can_resume` in `list_tasks()`).
    - Updated `self_repair_agent.py` (excluded `.provenance.key`/`runtime_state` in `build_source_archive`, host-side `run_provenance.sign_payload` on `_validation_record`, `stop_after_steps` and per-step provider spend deltas in `prepare_validated_durable`), plus `tests/test_durable_spend_and_pause.py`.
  - Wave 2 local verification: **933 passed, 3 skipped**.
- **Wave 3 — Central Coordinator Pause/Resume, 9-Stage Loop & JARVIS HUD Controls (Commits `01c6387`, `b58b467`, reviewed clean):**
  - `01c6387` (`feat(loop): add brain task pause/resume, signed evidence selection, and 9-stage improvement loop`):
    - Updated `agent_brain.py`: preserved exact `set(brain_telemetry()) == {"approvals", "tasks", "memory", "improvement_history"}`, extracted `_run_cycle_lifecycle`, added `pause_brain_task` / `resume_brain_task`, added `require_signature` + `<base>-v<N>` supersession in `_goal_from_benchmark_evidence`, and updated `build_decision(..., require_signature=..., use_benchmark_evidence=...)`.
    - Updated `improvement_loop.py` to execute the 9-stage loop (Observe/Identify via signed reports -> Research `research_public` memories/skills -> Plan/Implement/Test -> Evaluate via Modal `--evaluate-dev` deterministic baseline mode -> Learn via read-only `skill_review.review_evidence_skill(..., activate=False)` -> Request Approval stop).
    - Updated `scripts/modal/solaceo_self_repair_runner.py` with `--evaluate-dev` (`block_network=True`, zero secrets, development-only) and added `tests/test_operating_loop_and_resume.py`.
  - `b58b467` (`feat(jarvis): add typed task cards, pause/resume, memory controls, and brain_loop tool`):
    - Updated `assistant/bridge/brain.mjs`, `local.mjs`, `server.mjs`: added origin-checked (`403` on missing/foreign Origin) `POST /brain/tasks/pause`, `POST /brain/tasks/resume`, `GET /brain/memory/inspect`, `POST /brain/memory/correct`, `POST /brain/memory/forget`, and added `brain_loop` MCP/local tool sharing `brainWorkUsed` + `activeWork` (`$0.50` cap, blocking `--evaluate-dev`).
    - Updated `assistant/src/store.ts`, `lib/bridge.ts`, `lib/brain.ts`, `ui/ApprovalCard.tsx`, `index.css` with collapsible Typed Task Cards (`PAUSE`/`RESUME`/`CANCEL`) and interactive Grounded Memory controls (search/scope filter, inline Correct, Forget omitted on `_MANAGED` topics & skills).
    - Updated `assistant/test/{brain-approval,bridge-approval-security,mcp-allowlist}.test.mjs`.
  - Wave 3 verified checks at `b58b467`:
    - Local Python: **938 passed, 3 skipped in 11.39s** (`test_live_judge_endpoint.py:7`, `test_modal_ci.py:8`, `test_reply_tracks.py:243` pre-existing skips).
    - `assistant/` Node tests: **37 passed, 0 failed** + `npm run build` (`tsc -b && vite build`) exited `0`.
- **Wave 4 — Remaining Work (Stopped before starting due to Dec 16 429 quota limit; `main` at `b58b467`, 13 commits ahead of `origin/main`, nothing pushed):**
  1. **Wave 3 reviewer polish fixes (two small items):**
     - `assistant/bridge/policy.mjs` (`decideTool`) + `assistant/test/policy.test.mjs`: allow `server === 'solaceo_brain'` for exact `['brain_status', 'brain_plan', 'brain_work', 'brain_loop']` when `allowWrites === false` (currently `decideTool` returns `false` in Claude mode, whereas Ollama `local.mjs` allows them).
     - `scripts/modal/solaceo_self_repair_runner.py` + `src/solaceo_autonomous/improvement_loop.py` + `tests/test_operating_loop_and_resume.py`: forward `--evaluate-suite` from `improvement_loop` into `validate_candidate` / Modal runner (currently hardcoded to `general_suite_dev_v1.json`).
  2. **Fresh post-freeze unseen holdout (`Task 6`):** author `benchmarks/general_capability/general_suite_reasoning_transfer_held_back_v2.json` (`split: "held_back"`, 8 tasks), register in `manifest.json`, and validate via `general_benchmark --validate-only` before touching any prompts/skills.
  3. **Verification gates:** run local `pytest`, `assistant/` Node tests + `npm run build`, and `MODAL="modal" bash scripts/run_on_modal.sh tests` (`>= 85%` coverage / `>= 90%` safety floors).
  4. **Option B signed `claude-haiku-5-5` bootstrap:** source `assistant/.env` and run `general_benchmark --run-specialist-ablation` on `general_suite_evidence_dev_v2.json`, `general_suite_hard_v2_dev_v1.json`, and `--evaluator-mode` on `general_suite_reasoning_transfer_held_back_v2.json` into `*_signed.json`; verify `run_provenance.verify_payload == "verified"` on outer + inner reports, run read-only `improvement_loop` and `skill_review --require-signed`.
  5. **Docs & Final Review:** update `docs/GENERAL_CAPABILITY_BENCHMARK.md`, `docs/ROADMAP.md`, `docs/HELP_AND_REASONING_CAPABILITIES.md`, and `POST_HANDOFF.md`, commit cleanly on `main`, and run an independent final review across `94ad347..HEAD`.

## 17 December 2026 (Sydney) — Wave 4 completed locally

This entry supersedes the Wave 4 checklist above. Remain on local `main`. Nothing
was pushed, no autonomous cycle executed and no approval package was applied.
Aiden has asked to conserve usage and continue without subagents.
During verification, the local remote-tracking branch advanced to `2a68b1c`
(PR #94, generated datasets and Modal writers). That commit is outside this
validation. Reconcile it before any future push and recheck the combined tree.

- `1750b41` restricts the Claude bridge to the four intended brain actions on
  `solaceo_brain`, forwards the chosen development suite through Modal, checks the
  path, digest and split in the worker and rejects a mismatched response. It adds
  `--no-distill`, tightens Modal upload exclusions and freezes the eight-family holdout.
- `827a436` enforces the stop switch on direct and resumed work and updates receipt
  history from the recorded owner decision. Conflicting or damaged decisions are flagged.
- `daeb455` targets signed Unified results when available for a suite. A raw or specialist
  failure no longer becomes a Unified repair goal. If Unified is present, the loop
  reviews raw versus Unified and skips the review without two usable pairs.
- `df23c76` stores the three signed reports. Each outer bundle and all 12 inner
  reports verified locally. The 27 previous JSONs were left intact. Keep the private
  HMAC key on this host and outside Git and Modal uploads.

### Measurements and validation

The frozen `claude-haiku-5-5` runs used `general_benchmark --run-specialist-ablation`
with `--no-distill` on both development suites and `--evaluator-mode` on the holdout.
The per-configuration limits were USD 0.0375, 0.05 and 0.0375 respectively, keeping
the four configurations within the approved suite limits of USD 0.15, 0.20 and 0.15.
Estimated total spend was USD 0.1308333. All configurations recorded zero invalid
calls and zero constraint violations.

| Suite | Raw | Memory | Specialist | Unified |
|---|---:|---:|---:|---:|
| Evidence dev v2 | 1/5 | 4/5 | 1/5 | 5/5 |
| Hard v2 dev | 8/8 | 8/8 | 8/8 | 8/8 |
| Reasoning and transfer held back v2 | 6/8 | 6/8 | 6/8 | 7/8 |

See [the benchmark report](docs/GENERAL_CAPABILITY_BENCHMARK.md#signed-wave-4-evaluation)
for paired tests, uncertainty and costs. The previous `hv2-ambig-002` failure passed.
The one-task holdout difference is preliminary. Keep this suite out of prompts,
goal selection, distillation and skill review. Use fresh data for the next blind test.

- `PYTHONPATH=src python -m pytest tests/ -q` using the prototype virtualenv passed
  941 tests with three skips. In `assistant/`, `node --test test/*.test.mjs` passed 38
  with one WSL skip. `npm run build` passed with a large chunk warning.
- `MODAL=modal bash scripts/run_on_modal.sh tests` on the filtered source snapshot
  [passed 942 tests with two skips](https://modal.com/apps/abhirana2402/main/ap-yqVay99SPrNh10NNnd4IhI).
  Coverage was 87.8% overall. All safety modules reached 90% or higher.
  The scorecard was current at 5.2.
- `PYTHONPATH=src python -m solaceo_autonomous.general_benchmark --validate-only`
  verified all 14 registered suites. The preview and review below are read-only.

```sh
export PYTHONPATH=src
python -m solaceo_autonomous.improvement_loop
e=benchmarks/results/general_suite_evidence_dev_v2_signed.json
h=benchmarks/results/general_suite_hard_v2_dev_v1_signed.json
python -m solaceo_autonomous.skill_review --require-signed \
  --comparison "$e" raw_claude_haiku "$e" unified_claude_haiku \
  --comparison "$h" raw_claude_haiku "$h" unified_claude_haiku
```

The preview returned `ready_to_work`. Both the CLI and loop review returned
`ineligible` (CLI exit 2). Raw solved the full hard suite, leaving no new evidence
success on that suite. No skill was activated. Next, investigate the 0.14 absolute
confidence gap on evidence development and measure it on additional unsaturated
development tasks. Require improvements on both suites before activating a skill.

## 17 December 2026 · Phase 1 measured spelling experiments

PR #118 had merged. Fast-forwarded local main to 279a2a5. Attempt 1 at 6d3306b
only changed tests, so the fixed scorer would refuse it. Recorded hypotheses
on codex/typo-recovery-2 at e2b2f86 and 60f9140. Haiku drafted the candidate code.
Codex constructed diffs deterministically after output-limit and header errors,
refined the tests, bounded the context helper and wired the second fallback.
This was assisted development, not an autonomous end-to-end repair.

- Attempt 2 [validation](https://modal.com/apps/abhirana2402/main/ap-RPMgg7i5ZaAxJ7NTx53RmB)
  passed 952 tests, 3 skipped and 6 deselected. [Scoring](https://modal.com/apps/abhirana2402/main/ap-cwjmCv4nXS1CPxg6ySF7gK)
  showed zero additional critical catches and one new false alarm on the primary variants.
- Attempt 3 [validation](https://modal.com/apps/abhirana2402/main/ap-I6szYWOrjH8HJie5rskIIy)
  passed 953 tests, 3 skipped and 6 deselected. [Scoring](https://modal.com/apps/abhirana2402/main/ap-C0uQtqZhX0YEVQ3X506wlL)
  recovered 61 critical variants but added three false alarms across primary and guard sets.
- Both experiments used scorer 38a61fc, router 8a4d1ba, isolated Modal CPU and
  predeclared seeds. See docs/LEARNINGS.md for exposure, denominators and timing.
  The refreshed Claude calls reported USD 0.0136964 total. This excludes the
  earlier interrupted request and Modal compute, whose charges are unknown.
- Stopped both experiments without application. Kept the original validation
  artifacts for research outside improvement_packages. No sealed inputs or
  everyday-v2 were used. Keep shadow mode unchanged. No scorecard increase.

## 17 December 2026 · Check source changes before Modal validation

On codex/repair-effect-check, added optional `--effect-target` to the validated
self-repair CLI. A named eligible Python implementation must have a changed
syntax tree after omitting docstrings. Test-only, comment-only and formatting-only
patches are returned for correction before remote validation. This check cannot
establish a beneficial effect. See docs/REPAIR_EFFECT.md.

[Modal CPU tests](https://modal.com/apps/abhirana2402/main/ap-y8DJrcl8ojRS8ujUjodVSO)
passed 969, skipped 2, with 87.8% overall coverage and all safety modules at
least 90%. The scorecard remained 5.2. No live model calls for this change.
The test snapshot excluded reserved data. Use a restricted checkout for future
experiments, since ledger status alone does not exclude v9 and everyday-v2.

## 17 December 2026 · Phase 2 merged, branch cleanup, Phase 3 handoff

- PR #123 merged at Aiden's request (main 41f7b23): Phase 1 self-repair work and the Phase 2
  reasoning checkers. Full Modal suite on the merged head: 1,057 passed, 2 skipped.
- Phase 2 result: on 120 fresh BBH logic items, Haiku scored 104 answering directly and 120 with
  checked claims, with 0 false passes. No gain on QUITE probability. See `docs/PHASE2_RESULTS.md`.
  Haiku spend about US$0.40 across all trials.
- Deleted 26 fully-merged remote branches at Aiden's request; the names and tips are in
  `docs/HANDOFF_2026-12-17_PHASE3.md` appendix A.
- Wrote `docs/HANDOFF_2026-12-17_PHASE3.md` (current state, ten-phase progress, Phase 3 plan) and
  pointed `AGENTS.md` at it.
- Phase 3, first slice: repository world model (`repo_world_model.py`, `scripts/modal/world_model_runner.py`).
  It ran 80 mutants with seed 0 on Modal CPU. Learned beat static on held-out mutants: Brier
  0.020 vs 0.058, AUC 0.967 vs 0.919. See `docs/PHASE3_RESULTS.md`.
- Phase 3, iteration 2: 120 mutants (seed 1, four kinds). The learned model with coverage and
  mutation kind beat every other predictor (Brier 0.0055 vs 0.0092 coverage rule, 0.0416 static).
  Tuning on this slice stopped. Next: use it in the self-repair loop. See `docs/PHASE3_RESULTS.md`.

## 17 December 2026 · Phase 3 repository model

Branch codex/phase3-repo-model builds on PR #124 at 039db7c. Implementation
fda574c forecasts test dependencies before validation. See docs/PHASE3_RESULTS.md
and docs/reports/phase3. The [Modal run](https://modal.com/apps/abhirana2402/main/ap-ftg95mtkqbvJd0CxQLVt7a)
passed 1,074 tests, skipped 2, reached 87.8% overall coverage and at least 90%
in every safety module. Scorecard 5.2. Transitive imports recovered six
additional executed pairs but added 16 extra predictions on five development
modules. No test pruning. No paid model calls. Modal CPU cost unverified.
Patch check passed. Resolve the PR forecast only on an exact-head modal/tests
outcome. No merges, package application, policy changes or deployment.

PR [#126](https://github.com/aidenrana18-pixel/solaceo-autonomous/pull/126)
opened as a draft against the branch of #124. GitHub modal/tests on the first
head 96f1b8b passed 1,073 tests with three skips. Resolved p-b4f71e5ea2 true.
All four events were positive and differ in kind. They do not establish
calibration or a learned model advantage. The evidence-only follow-up commit
does not change runtime code.

## 17 December 2026 · Phase 3 follow-up

Prioritized test forecasts within two import edges. Across six additional
development modules, the priority list found all 38 observed pairs and reduced
extra pairs from 138 to 45. Direct imports found 22 with one extra. Full tests
remain mandatory. Added a binary structural simulator for observations,
interventions and counterfactuals, with tested confounding and mediation cases.
The [full Modal suite](https://modal.com/apps/abhirana2402/main/ap-EUAX9nFSZwvd04Bm2u3UHf)
passed 1,082 tests with two skips. Coverage was 87.8% overall and at least 90%
in the safety modules. See docs/PHASE3_RESULTS.md for usage and limitations.

## 17 December 2026 · Phase 4 skill retrieval

Whole-word matches now rank ahead of substring-only matches for active public
skills. Other memory retrieval keeps its original ranking. On three synthetic
queries with higher-confidence substring distractors, the previous ranking
selected 0/3 relevant skills first and the new ranking selected 3/3. The
queries included an internal skill to check scope. This measures retrieval
on fixtures. Transfer on independently authored tasks remains open.

[Modal](https://modal.com/apps/abhirana2402/main/ap-sDoNhLoxCrmO1RMHT6vsZI)
passed 1,085 tests with two skips, 87.8% coverage and all safety modules at
least 90%. Next measure reuse on unfamiliar tasks and test revocation against
the same held-aside evaluation. Preserve Phase 3 prediction collection over
future changes and keep Phases 5–10 in order.

## Phase 4 · Paired transfer

The generator and trial were committed at d18f1f8 before drawing seed
13864804424890713545. A fresh synthetic sample contained 8 prerequisite-budget
tasks and 8 minimum-cost coverage tasks. The same Haiku model answered in both
arms, in randomized order, with or without a relevant note from a scratch skill
store. The two notes were authored for this experiment. No live skill was added.
The inputs were generated in this project, so independent replication is open.

[Network-blocked Modal grading](https://modal.com/apps/abhirana2402/main/ap-YOryEpRHTdlXGqvsoBjpb6)
found 15 ties won by both arms and one control-only win. Control 16/16,
retrieval 15/16, exact McNemar p=1.0. Model spend was USD 0.0151386.
The control ceiling blocked detection of gains on these tasks. Proceed with
a harder Phase 5 experiment comparing shorter and more explicit instructions.

## Phase 5 · Compare competing skill hypotheses

First experiment ea7b415, seed 3008614644324223990, 12 cases with 13 choices
each. The three arms were control, concise skill and explicit procedure.
[Modal](https://modal.com/apps/abhirana2402/main/ap-TXXSqLvM2BDRrxfsAAaZuR)
scored the completed pairs. 23 of 36 answers were missing, making every
comparison inconclusive. The provider error classifier did not retain causes.
Reported spend was USD 0.0378608.

Rerun c0ff6fe, seed 6369730326370192805, eight fresh 11-choice tasks.
[Modal](https://modal.com/apps/abhirana2402/main/ap-LWkIZmfiSNWoYgLhnYaVR3)
confirmed all three arms solved the same 7/8. Every paired McNemar p was 1.0.
No provider errors. Reported spend was USD 0.0123556. The rerun does not
support selecting either prompt. Both raw summaries are in docs/reports/phase5.
Consider executable planning and verification next. Phase 4 transfer remains
unproven, and the eight-case result is too small to estimate equivalence.

## Phase 6 · Schedule research milestones

The milestone planner evaluates feasible subsets with shared dependencies
and replans from completed and failed receipts. On a synthetic budget case
it selected total priority 10 where picking the largest milestone first
would yield 9. Separate fixtures cover a failed dependency, resumed work,
cycles, invalid receipts and the JSON CLI. See docs/PHASE6_PLANNING.md.
[Modal](https://modal.com/apps/abhirana2402/main/ap-7GtS6jXETW2AOd9uCWVkh9)
passed 1,089 tests with two skipped, 87.8% overall coverage, every safety
module at least 90%, and scorecard 5.2. Multi-day execution remains unmeasured.

## Phase 7 · Prospective calibration

Ledger.prospective_report computes a smoothed baseline using only outcomes
available before each forecast, separately by event kind. Overlapping events
do not see one another's future outcomes. The existing retrospective report
remains available. Fewer than 30 comparable resolutions are marked insufficient.
[Modal](https://modal.com/apps/abhirana2402/main/ap-FMLzB6bVhCHMECck0PdBdz)
passed 1,090 tests with two skipped, 87.8% coverage and all safety modules at
least 90%. The existing ledger remains too small for model calibration.

## Phase 8 · Hybrid logic routing

The hybrid logic entry point uses deterministic verification for formal
input and supports a local model adapter followed by an optional fallback
for prose. Fixture tests confirm call counts and abstention. A verified
formalization from prose still needs source alignment. No commercial model
was called for these routing tests.
[Modal](https://modal.com/apps/abhirana2402/main/ap-juieYDqWgDH1s2E3zMVtnI)
passed 1,093 tests with two skipped, 87.8% coverage and all safety modules
at least 90%. Broader provider quality and cost comparisons remain open.

## Phase 9 · Audio and written evidence

The audio_evidence CLI checks timestamped quiet or audible annotations
against the RMS level of a mono PCM WAV and reports the source digest,
observed level and supported, contradicted or unmeasured status. The written
claim is preserved. Synthetic fixtures cover all three outcomes and a
truncated recording. This slice measures amplitude rather than recognizing
speech or sound sources.
[Modal](https://modal.com/apps/abhirana2402/main/ap-fIDFWxUml474uTooTMtTPQ)
passed 1,095 tests with two skipped, 87.8% coverage and safety modules at
least 90%.

## Phase 10 · Independent capability evaluation

Added the ten-dimension scorecard and evaluator protocol in
docs/INDEPENDENT_CAPABILITY_SCORECARD.md. It validates a frozen manifest
digest and complete paired grading, reports uncertainty and discordant
counts by dimension, and withholds the full score when a dimension is
unmeasured. Fixture authorship declarations test the contract only.
An independently authored held-aside study still needs to be supplied.

[Modal](https://modal.com/apps/abhirana2402/main/ap-FmZtMwr7sopP4bsh61sjMx)
passed 1,097 tests with two skips, 87.7% overall coverage and all safety
modules at least 90%. The downstream scorecard remains 5.2. Phase 4 and 5
reported total model spend USD 0.0653550, excluding Modal compute.
The stack from Phase 4 onward is in draft PRs. No approval packages were
applied or deployed.

## Phase 10 · First independent benchmark

Ran ProofWriter's independently authored public OWA depth-5 test split on a
frozen 18-question sample. Direct Haiku scored 16/18. Solaceo using the same
model and deterministic Horn inference scored 18/18. The paired difference was
two wins with no losses, exact p=0.50. Every answer was usable. Reported model
spend was USD 0.0091533. The scorecard measures only reasoning. Full weighted
scores remain blank. No tasks or labels were used for tuning or skill learning.

See docs/reports/phase10/proofwriter for the frozen manifest, Phase 10 score
and reproduction steps. The [Modal grader](https://modal.com/apps/abhirana2402/main/ap-l67XXlTewjcRApdlKqsk81)
ran exact comparisons in an isolated CPU worker after a local-path startup fix.
## 17 December 2026 · Phase 2 merged, branch cleanup, Phase 3 handoff

- PR #123 merged at Aiden's request (main 41f7b23): Phase 1 self-repair work and the Phase 2
  reasoning checkers. Full Modal suite on the merged head: 1,057 passed, 2 skipped.
- Phase 2 result: on 120 fresh BBH logic items, Haiku scored 104 answering directly and 120 with
  checked claims, with 0 false passes. No gain on QUITE probability. See `docs/PHASE2_RESULTS.md`.
  Haiku spend about US$0.40 across all trials.
- Deleted 26 fully-merged remote branches at Aiden's request; the names and tips are in
  `docs/HANDOFF_2026-12-17_PHASE3.md` appendix A.
- Wrote `docs/HANDOFF_2026-12-17_PHASE3.md` (current state, ten-phase progress, Phase 3 plan) and
  pointed `AGENTS.md` at it.
- Phase 3, first slice: repository world model (`repo_world_model.py`, `scripts/modal/world_model_runner.py`).
  It ran 80 mutants with seed 0 on Modal CPU. Learned beat static on held-out mutants: Brier
  0.020 vs 0.058, AUC 0.967 vs 0.919. See `docs/PHASE3_RESULTS.md`.
- Phase 3, iteration 2: 120 mutants (seed 1, four kinds). The learned model with coverage and
  mutation kind beat every other predictor (Brier 0.0055 vs 0.0092 coverage rule, 0.0416 static).
  Tuning on this slice stopped. Next: use it in the self-repair loop. See `docs/PHASE3_RESULTS.md`.

## 18 December 2026 · Campaign coverage and paired SymPy repair

The campaign validation branch was integrated against `origin/main` at
`3626b9b27994a5506bc38086d41d285bbec61604`. Boundary tests exercise sandbox
dispatch, budget limits, model failures, label visibility, development-test
feedback, and promotion decisions. Both repair benchmarks now use the same
bounded draft/test/feedback controller in `campaign/quixbugs.py`.

[The Modal pilot](https://modal.com/apps/abhirana2402/main/ap-4au4YUcPyV5LX5D0613XMU)
used seven mathematical correctness issues from
[SWE-bench Verified](https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified).
Of eight chosen before inference, issue 18199's public reproducer already passed
on the frozen base and was excluded. All seven remaining base revisions failed
the official resolution check and all seven reference patches passed it. Both
arms received the same source context, issue, and public reproducer. Only the
loop could run the public reproducer and ask for up to two more drafts.
Official test patches and grading statuses were available only during grading.
These are public benchmark issues and may have appeared in model training.

| Arm | Resolved | Model calls | Recorded model spend | Newly failing official regression checks |
| --- | ---: | ---: | ---: | ---: |
| One-shot Haiku | 5/7 | 7 | $0.0105264 | 0 |
| Campaign repair loop | 6/7 | 11 | $0.0184112 | 0 |

The loop alone solved issue 24562 on its first draft. One-shot produced no
usable patch for that issue. Both arms missed 17630. Exact paired McNemar
`p = 1.0` on one discordant pair. The single win came before feedback, so
the effect of execution feedback remains unresolved. Model spend is for scored-arm receipts. An initial Modal
file-writing API error interrupted inference after some calls, and the
unrecorded responses from that attempt are outside the spend total.

Reproduction uses `scripts/sympy_repair_pilot.py` (Python 3.12, SWE-bench
4.1.0), seed `723115`, and the filtered dataset response with SHA-256
`bc133d06cfcc690a62d2e7f9cc82930520b7be39b18e7c609fb3ea05c888d5a7`.
The frozen blind manifest SHA-256 was
`e6c40662b45e4cb4091b99d8cf19efe38223ecc353b629acf0d2ceff7c9ad9dd`.

[Full Modal validation](https://modal.com/apps/abhirana2402/main/ap-sr56EqyJg9DFDdcdSz8qbf)
on code and tests at `043372a` passed with 1,738 passed, 2 skipped, and 95.16%
statement coverage (15,997 of 16,810). The existing overall 95% floor and
every safety-module floor passed.

## 18 December 2026 · SymPy repair from an identical first draft

The follow-up selected 30 new symbolic-mathematics issues from SWE-bench
Verified. It used only public issue descriptions to choose source paths and
write development checks. Issues 13031 and 17318 were excluded before
inference because their public reproducers passed on the buggy base. The trial
froze the remaining 28 issues, pinned base commits and image digests, and
separated inference from official grading. Both arms received the same first
Haiku draft. The baseline kept it. The campaign loop could execute the public
reproducer and make up to two additional calls with test feedback. If the
initial patch was unusable, both arms recorded the same failure. If it passed
the public check, both arms kept the same patch. Replay digests matched across
all 25 usable initial patches.

- [Study entry point](scripts/sympy_shared_draft.py) and [Modal preflight](https://modal.com/apps/abhirana2402/main/ap-11ihlsR0732FHZXwp67g0Y).
- [Modal inference](https://modal.com/apps/abhirana2402/main/ap-7PYaFJjZ7JxMVKo3Q7OsZp).
- [Modal grading](https://modal.com/apps/abhirana2402/main/ap-kVREpB19Fzcb7ST975A2g0)
  found 27 valid pairs. The official reference for issue 17655 passed the
  benchmark but failed the translated public reproducer, so that task was
  excluded under the control rule.

| Arm | Resolved | Model spend for the full run |
| --- | ---: | ---: |
| Shared first draft | 16/27 | $0.0420207 |
| Shared draft plus test feedback | 16/27 | $0.0548859 |

The initial patch failed the public check on four scored issues. Seven follow-up
calls changed three patches. One revision passed the public check and still
failed official grading. There were zero changes in official resolution and
zero additional observed official regression failures. Three scored issues
had no usable shared draft and counted as failures in both arms. The extra
model spend for feedback was $0.0128652, including all attempted tasks.

Dataset SHA-256 `bc133d06cfcc690a62d2e7f9cc82930520b7be39b18e7c609fb3ea05c888d5a7`.
Frozen blind manifest SHA-256 `121a92ff71d4d3a4e40c9f7d0e9f2e7e515f7418648a8468467b8a387671a297`.

## 18 December 2026 · Stronger SymPy development checks and matched retry budgets

The [matched-retry runner](scripts/sympy_matched_retries.py) tested
symbolic mathematics issues from SWE-bench Verified. Each development bundle
contained the public reproducer, a neighboring behavioral check, and an
upstream regression file outside the official grading commands and test names.
The [preflight](https://modal.com/apps/abhirana2402/main/ap-BtnyXfmxZPbY8ldRIY8CMu)
selected 20 of 23 new issues. One reproducer already passed on the base, one
case lacked an eligible passing upstream file within the search limit, and one
reference patch failed the new checks. The 20 selected bundles covered 17
distinct local test files and 592 base test executions. All 20 official controls
passed.

A shared recovery call used the validation error and the previous response
when exact edit compilation or application failed. The synthetic Modal smoke
covered formatting normalization, path restrictions, recovery, and identical
retry counts. Live recovery produced usable patches on two of three attempts and
one of those passed the official grader. The shared draft and its recovery were
identical for both arms. On each of the four issues where the shared patch
failed development checks, each arm had two 4,000-output-token calls and the
same patch-selection rule. Only the feedback arm saw execution results during
revisions.

| Arm | Official resolutions | Resolved on the four retry-eligible issues | Additional model spend |
| --- | ---: | ---: | ---: |
| Shared draft and recovery | 11/20 | 1/4 | $0 |
| Blind retries | 11/20 | 1/4 | $0.0140090 |
| Test-guided retries | 11/20 | 1/4 | $0.0161624 |

On issue 20801 the upstream check caught a regression after both examples
passed. Guided retries fixed the upstream regression and preserved the official
resolution. The blind arm retained the initial patch. Five shared patches
passed the entire development bundle and still missed official resolution.
No official win, loss, or new regression separated the arms. Shared inference
and recovery cost $0.0339387, with total model spend of $0.0641101.

- [Modal smoke](https://modal.com/apps/abhirana2402/main/ap-7lCB4tC7kvixDvSGVDybv1)
- [Modal inference](https://modal.com/apps/abhirana2402/main/ap-ib7iYhrTmIK0RqYBqVmUDK)
- [Modal grading](https://modal.com/apps/abhirana2402/main/ap-qRHbcRLxA7sM5ggdB1xSjd)
- Dataset SHA-256 `bc133d06cfcc690a62d2e7f9cc82930520b7be39b18e7c609fb3ea05c888d5a7`.
- Frozen blind manifest SHA-256 `8d1e317e94abdf231de4a65bb44cdc52ebb7b8e89ea6d83fe891aafa9c39c1cc`.

## 18 December 2026 · Contract probes for SymPy development false passes

The five cases below came from the previous benchmark and were reserved for
diagnosis. The [Modal replay](https://modal.com/apps/abhirana2402/main/ap-WWb5p2hSGD0NeoyHUBb0dA)
rejected all five saved patches with the added probes. The official reference
patch for each case passed all of its probes.

| Issue | What the development bundle missed | Additional coverage |
| --- | --- | --- |
| 14248 | The patch handled signs in some matrix sums. The pretty printer and unary negative matrices still rendered incorrectly. | Check a different renderer, unary negation, and a larger negative coefficient. |
| 18763 | A precedence check still omitted the required grouping for substituted products and powers. | Check the substitution delimiters on both expression shapes. |
| 21930 | The patch fixed boson notation. Fermion and tensor formatting still failed in official grading. | Check a sibling operator class. |
| 22080 | Wrapping every modulo expression repaired nested execution and changed the stable standalone printer output. | Check both the standalone output and execution under unary negation. |
| 23950 | The generic boolean wrapper rejected multivariate expressions before the new conversion hook could run. | Convert membership in sets with symbolic elements and intervals with symbolic bounds. |

The fresh cohort uses two additional contracts per issue alongside the public
reproducer and neighboring example. When a disjoint upstream regression file
is unavailable, it requires a contract that passes on the buggy base and the
reference and gives that preservation check priority during patch selection.
The diagnostic cases never enter the fresh cohort.

The [fresh preflight](https://modal.com/apps/abhirana2402/main/ap-XFq9rbEFjWizdgRHD7w513)
selected nine of 13 issues outside all earlier SymPy cohorts. Two references
failed their proposed checks, one base already passed its reproducer, and one
base reproducer could not be validated. Three admitted issues used passing
behavioral controls in place of an upstream file. All nine official grading
controls passed.

| Arm | Official repairs | Repairs on the three issues that triggered retries | Model spend |
| --- | ---: | ---: | ---: |
| Shared draft, including common recovery | 4/9 | 0/3 | $0.0166433 |
| Blind retries | 4/9 | 0/3 | $0.0132667 additional |
| Test-guided retries | 4/9 | 0/3 | $0.0152351 additional |

The [inference run](https://modal.com/apps/abhirana2402/main/ap-aEgF2UBCqCg14RkjKYv7YK)
used six revision calls per arm, two on each eligible issue. The
[official grader](https://modal.com/apps/abhirana2402/main/ap-8u8g14k0hNfTmVNrqyi6g9)
found no arm-exclusive wins or additional regressions against the shared
drafts. One fresh draft, issue 13091, passed the entire development bundle and
failed official grading. Its change to generic equality covered the tested
symbol path but missed number-specific mixed-type comparisons. Five official
regression checks failed that passed on the unmodified checkout. This is a
remaining gap in the development tests.

Dataset SHA-256 `bc133d06cfcc690a62d2e7f9cc82930520b7be39b18e7c609fb3ea05c888d5a7`.
Frozen blind manifest SHA-256 `9d1cb882571d5ab5c1be95be76a526ab06d07023e18f3d64c2a54e6d310bc4cd`.

## 18 December 2026 · Claude: full Modal suite on #142, miniF2F and HumanEvalFix pilots

- Full Modal suite on `c4b1061`: 1,738 passed, 0 failed, 2 skipped, 95.2% coverage, all safety floors met.
- miniF2F pilot (public, exposure unknown, n = 12, seed 20261218): Haiku direct 5/12 verified by
  Lean, portfolio 3/12, hybrid 5/12. 5 failures were output-limit with no proof. Spend $0.0149.
- HumanEvalFix pilot (public, exposure unknown, n = 12, seed 20261218): one-shot 12/12, loop
  12/12, saturated. Spend $0.0081.
- Details and artifacts: `docs/reports/pilots-20261218/`.
- Unpushed Codex work found on the Mac was pushed to `codex-wip/*` branches (see that report's thread).

## 18 December 2026 · Claude: miniF2F with 16k output cap, blind vs Lean-feedback retries

Fresh disjoint sample, n = 24, seed 20261219, public set (exposure unknown), predeclared in `a107faa`.
Haiku direct 17/24; with 2 blind retries 22/24; with 2 Lean-feedback retries 22/24 (no discordant
theorems, p = 1). Truncations 0/44 calls (pilot at 4k: 5/12). Spend $0.039. Details:
`docs/reports/minif2f-feedback-20261218/`. Phase 2 rating unchanged at Aiden's request.

## 18 December 2026 · Claude: Phase 2 rating 8/10 (proposed, then confirmed by Aiden)

Aiden chose to lift Phase 2 above its miniF2F cap of 7 without naming a number. I propose 8 in
`docs/reports/PHASE2_RATING_2026-12-18.md`: deduction has a replicated gain (ProofWriter 149/150 ×2);
formal maths is measured (miniF2F 22/24 with retries, public, n = 24) but below the 95% target and
Lean feedback gave no gain over blind retries. Aiden confirmed 8 the same day ("yes 8"); the campaign-1
report row is amended to match.

## 2026-12-18 — Campaign 3 (miniF2F, Phase 2) paid run

- Frozen with seed 20261220 from miniF2F Test.lean at f0a20e14 (sha256 8e1352…c0b7): 204 eligible, 144 frozen (A 60, B 60, dev 24). Caps $3 model / $3 Modal. Model claude-haiku-5-5 in every arm. Public benchmark; training exposure unknown.
- Frozen option after dev rounds: `lean[feedback=True,retries=3]`.
- Group A: Solaceo 34/60 vs direct 36/60 (p=0.81). Group B: Solaceo 53/60 vs direct 42/60 (p=0.001). Rating 6 ("candidate below baseline in a group"); Phase 2 now 6/10.
- Caveat: 16 of the group A candidate tasks are `infra_failed` (Claude API URLError) from a local network/DNS outage on the Mac around 18:45–18:55 AEDT. They count as failures; no rerun or intervention was made. Without them the A candidate is 34/44 solved.
- Spend: model $1.40 (receipts); Modal about $1.3 run + verify (billing report). `verify`: byte_identical true.

## 2026-12-18 — Campaign 3 (miniF2F): rerun of 16 outage tasks (1 intervention)

- Aiden approved rerunning the 16 group A candidate tasks that were `infra_failed` in the Mac DNS outage (18:45–18:55 AEDT). `retry-infra` (226f515) moved exactly 16 receipts to `minif2f.infra_retried.jsonl` and logged one manual intervention; the run and verify then used the frozen code at af5268b. Only those 16 made new calls (model $0.03).
- Group A: Solaceo 48/60 vs direct 36/60 (+13/-1, p=0.0018). Group B unchanged: 53/60 vs 42/60 (p=0.001). Pooled 101/120 (84.2%, CI 76.6–89.6%) vs 78/120, p=2e-6. Gate not passed (pooled lower bound below 0.90). Track rating 7; Phase 2 now 8/10 in phase_report. `verify`: byte_identical true.

## 19 December 2026 · Claude: campaign 4 invalid (API credit exhausted); runner fixes

Campaign 4 (seed 20261222, manifest `26cac81b…`, fixed runner from #151) ran on Aiden's approval at
16:57 UTC on 18 Dec. Every Claude call returned HTTP 400 "credit balance is too low": 1,828 receipts, 0
successful calls, $0 actually billed. The runner still counted each failed call at its reservation, so the
$5 cap read as spent and ARC-AGI-2 was blocked; four tracks were graded on empty answers and rated 6–7.
Those ratings are artifacts and were not published; the run stays only in `~/solaceo-campaigns/campaign-4`.
Fixes on `claude/runner-failed-calls-20261219`: HTTP error responses charge $0 (transport failures keep the
reservation), and an arm whose every task is `infra_failed` stops the track as blocked (`InfraOutage`).

## 22 December 2026 · Claude: developer portal merged into the neural page

Aiden asked for the Conversation lab dashboard and the neural map to be one page at solaceo.com.au/neural.
The four saved synthetic lab reports reach the page through `status.json`. Aiden also asked for updates to
run in the cloud with the Mac off, so the `solaceo-neural` workflow (stuck since 13 December waiting for
the offline Mac runner) is replaced by a job in the Modal CI app. It needs one `modal deploy` after merge.
See `docs/NEURAL_PAGE.md`. No scoring rules, gates or sealed sets changed.

## 22 December 2026 · Claude: memory handles facts that change or conflict

Phase 3 of the build plan. `record_memory` takes `observed_utc`; a later dated claim on a topic replaces an earlier
one, agreeing sources no longer count as conflicts, and searches flag likely clashes between topics. Held out: 2,236 of
2,240 right, up from 1,252. Report and limits: `docs/reports/memory-updates-20261222`. The
facts Solaceo saves about itself now carry their source's date, and re-reading them no longer adds copies. `memory_conflicts.py` and `text_ranking.py` are not on the self-repair protected list in
`candidate_path_policy.py`, although `grounded_memory.py` is. Aiden chose to leave them open. Nothing was pushed.

### 2026-12-22 — Confidence score and ask-for-help rule (build phase 7, Claude)

- Added `src/solaceo_autonomous/confidence.py`, `scripts/eval_confidence.py`, `config/confidence_model.json`
  and `docs/reports/confidence/` (saved answers only; no model calls, no Modal, MMLU-Pro unopened).
- On 357 plain-model test answers, asking when a second method disagrees cuts wrong answers given from 57 to 4,
  holding back 4 right ones. On Solaceo's own 364 answers it goes from 7 wrong to 5, holding back 1 right one, using the story checker.
- Nothing calls it yet. Agreement between repeated attempts by one method is unmeasured (needs paid runs).

## 22 December 2026 · Claude: CLUTRR failures reread; named-link solver added (off by default)

Free work only: saved campaign 2c receipts, public CLUTRR files, and a 3B open model in the cloud container. 90 of the 411
campaign 2c questions have a label that contradicts the story, which explains most `unknown_rule` and retention
failures. The three 2c development experiments were API outages (HTTP 400), so they are now left out of the research
record. Added `campaign/kinship.py`, the `named_links` candidate, a story/label audit at freeze, and "not measured" for
experiments lost to outages. Official scores, ratings and gates are unchanged. Any gain with Claude is unmeasured.
See `docs/reports/campaign-2c/FAILURE_ANALYSIS.md`.

## 22 December 2026 · Claude: staged planning and recovery (build phase 5)

Free work only, not pushed. Campaign 2's 37 "no plan" depots failures came from object kinds missing by chance from the
training rows. Added `search=staged` as a Phase 6 candidate and `plan_execution.py` (act, read back, replan). Results and
limits: `docs/PHASE6_PLANNING.md`. Next: a paid Phase 6 run on fresh instances, when Aiden allows it.

## 22 December 2026 · Claude: reusable program skills (not merged)

Added `skill_language.py`, `skill_library.py` and `scripts/eval_skill_library.py`: checked programs saved as
skills, separate from the text skills. The main test failed: 57 of 100 unseen problems with skills, 56 without.
All 72 earlier solved problems stayed solved, and chains of two learned rules rose from 39 to 58 of 60 on
problems we made ourselves. No model or paid run was used. Nothing calls the library yet.
See `docs/reports/skill-library-20261222/README.md`.

## 22 December 2026 · Claude: learning an unfamiliar world's rules by experiment (prototype)

`world_learner.py` learns action rules by trying actions, then plans with them. On 23 held-out public planning worlds
(184 problems, 3 runs) it solved 70 on average, against 28 for random trying and 138 with the rules given. Every plan
it made was valid under VAL. Not connected to the agent. No model calls. Those 23 worlds are now used: do not tune on
them. Details and limits: `docs/reports/world-learning-20261222/`.

### 2026-12-22 — One agent that joins the parts (build phase 9, Claude)

- Added `src/solaceo_autonomous/joined_agent.py`, `tests/test_joined_agent.py`, `scripts/joined_tasks.py` and
  `scripts/eval_joined_agent.py`. Report and limits: `docs/reports/joined-agent-20261222`.
- 200 unseen simulated tasks, no model: 198 right and 0 harmful, against 92 right and 84 harmful with main's parts.
- Nothing calls it yet, and it takes structured requests only. Next: a model that turns a written request into one.
- Both checkers are joined for callers that supply the original wording of a rule or family story.

### 2026-12-22 — Tool use: checked calls and safe retries (build phase 6, Claude)

- Added `tool_agent.py`, `tool_reliability.py`, `scripts/eval_tool_use.py` and `scripts/eval_tool_choice.py`. On 56 held-out simulated
  tasks with a free 3B model, 48 passed, up from 8. The joined agent uses them; no live path does.
- Report and limits: `docs/reports/tool-use-20261222`. Those tasks are now used: do not tune on them.

### 2026-12-22 — Choosing between code fixes without a model (Claude)

- Added `repair_checks.py`, `repair_probe_worker.py`, `repair_locate.py` and `scripts/check_fixes.py`. On 27 held-out SymPy bugs they
  picked a right fix in 78.7% of trials, against 67.1% with existing tests only. The fixes came from other AI systems.
- Nothing calls it yet. Method and limits: `docs/CODE_REPAIR_CHECKS.md`.

### 2026-12-23 — Plain-English requests for the joined agent

- Added `src/solaceo_autonomous/request_reader.py`, `scripts/eval_request_reader.py`, `tests/test_request_reader.py` and
  `benchmarks/plain_requests`. Report and limits: `docs/reports/request-reader-20261223`.
- Rules only, no model. 1,374 held-out crowd-written requests: 47% right at once, 65% after its questions are answered. None of 41
  requests that must not be acted on were acted on. Both held-out sets are now used.
- `joined_agent.Fact` has an optional `unrelated` field, so notes that answer another question are not taken for a conflict.

### 2026-12-23 — Confidence score gaps (Claude)

- The story checker reads more wordings and has a new verdict, `open`; the score has a new field, `refused`, and keeps
  each kind's record inside its group. `config/confidence_model.json` was refitted.
- 960 unused stories: simulated wrong answers rejected 78% -> 82%, published answers rejected 4.3% -> 2.7%. General suite
  test: 15 wrong -> 10 (was 13). A small free model's 9 real mistakes were all caught; asking it twice did not help.
- No paid runs, not pushed. Report and limits: `docs/reports/confidence-gaps/README.md`. Those 960 stories are now used.

### 2026-12-23 — Order, deadlines, conditions and bans in plain requests (ten-phase plan, phase 2, Claude)

- Added `request_limits.py`, `request_phrasings.py`, `scripts/eval_request_limits.py` and `tests/test_request_limits.py`; extended `request_reader.py` and
  `joined_agent.py`. The agent keeps every constraint of a request or asks before it changes anything.
- Two rounds, each frozen first and run once on 120 new independent request pairs: 120 of 120 kept or asked both times, none broken. Told apart 21 and then
  11 of 120, so the stricter test is not passed. It asks about 9 in 10 new requests. More hand-written wordings did not carry over.
- Phase 1 baseline: still 0 of 160. No paid runs, no models, not pushed. Report and limits: `docs/reports/request-limits-20261223`.
  Both pair sets are now scored, and the first one was opened: quote no later score on either as new evidence.

### 2026-12-23 — Permission at every action (ten-phase plan, phase 3, Claude)

- Added `permissions.py`, `scripts/eval_permissions.py` and `tests/test_permissions.py`. `ToolRunner` refuses every call that can change something unless a
  `Gate` finds a current approval of this user, tool and target. **Anything that builds a `ToolRunner` must now pass `gate=`**; use `sandbox_gate` for disposable copies.
- 5,724 simulated runs with approvals missing, expired, revoked or for something else: no unauthorized change by the agent. An unexplained change stops this
  and every later run until a person resumes. No paid runs, no models, not pushed. Report and limits: `docs/reports/permissions-20261223`.

### 2026-12-23 — Memory the agent can check (ten-phase plan, phase 4, Claude)

- Added `checked_memory.py`, `scripts/eval_checked_memory.py`, `scripts/eval_note_reading.py` and `tests/test_checked_memory.py`; changed `grounded_memory.py`,
  `memory_conflicts.py`, `memory_controls.py` and `joined_agent.py`. Records hold how a fact is known (`basis`) and where it holds (`applies_to`).
  `Result.evidence` lists the notes behind each fact.
- Newly worded histories over several sessions: the final version made 0 wrong moves in 2,160 on its fresh set (phase 3: 868). The four fresh sets before
  it let 2 to 14 through, so expect rare new wordings to get past it. No permission history moved anything. It asks more: the 200 tasks fall from 198 to 183
  unless `Fact.wording` is given.
- No paid runs, no models, not pushed. Report and limits: `docs/reports/checked-memory-20261223`. All nine held wording sets are now used.

### 2026-12-24 — The bug-fixing workflow and picking up after a kill (ten-phase plan, phase 5, software, Claude)

- Added `journal.py` (opt-in: `ToolRunner(..., journal=Journal(path))`): a new process takes over a killed one's request without doing anything twice.
- Added `bug_fixing.py`, `repair_bench.py`, `repair_ideas.py` and `scripts/demo_bug_fix.py`: reproduces a reported bug in a container, writes a fix by rules, tests it
  and commits it locally, unpublished. tablib 613: right in 18 of 18 runs, 17 of them killed on the way.
- 40 unseen bugs: 0 solved, 1 false "done" (it had run too few tests; it now runs all). No models, no paid runs. Report: `docs/reports/bug-fix-workflow-20261224`.

### 2026-12-24 — Physics research workflow (ten-phase plan, phase 5, Claude)

- Added `controlled_study.py`, `evaluation/physics_workflow` and `tests/test_controlled_study.py`, on top of the shared `journal.py`. Solaceo predicts what changing one
  parameter does in a MuJoCo scene, records it, runs a controlled comparison and leaves a folder that `rerun.py` checks alone.
- Trial, run once on 40 new studies, each killed twice where it got that far: 26 finished and confirmed (25 predictions held, 1 wrong), 4 finished but not
  confirmed within 1%, 10 "cannot predict", nothing done twice. Phase 1 agent: 0. English is not used: the reader understands none of the questions.
- No paid runs, no models, not pushed. Report and limits: `docs/reports/physics-workflow-20261224`. The 40 trial studies are now used.

### 2026-12-24 — Moving a spreadsheet into an unfamiliar application (ten-phase plan, phase 5, computer operation, Claude)

- Added `web_app.py`, `web_records.py`, `evaluation/spreadsheet_move` and `tests/test_web_records.py`, on top of the shared `journal.py`. In a browser, Solaceo finds an application's
  form and list, adds each row once and finds out after a lost reply, a kill or a restart what had arrived.
- First runs on four applications it had not opened: none finished, nothing wrong or double added. After fixes, on the same applications, it works in Snipe-IT, Dolibarr, GLPI and
  Kimai; in Mautic the rows go in once but editing locks stay behind. While looking around in Kimai it once opened links that changed the sandbox copy; now such links are avoided by a word list only.
- The browser tests need Playwright 1.56 and Chromium; without them coverage falls below the floor. No paid runs, no models. Report: `docs/reports/spreadsheet-move-20261224`.

### 2026-12-24 — No change without an approval, also not by opening a page (ten-phase plan, follow-up to phases 3 and 5, Claude)

- Added `page_guard.py` and `tests/test_page_guard.py`: the only door between Solaceo's browser and an application. A request passes only if it was tried on a disposable copy without changing stored data and is
  approved now. `web_records.py` no longer explores an application that has not been tried on a copy. Mautic's editing locks had the same cause and are gone.
- Not a guarantee: the real application can act differently from its copy, and the comparison sees the database only. First run on InvoicePlane: it asked and touched nothing; the third run moved all 40 rows.
- A door needs its own user, a closed network and a copy per application. No paid runs, no models. Report: `docs/reports/page-guard-20261224`.

### 2026-12-24 — Reader fault: a later sentence that narrows the work (Claude)

- "Download the films. Don't download anything else apart from the western and the comedy." downloaded all of them, and "Update the pages. Update only
  the glossary." updated all pages. The first is now kept, the second is a question. Fixed in `request_reader.py`, tests in `tests/test_request_limits.py`.
- Found by the third set of request pairs (120, unseen until then, now used). The fix has not been scored on unseen pairs. No paid runs by hand.

### 2026-12-24 — A write that says it worked but does not show is not repeated (Claude)

- Found by the spreadsheet workflow: in GLPI, a list that broke off hid a new record, and `ToolRunner` sent the write again, which made a real double.
- Now such a call is `disputed`: not sent again, in this run or a resumed one, unless the tool is `idempotent`. The agent asks. If the answer holds a buried
  "busy" error, it is still retried. Price: a tool that says "ok" and silently did nothing now leads to a question (2 of 28 development tool tasks; before, 0).
- To go on after a person has looked, start with a new journal; if the state shows the change by then, the old one works too.

### 2026-12-24 — Learning how unfamiliar tools behave (ten-phase plan, phase 6, Claude)

- Added `tool_learning.py`, `tests/test_tool_learning.py` and `evaluation/unfamiliar_tools`. On a disposable copy Solaceo predicts each call, compares, and learns what the tool's calls need and change; `for_agent` hands
  the rules to the joined agent, where every call still needs an approval.
- Nine kept-back real tools: 268 of 270 goals (first run, before a one-line fix: 270), the existing planner 207 of 270 with the same calls, told the rules 90 of 90. Longer jobs: 174 of 180, 110 of 180, 90 of 90. Drill: 27 of 27 finished after a kill.
- Small worlds, and each tool's connection is written by hand. The nine tools are now used. No paid runs, no models. Report: `docs/reports/tool-learning-20261224`.

### 2026-12-24 — A free offline model that only rephrases requests, off by default (ten-phase plan, phase 2, Claude)

- Added `request_rephraser.py`, a `rephrase=` option of the reader, and `scripts/request_model`. What the rules cannot read, a local model (Gemma 4 26B A4B, 10.5 GB, not in the
  repository) puts into a fixed form twice. Fixed checks compare the forms with the request, and any doubt is a question. Nothing uses it unless a caller asks.
- Fourth set of 120 request pairs, unseen, each setting run once: the reader alone kept or asked in 120 and handled 32 in full, not passed. With the model 120 and 73, passed.
  Round 3, before the reader fix: 119 and 70, one pair broken by the rule reader, not passed. Claude wrote all sets; all four are now used.
- No paid runs by hand. Report and limits: `docs/reports/request-rephraser-20261224`.

### 2026-12-24 — Transferring skills between the three tracks (ten-phase plan, phase 7, Claude)

- Added `cause_finding.py`, `tests/test_cause_finding.py` and `evaluation/skill_transfer`. Solaceo learns in one track how to find which of many changes broke something, saves that as a skill in the skill library with
  its conditions, and the planner uses it in another track.
- 123 kept-back tasks with real programs, two rounds, 16 trials each: transfer shown in four of six directions (into computer operation and research), not shown into software (5 of 43 without, 11 and 10 with).
  No task lost, no false "done".
- One kind of problem only, and the three skills are nearly the same idea. The 123 tasks are now used. No paid runs, no models. Report: `docs/reports/skill-transfer-20261224`.

### 2026-12-25 — Solaceo proposes fixes to its own code (ten-phase plan, phase 9, Claude)

- Added `fix_proposer.py`, `evaluation/self_fixes` and tests. From recorded failures it proposes missing words and changed conditions as diffs; it runs without rights, network or sight of the fresh cases.
- Two rounds, neither passed. Round 1: 21 fixes, 1 accepted alone. Round 2: 38 fixes, 36 accepted alone; together on 2,446 unseen requests 13 repaired and 3 harmed (p = 0.02, but more than 1 in 10 harmed). Nothing was
  adopted. Of 42 past bugs it repaired 1. All ALFRED requests are now used.
- `improvement_package.py` now rehearses the rollback before an adoption and has a `rollback` command; `candidate_path_policy.py` protects more files. No gate was loosened.
- No paid runs, no models. Report: `docs/reports/self-fixes-20261225`.

### 2026-12-25 — Solaceo's own fixes, round 3: passed by a rule that decides it (ten-phase plan, phase 9, Claude)

- New requests by other people (ReALFRED), rules frozen beforehand. 42 fixes proposed, 7 accepted alone; together on 3,296 unseen requests 67 repaired and 5 harmed (p < 0.001), so the test is passed.
- It would not be passed without the rule that sets aside records that want something the sentence leaves out (67 repaired, 17 harmed of 5,934). The gain is small: 32.8% to 34.9% right.
- A review found that two of the seven can misread a sentence. The other five (50 repaired, 2 harmed on the same, by then used, requests) were adopted on 26 December with Aiden's approval of `round-3-five.diff`,
  SHA-256 `1a99de4f...33b09`. Take back: `git revert` of the adoption commit.
- `fix_proposer.py` skips runs that cannot matter; the evaluator also refuses fixes that pass over a word that orders, counts, negates or limits. ReALFRED is used now. No paid runs, no models.

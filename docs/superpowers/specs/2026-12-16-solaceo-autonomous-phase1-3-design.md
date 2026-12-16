# Solaceo Autonomous — Phase 1 Integration, Phase 2 Capability Completion & Phase 3 Continuous Loop Design

**Date:** 2026-12-16  
**Repository:** `/Users/aiden/solaceo-autonomous` (branch `main`, base commit `8820477`, 5 commits ahead of `origin/main`)  
**Status:** Approved by owner (Option B selected for Phase 3 signed benchmark bootstrap)  

---

## 1. Intent & Why

Turn the validated uncommitted work in `/Users/aiden/solaceo-autonomous` (921 passing Python tests, 31 passing JARVIS bridge/policy Node tests, and today's `12/12` `evidence_held_back_v1` / `8/8` `hard_v2-dev` benchmark runs) into a clean, Modal-verified, committed baseline on `main` (Phase 1), finish the remaining user-facing and runtime capability gaps (Phase 2), and complete the end-to-end **Observe → Identify weaknesses → Research → Plan → Implement → Test → Evaluate → Learn → Request approval** continuous operating loop with cryptographic run provenance (Phase 3).

### Goals
1. **Phase 1 — Clean Integration & Modal Verification:**
   - Isolate and fix any test side effects that write into tracked source trees (specifically verifying why `pytest` wrote `src/solaceo_autonomous/planner_proposals/local-0470ffad17ad2d86.json`).
   - Run the full Modal test + coverage + scorecard gate (`bash scripts/run_on_modal.sh tests`, verifying `>= 85.0%` overall coverage and `>= 90.0%` per safety module in `scripts/check_coverage.py`).
   - Sync `docs/GENERAL_CAPABILITY_BENCHMARK.md`, `docs/ROADMAP.md`, `docs/HELP_AND_REASONING_CAPABILITIES.md`, and `POST_HANDOFF.md` with today's completed `hard_v2-dev` (`8/8`) and `evidence_*` (`5/5` dev-v2, `12/12` held-back) results.
   - Partition and commit the uncommitted working tree cleanly onto `main` in logical commits separating **protected infrastructure/evaluator/security changes** (for direct owner review), **eligible capability changes** (`specialist_team.py`, `workflow_planning.py`, `test_cycle_cli_edges.py`), **JARVIS bridge/HUD updates**, and **benchmark suites/results/docs**, so `HEAD` becomes a clean base commit for `improvement_package.py`.
2. **Phase 2 — Complete Remaining Capability Foundations:**
   - **Actual Spend Reconciliation (`durable_runtime.py` + `self_repair_agent.py`):** Reconcile declared step estimates with real provider usage (`claude_api_usage` delta) in `budget["spent_usd"]` and per-step trace metadata rather than leaving durable task `spent_usd` at `0.0`.
   - **Typed Task Cards & Resume-by-ID (`agent_brain.py` + `durable_runtime.py` + `assistant/`):** Expose full typed task card state (`goal`, `plan`, `current_step`, `next_action`, `assumptions`, `stop_conditions`, `budget`, `evidence`, `last_error`) in `brain_telemetry()` and render interactive **Typed Task Cards** in the JARVIS `MEMORY & TASKS` HUD with a **Resume** action (`POST /brain/tasks/resume`) for `interrupted` tasks.
   - **JARVIS Memory Controls (`memory_controls.py` + `assistant/`):** Expose exact-ID memory `inspect`, `correct` (via supersession), and `forget` over origin-checked bridge endpoints (`GET /brain/memory/inspect`, `POST /brain/memory/correct`, `POST /brain/memory/forget`) and interactive HUD controls in `ApprovalCard.tsx`, enforcing `_MANAGED` read-only protections (`skill/`, `package/`, `benchmark/`, `downstream/`, `brain-cycle/`).
   - **Unseen Evaluation Discipline:** Keep `evidence_held_back_v1` and `hard_v2_held_back_v1` isolated under `--evaluator-mode`, and author a fresh non-saturated unseen suite (`general_suite_reasoning_transfer_held_back_v2.json` or multi-seed generator check) before making any post-Phase-2 transfer claims.
3. **Phase 3 — Continuous Self-Improvement Operating Loop & Signed Provenance:**
   - **Trusted Signed Run Provenance (`run_provenance.py`):** Sign new benchmark reports (`general_benchmark.py`) and Modal validation reports (`solaceo_self_repair_runner.py` / `self_repair_agent.py`) with a local HMAC-SHA256 envelope (`provenance_signature` backed by `runtime_state/.provenance.key`, excluded from candidate archives and protected by `candidate_path_policy.py`), and verify it in `grounded_memory.py`, `skill_review.py`, and `agent_brain.py` (`require_signature` option, defaulting strict for automated loop skill/memory promotion while keeping legacy historical files readable as `unsigned_legacy`).
   - **Full Operating Loop (`improvement_loop.py` + `agent_brain.py` + `assistant/`):** Complete all 9 stages:
     - **Observe → Identify:** `_goal_from_benchmark_evidence()` selects from the newest **signed** development report (and resolves superseded suite versions cleanly so stale `evidence-dev` v1 does not shadow `evidence-dev-v2` when v2 is fixed/measured).
     - **Research → Plan → Implement → Test:** `self_repair_agent.py` + `durable_runtime.py` pull retrieved memories/skills and failure context, draft a bounded patch with local preflight, and validate in the network-blocked Modal container.
     - **Evaluate → Learn:** When a validated candidate changes eligible files and an optional dev evaluation comparison is run, record cycle episodes/failures in `grounded_memory.py`, run `skill_review.review_evidence_skill` / `distill_and_prune_skills` on integrity-checked dev pairs without auto-activating unverified skills, and surface skill-review eligibility inside the approval package evidence.
     - **Request Approval:** Stage exact-digest `improvement_packages/<id>.json`, broadcast via JARVIS WebSocket/HUD, and **stop cleanly** until the owner clicks **Approve & Apply** (using single-use `approvalTokens`) or runs `improvement_package.py apply --approve-sha256 ...`.

### Non-Goals & Anti-Goals
- **Non-Goal:** Autonomous auto-apply, auto-commit, auto-push, or auto-deploy without explicit owner SHA-256 confirmation.
- **Non-Goal:** Modifying Solaceo AI clinical/safety evaluation sets, sealed safety challenge sets, or `solaceo-bedrock-prototype` safety rules from within Autonomous self-repair.
- **Anti-Goal:** Letting candidate patches edit `candidate_path_policy.py`, `run_provenance.py`, `improvement_package.py`, `improvement_loop.py`, `approvalTokens.mjs`, or any evaluator/benchmark suite.
- **Anti-Goal:** Breaking any existing security boundary (`test/mcp-allowlist.test.mjs`, origin/host checks, loopback binding, symlink rejection, private-data guards).

---

## 2. Constraints & Existing Project State

- **Runtime & Tooling:**
  - Local Python tests run via `/Users/aiden/Downloads/solaceo-bedrock-prototype/.venv/bin/pytest` (or on Modal via `bash scripts/run_on_modal.sh tests`, where `modal` CLI at `/Users/aiden/.local/bin/modal` is authenticated to workspace `abhirana2402`).
  - `assistant/` uses Node ESM, TypeScript, Vite (`npm run build`), and `node --test` (`31/31` passing currently).
  - Coding model is pinned to `claude-haiku-5-5` with bounded budgets (`$4.50` SDK + `$0.50` brain_work, or `$5.00` standalone).
- **Existing Uncommitted Files (85 items in `git status --short`):**
  - **44 Protected (`candidate_path_policy.is_protected_candidate_path`):** `agent_brain.py`, `candidate_path_policy.py`, `durable_runtime.py`, `general_benchmark*.py`, `grounded_memory.py`, `improvement_loop.py`, `improvement_package.py`, `memory_controls.py`, `planner_provider.py`, `self_model.py`, `self_repair_agent.py`, `skill_review.py`, `POST_HANDOFF.md`, `docs/GENERAL_CAPABILITY_BENCHMARK.md`, and 29 protected test files.
  - **3 Eligible (`src/`, `tests/`):** `specialist_team.py`, `workflow_planning.py`, `tests/test_cycle_cli_edges.py`.
  - **38 Other (`assistant/`, `benchmarks/`, `docs/`):** JARVIS UI/bridge (`approvalTokens.mjs`, `ApprovalCard.tsx`, `server.mjs`, `brain.mjs`, `store.ts`, etc.), 5 benchmark suite JSONs + `manifest.json`, 15 benchmark result JSONs, and 4 docs (`ARCHITECTURE.md`, `AUTONOMOUS_SELF_IMPROVEMENT.md`, `ROADMAP.md`, `HELP_AND_REASONING_CAPABILITIES.md`).
  - **Accidental side-effect directory:** `src/solaceo_autonomous/planner_proposals/local-0470ffad17ad2d86.json` created during `pytest`.

---

## 3. Approaches Considered

1. **Approach A (Selected): Modal-First Clean Integration → Parallel Swarm for Phase 2/3 Gaps**
   - *Step 1:* Find and fix the test writing to `src/solaceo_autonomous/planner_proposals/`, run Modal validation (`bash scripts/run_on_modal.sh tests`), refresh docs with latest `12:07` benchmark results, and commit Phase 1 on `main` in clean reviewed commits (protected core, eligible capabilities, JARVIS bridge/HUD, benchmarks/docs).
   - *Step 2:* Run a coordinated multi-worker swarm with disjoint file ownership and dedicated reviewers to implement:
     1. `run_provenance.py` + `general_benchmark.py` / `grounded_memory.py` / `skill_review.py` signed-provenance verification;
     2. `durable_runtime.py` + `self_repair_agent.py` actual spend reconciliation + resume-safe state helpers;
     3. `agent_brain.py` + `improvement_loop.py` full 9-stage operating loop + rich typed task card telemetry + supersession-aware benchmark goal selection;
     4. `assistant/` bridge & HUD (`ApprovalCard.tsx`, `server.mjs`, `brain.mjs`, `store.ts`, `lib/bridge.ts`, `lib/brain.ts`) exposing typed task cards, resume-by-ID, memory `inspect`/`correct`/`forget`, and bounded `brain_loop` controls.
   - *Why selected:* Establishes a clean, verified Git `HEAD` before starting Phase 2/3, avoids duplicating work that already passed `921` tests, and keeps candidate-protected boundaries intact.

2. **Approach B (Rejected): Extract a separate patch from `8820477..working-tree` and apply via `improvement_package.py`.**
   - `improvement_package.py` explicitly rejects `44` of these files because they are protected boundary modules (`candidate_path_policy.py`, `agent_brain.py`, `improvement_package.py`, etc.). Protected infrastructure changes require direct owner-reviewed commits rather than self-repair auto-staging.

3. **Approach C (Rejected): Implement Phase 2/3 directly on top of the 85 uncommitted items.**
   - Keeps `HEAD` dirty (`8820477`), breaks `improvement_package` clean-tree guarantees, and mixes already-tested Phase 1 integration with new untested features.

---

## 4. Detailed Architecture & Component Design

### 4.1 Phase 1 — Integration, Leak Fix, & Modal Verification
- **Test Isolation Fix:** Identify which test invoked `research_planner.save_proposal` without monkeypatching `INBOX` (`src/solaceo_autonomous/planner_proposals/`), patch that test to use `tmp_path`, and remove the untracked `planner_proposals/` artifact. (Add `src/solaceo_autonomous/planner_proposals/` protection check or test assertion.)
- **Modal Validation:** Run `bash scripts/run_on_modal.sh tests` against the current Phase 1 candidate state and verify `check_coverage.py` passes (`>= 85%` overall, `>= 90%` per safety module) and `scorecard check` passes.
- **Docs Sync:** Update `docs/GENERAL_CAPABILITY_BENCHMARK.md`, `docs/ROADMAP.md`, `docs/HELP_AND_REASONING_CAPABILITIES.md`, and `POST_HANDOFF.md` to record today's `hard_v2-dev` (`8/8`), `evidence_dev_v2` (`5/5`), and `evidence_held_back_v1` (`12/12`) metrics accurately with exposure disclaimers.
- **Commit Partition on `main` (4 clean commits, no push):**
  1. `chore(benchmarks): register Tier-3 hard_v2 and evidence-synthesis suites with latest results` (`benchmarks/`, `POST_HANDOFF.md`, `docs/`)
  2. `feat(security): separate protected boundary policy, provenance gates, durable budget reservations, and evidence worlds` (protected `src/` + protected `tests/`)
  3. `feat(capabilities): add dynamic workflow replanning and specialist role contracts` (eligible `specialist_team.py`, `workflow_planning.py`, `test_cycle_cli_edges.py`)
  4. `feat(jarvis): enforce single-use approval tokens, exact origins, and telemetry updates` (`assistant/`)

### 4.2 Phase 2 — Runtime Spend Reconciliation, Typed Task Cards, & JARVIS Memory Controls
- **Actual Spend Reconciliation (`durable_runtime.py` + `self_repair_agent.py`):**
  - Support an optional reserved result key `"_durable_actual_cost_usd": float` returned by step handlers (stripped before storing into `context` or `idempotency_results`). `durable_runtime` adjusts `budget["spent_usd"]` by `actual_cost_usd - tool.estimated_cost_usd` (clamped `>= 0.0`, checking `max_cost_usd` on subsequent steps) and records both `estimated_cost_usd` and `actual_cost_usd` in `attempt_trace`.
  - In `self_repair_agent.prepare_validated_durable`, each LLM-calling step (`select_files`, `draft_and_validate_1`, `finalize_or_retry`) measures the `provider.budget_report()["spent_usd"]` delta for that step and returns `"_durable_actual_cost_usd": step_delta` so durable task JSON records exact Claude spend.
- **Typed Task Cards & Resume-by-ID (`durable_runtime.py` + `agent_brain.py` + `assistant/`):**
  - Keep `set(agent_brain.brain_telemetry()) == {"approvals", "tasks", "memory", "improvement_history"}` unchanged (preserving `tests/test_durable_and_memory.py` strict key assertions).
  - Extend `durable_runtime.list_tasks()` (additive keys on each row) to include per-task card fields: `assumptions`, `plan`, `current_step`, `next_action`, `stop_conditions`, `budget` (`steps_taken`, `max_steps`, `spent_usd`, `max_cost_usd`), `evidence`, `last_error`, `can_resume` (`status == "interrupted"` and `task_id` starts with `"brain-"`). Non-idempotent `attempt_reserved` crashes continue to fail safely for explicit reconciliation per `durable_runtime.py`.
  - Add an optional `pause_after_step` / `POST /brain/tasks/pause` cooperative stop setting (`stop_after_steps` / pause request flag on `brain-*` tasks) or `stop_after_steps` test/operator hook so long cycles can enter `interrupted` cleanly.
  - Add `resume_brain_task(task_id: str, *, provider_choice: str = "auto") -> dict[str, Any]` in `agent_brain.py` (refusing non-`brain-` or non-`interrupted` tasks) using `execute_one_cycle`'s full lifecycle wrapper: Ollama health check, API-key redaction, `prepare_validated_durable(..., task_id=task_id)` preserving `idempotency_results`, and `grounded_memory` episode/failure recording.
  - Add origin-checked `POST /brain/tasks/resume` in `assistant/bridge/server.mjs` calling `resumeBrainTask(REPO_ROOT, taskId)` in `assistant/bridge/brain.mjs` under the shared `activeWork` lock and `$0.50` cap (never exposed as an LLM MCP tool).
  - Upgrade the `RECENT TASKS` section in `assistant/src/ui/ApprovalCard.tsx` into collapsible **Typed Task Cards** showing goal, current step (`cursor/plan_length`), plan steps, budget (`$spent / $max`, `steps`), assumptions, stop conditions, evidence badges, **CANCEL**, and **RESUME** buttons.
- **User-Visible Memory Controls (`agent_brain.py` + `assistant/`):**
  - Add safe wrappers in `assistant/bridge/brain.mjs` invoking `solaceo_autonomous.memory_controls` (`inspectMemory`, `correctMemory`, `forgetMemory`) with strict ID/scope validation (`mem-[0-9a-f]{16}`, `research_public` | `research_internal`) and `syncBrainMemory` refresh after mutation.
  - Add origin-checked HTTP routes in `assistant/bridge/server.mjs`:
    - `GET /brain/memory/inspect?query=...&scope=...&include_stale=...`
    - `POST /brain/memory/correct` (`{ memory_id, scope, claim, provenance }`)
    - `POST /brain/memory/forget` (`{ memory_id, scope }`)
  - None of these mutating memory endpoints are exposed to the LLM as MCP tools; they are owner-only HUD actions in `ApprovalCard.tsx` (`GROUNDED MEMORY` inspector with search filter, provenance/scope/status chips, inline **Correct** form, and **Forget** button for non-`_MANAGED` records).

### 4.3 Phase 3 — Signed Run Provenance & Complete Continuous Operating Loop
- **Trusted Signed Run Provenance (`src/solaceo_autonomous/run_provenance.py`):**
  - Add `candidate_path_policy.py` protection for `run_provenance.py` and `test_run_provenance.py`, and exclude `runtime_state/.provenance.key` from candidate snapshots (`self_repair_agent.py` & `improvement_package.py`).
  - Provide `sign_payload(payload: dict[str, Any], *, key_path: Path = DEFAULT_KEY_PATH) -> dict[str, Any]` and `verify_payload(payload: dict[str, Any], *, key_path: Path = DEFAULT_KEY_PATH) -> str` returning `"verified"` | `"unsigned_legacy"` | `"invalid"` using HMAC-SHA256 over canonical JSON (`sort_keys=True`, `separators=(",", ":")`, excluding `provenance_signature`), with `0o600` key creation and symlink refusal.
  - **Benchmark report signing granularity:** `general_benchmark.py` signs **both** each individual `reports[key]` dict (so `grounded_memory._validate_development_report`, `skill_review.py`, and `_goal_from_benchmark_evidence` verify `reports[key]` directly) and the outer output bundle. Existing unsigned files remain `"unsigned_legacy"` rather than being retroactively signed.
  - **Modal validation signing (host-side, zero Modal secrets):** Preserve `solaceo_self_repair_runner.py`'s `block_network=True` and zero-Modal-secrets model. After `validate_on_modal` verifies `archive_sha256`, `patch_sha256`, and `base_sha256`, host-side `_validation_record` signs the validation metadata with `provenance_signature`. Update `improvement_package.schema.json` (`validation.properties.provenance_signature`) and `improvement_package.py` (`VALIDATION_FIELDS`) as an optional field so historical packages remain readable while newly staged packages carry verifiable host provenance.
  - Add `require_signature: bool = False` (default `True` inside automated `improvement_loop.py` and `skill_review.py --require-signed`) to `grounded_memory._validate_development_report` and `agent_brain._goal_from_benchmark_evidence`.
- **Complete 9-Stage Operating Loop (`improvement_loop.py` + `agent_brain.py` + `assistant/`):**
  - Update `_goal_from_benchmark_evidence` in `agent_brain.py` so newer suite versions (`*-dev-v2`) supersede stale earlier suites (`*-dev`) and resolved failures no longer hijack goal selection; allow `improvement_loop.py` to consult `_goal_from_benchmark_evidence(require_signature=True)` even before a first package exists (falling back to `program_level_priority` if no signed dev report exists yet).
  - Extend `improvement_loop.run_loop(...)` to run:
    1. **Observe & Identify:** Read signed dev benchmark telemetry + memory conflicts/skills via `agent_brain.build_decision` + `brain_telemetry()`.
    2. **Research:** Retrieve relevant `grounded_memory` facts/failures/skills for the target goal and include a bounded summary in candidate rationale/context.
    3. **Plan → Implement → Test:** Run `agent_brain.execute_one_cycle` (`prepare_validated_durable` with local patch preflight + Modal isolated `compileall`/`pytest`).
    4. **Evaluate & Learn:** On cycle completion, record structured episode/failure memory (`provenance=runtime_state/tasks/<task_id>.json`). If `--evaluate-dev` is enabled via CLI (never from JARVIS chat), run **deterministic** `general_benchmark.py --run-baselines` only inside the network-blocked Modal validator (`solaceo_self_repair_runner.py`) without touching `held_back` payloads. Run `skill_review.review_evidence_skill(..., activate=False)` (read-only eligibility check on paired signed dev reports) and surface eligibility in the loop summary / HUD without mutating `memory.jsonl` automatically.
    5. **Request Approval:** Stop immediately whenever `awaiting_owner_approval` is reached and return the exact package ID, patch SHA-256, evidence, risks, and rollback plan; expose `brain_loop` (sharing the single `brainWorkUsed` slot and `activeWork` lock with `brain_work`, `$0.50` max cap, `--evaluate-dev` blocked) in `assistant/bridge/brain.mjs` (both Claude and Ollama modes) plus `GET /brain/loop/status` / HUD status in `ApprovalCard.tsx`.

---

## 5. Calls Made & Open Question for Owner

- **Calls Made (Builder-Check Resolutions):**
  1. **Phase 1 Commit Strategy:** Partition existing uncommitted work into 4 logical commits on `main` (benchmarks/docs, protected security/policy/runtime, eligible capabilities, JARVIS bridge/HUD) after Modal passes; do not push remotely.
  2. **Modal Provenance Signing:** Sign host-side after verifying `archive_sha256`/`patch_sha256`/`base_sha256` rather than provisioning a Modal Secret, preserving the zero-secrets remote worker model; allow `provenance_signature` as an optional field on `package["validation"]`.
  3. **`--evaluate-dev` Isolation:** Never execute unapproved candidate code on the host; any candidate dev evaluation in `improvement_loop` runs deterministic baselines inside Modal only, never from JARVIS chat.
  4. **Report Signing & Telemetry Schema Compatibility:** Sign both per-report `reports[key]` dicts and outer bundles; preserve the exact top-level `brain_telemetry()` keys (`approvals`, `tasks`, `memory`, `improvement_history`) and keep `skill_review` inside `improvement_loop` read-only (`activate=False`) so `memory.jsonl` skills are never auto-activated silently.
  5. **`brain_loop` Budget Slot & Task Resume:** `brain_loop` shares `brainWorkUsed` and `activeWork` with `brain_work` (`$0.50` cap per query); `resume_brain_task` wraps `prepare_validated_durable` with full `execute_one_cycle` lifecycle guarantees.
- **Owner Decision (Phase 3 Bootstrap — Option B Approved):**
  - Historical 27 JSON files in `benchmarks/results/` stay untouched as `unsigned_legacy` (never retroactively signed). After Phase 1 commits and Phase 3 provenance signing lands, execute one fresh signed `claude-haiku-5-5` development run (`evidence_dev_v2` and `hard_v2_dev`, ~$0.02–$0.04 spend) so `improvement_loop` and `skill_review` start immediately with live signed model evidence.
- **What's left to the builder:** Exact CSS class layout inside `assistant/src/index.css` matching the existing HUD aesthetic, and authoring a fresh unseen reasoning/transfer holdout suite (`held_back`, evaluated only via `--evaluator-mode` after Phase 2/3 code freezes).

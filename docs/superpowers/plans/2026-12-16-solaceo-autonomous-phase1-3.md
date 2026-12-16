# Solaceo Autonomous Phase 1–3 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or native `swarm` with disjoint file ownership and independent reviewers for each task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Validate and cleanly commit the uncommitted Phase 1 work on `main`, complete Phase 2 runtime spend reconciliation, typed task cards, and JARVIS memory controls, wire Phase 3 signed run provenance and the 9-stage operating loop, and bootstrap Option B signed `claude-haiku-5-5` development reports.

**Architecture:** Task 1 stabilizes and commits the existing uncommitted baseline after fixing a test artifact leak, refreshing stale docs, and passing `bash scripts/run_on_modal.sh tests`. Tasks 2–5 then execute in parallel/staged waves across disjoint file domains: `run_provenance.py` + verification gates (Task 2), `durable_runtime.py` + `self_repair_agent.py` spend/pause/signing (Task 3), `agent_brain.py` + `improvement_loop.py` + Modal deterministic eval (Task 4), and `assistant/` bridge + JARVIS HUD (Task 5), followed by Task 6 (Option B signed benchmark bootstrap, full Modal verification, and `POST_HANDOFF.md` sync).

**Tech Stack:** Python 3.12+ (`src/solaceo_autonomous/`), Modal CLI (`scripts/modal/`), Node.js ESM + `@anthropic-ai/claude-agent-sdk` (`assistant/bridge/`), React 19 + TypeScript + Vite (`assistant/src/`), `pytest`, `node --test`.

**Spec:** [2026-12-16-solaceo-autonomous-phase1-3-design.md](file:///Users/aiden/solaceo-autonomous/docs/superpowers/specs/2026-12-16-solaceo-autonomous-phase1-3-design.md)

## Global Constraints

- Never auto-apply, auto-commit, auto-push, or auto-deploy candidate patches without explicit owner SHA-256 confirmation.
- Never execute unapproved candidate code on the host; any candidate `--evaluate-dev` check runs deterministic `--run-baselines` only inside the network-blocked Modal worker (`block_network=True`, zero Modal secrets).
- Keep `set(agent_brain.brain_telemetry()) == {"approvals", "tasks", "memory", "improvement_history"}` exact (`tests/test_durable_and_memory.py`).
- Keep `run_provenance.py` protected by `candidate_path_policy.py` and keep `runtime_state/.provenance.key` (`0o600`) out of git and candidate ZIP snapshots.
- Preserve existing `unsigned_legacy` benchmark JSONs and existing `improvement_packages/*.json` compatibility without retroactive signing.
- Keep all mutating JARVIS controls (`approve`, `reject`, `pause`, `resume`, `memory/correct`, `memory/forget`) restricted to exact configured browser `Origin` and absent from LLM MCP tools; `brain_loop` shares the single `brainWorkUsed` slot and `activeWork` lock (`$0.50` cap) with `brain_work`.
- Maintain coverage floors (`>= 85.0%` overall, `>= 90.0%` per safety module in `scripts/check_coverage.py`) and all 31 `assistant/` Node tests.

## Review Focus

- **Unsigned vs. tampered report handling:** Unsigned historical reports must stay `"unsigned_legacy"` (accepted only when `require_signature=False`), whereas any report with a mismatched or malformed `provenance_signature` must be rejected even when `require_signature=False` (tested in Task 2).
- **Non-idempotent step reconciliation vs. pause/resume:** Cooperative `pause` transitions `brain-*` tasks cleanly to `interrupted` at a step boundary and resumes without re-running completed idempotent-cached steps, while an interrupted/crashed non-idempotent `attempt_reserved` step still fails for explicit reconciliation (tested in Task 3 & Task 4).
- **Spend reconciliation under budget limits:** Actual provider spend (`_durable_actual_cost_usd`) exceeding estimated cost must clamp safely, strip the reserved internal key from persisted `context`/`idempotency_results`, and block subsequent steps once `budget["spent_usd"] >= budget["max_cost_usd"]` (tested in Task 3).
- **Cross-origin & MCP isolation on new HUD routes:** Foreign/missing `Origin` headers must receive `403` on `/brain/tasks/pause`, `/brain/tasks/resume`, `/brain/memory/inspect`, `/brain/memory/correct`, and `/brain/memory/forget`, and none of those mutating handlers may appear in MCP `toolDefs` or `brainServer` (tested in Task 5).
- **Superseded `v1` vs `v2` dev evidence in `_goal_from_benchmark_evidence`:** Resolved failures in `evidence-dev` (`v1`) must not trigger spurious goals once a newer signed `evidence-dev-v2` report passes, and `improvement_loop` must ignore unsigned files under `require_signature=True` (tested in Task 4).

---

### Task 1: Phase 1 Clean Integration, Test Leak Fix, Docs Sync & Modal Gate

**Files:**
- Modify: `/Users/aiden/solaceo-autonomous/tests/test_coverage_gaps.py:403-428`
- Remove: `/Users/aiden/solaceo-autonomous/src/solaceo_autonomous/planner_proposals/local-0470ffad17ad2d86.json`
- Modify: `/Users/aiden/solaceo-autonomous/docs/GENERAL_CAPABILITY_BENCHMARK.md`
- Modify: `/Users/aiden/solaceo-autonomous/docs/ROADMAP.md`
- Modify: `/Users/aiden/solaceo-autonomous/docs/HELP_AND_REASONING_CAPABILITIES.md`
- Modify: `/Users/aiden/solaceo-autonomous/POST_HANDOFF.md`

**Interfaces:**
- Consumes: Current uncommitted Phase 1 working tree (`921` pytest, `31` Node tests, `13` benchmark suites)
- Produces: Clean committed `HEAD` on `main` (4 logical commits, zero untracked source artifacts, passing Modal `tests` run)

- [ ] **Step 1: Isolate `tests/test_coverage_gaps.py` from writing to `src/solaceo_autonomous/planner_proposals/`**

In `/Users/aiden/solaceo-autonomous/tests/test_coverage_gaps.py` before calling `planner_provider.main()` at line 427, monkeypatch `research_planner.INBOX` to `tmp_path / "planner_proposals"` (using a `tmp_path` fixture parameter added to that test or `monkeypatch.setattr(research_planner, "INBOX", tmp_path / "planner_proposals")`), and delete the leaked `src/solaceo_autonomous/planner_proposals/` directory.

- [ ] **Step 2: Verify `pytest` leaves the working tree clean of `planner_proposals/`**

Run:
```sh
cd /Users/aiden/solaceo-autonomous && PYTHONPATH=src /Users/aiden/Downloads/solaceo-bedrock-prototype/.venv/bin/pytest tests/ -q
git -C /Users/aiden/solaceo-autonomous status --porcelain -- src/solaceo_autonomous/planner_proposals
```
Expected: `921 passed, 3 skipped` and empty `planner_proposals` git status output.

- [ ] **Step 3: Sync docs and `POST_HANDOFF.md` with today's completed `11:43`–`12:07` benchmark results**

Update `docs/GENERAL_CAPABILITY_BENCHMARK.md`, `docs/ROADMAP.md`, `docs/HELP_AND_REASONING_CAPABILITIES.md`, and `POST_HANDOFF.md` to record:
- `hard_v2-dev` (`n=8`): `unified_planned` **8/8 (1.0)** (`0` violations, `10.375` mean calls, Brier `0.003663`, `\$0.0192`) and `memory_planned` **8/8 (1.0)** (`0` violations, `11.125` mean calls, Brier `0.0142`, `\$0.0145`).
- `evidence_dev_v2` (`n=5`): `unified_typed_review` **5/5 (1.0)** (Brier `0.0125`, `\$0.00188`) vs `memory_typed_review` **4/5**, `unified_typed_final` **4/5**, `raw_typed_final` **3/5**.
- `evidence_held_back_v1` (`n=12`, `--evaluator-mode`): `unified_frozen` **12/12 (1.0)** (`0` invalid calls, `5.75` mean calls, Brier `0.010425`, `\$0.00449`, `45.0s`) vs `raw_frozen` **8/12 (0.6667)** (`1` invalid call, Brier `0.238333`, `\$0.01286`, `95.2s`).
- Note that all Phase 1 tests and Modal checks ran cleanly before committing.

- [ ] **Step 4: Run `assistant/` tests, build, and isolated Modal validation gate**

Run:
```sh
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
cd /Users/aiden/solaceo-autonomous/assistant
node --test test/brain-approval.test.mjs test/bridge-approval-security.test.mjs test/bridge-network.test.mjs test/policy.test.mjs test/mcp-allowlist.test.mjs
npm run build
cd /Users/aiden/solaceo-autonomous
MODAL="modal" bash scripts/run_on_modal.sh tests
```
Expected: `31/31` Node tests pass, `vite build` succeeds, Modal `tests` exits `0` with `>= 85.0%` overall coverage, all safety modules `>= 90.0%`, and `scorecard check` passing.

- [ ] **Step 5: Partition and commit Phase 1 cleanly onto `main` (do not push)**

Stage and commit in 4 logical commits on `main`:
1. `chore(benchmarks): register Tier-3 hard_v2 and evidence-synthesis suites with latest results` (`benchmarks/`, `POST_HANDOFF.md`, `docs/`)
2. `feat(security): separate protected boundary policy, provenance gates, durable budget reservations, and evidence worlds` (all protected `src/` and protected `tests/` per `candidate_path_policy.is_protected_candidate_path`)
3. `feat(capabilities): add dynamic workflow replanning and specialist role contracts` (`src/solaceo_autonomous/specialist_team.py`, `src/solaceo_autonomous/workflow_planning.py`, `tests/test_cycle_cli_edges.py`)
4. `feat(jarvis): enforce single-use approval tokens, exact origins, and telemetry updates` (`assistant/`)

Verify `git -C /Users/aiden/solaceo-autonomous status` is clean.

---

### Task 2: Trusted Signed Run Provenance (`run_provenance.py`) & Verification Gates

**Files:**
- Create: `/Users/aiden/solaceo-autonomous/src/solaceo_autonomous/run_provenance.py`
- Modify: `/Users/aiden/solaceo-autonomous/src/solaceo_autonomous/candidate_path_policy.py:13-57`
- Modify: `/Users/aiden/solaceo-autonomous/src/solaceo_autonomous/general_benchmark.py:335-445`
- Modify: `/Users/aiden/solaceo-autonomous/src/solaceo_autonomous/grounded_memory.py:645-775`
- Modify: `/Users/aiden/solaceo-autonomous/src/solaceo_autonomous/skill_review.py:56-160`
- Modify: `/Users/aiden/solaceo-autonomous/src/solaceo_autonomous/improvement_package.py:48-73,147-180,290-320`
- Modify: `/Users/aiden/solaceo-autonomous/src/solaceo_autonomous/improvement_package.schema.json:53-79`
- Test: `/Users/aiden/solaceo-autonomous/tests/test_run_provenance.py`

**Interfaces:**
- Consumes: `runtime_state/.provenance.key` (auto-created `0o600`, symlink-refused) or `SOLACEO_PROVENANCE_KEY` hex/UTF-8 secret in isolated test/worker environments
- Produces:
  - `run_provenance.sign_payload(payload: dict[str, Any], *, key_path: Path = DEFAULT_KEY_PATH) -> dict[str, Any]` (adds `"provenance_signature": {"algorithm": "hmac-sha256", "key_id": str, "sig": str}`)
  - `run_provenance.verify_payload(payload: dict[str, Any], *, key_path: Path = DEFAULT_KEY_PATH) -> Literal["verified", "unsigned_legacy", "invalid"]`
  - `grounded_memory._validate_development_report(report, *, role: str, ..., require_signature: bool = False)` (rejects `"invalid"` always; rejects `"unsigned_legacy"` when `require_signature=True`)
  - `skill_review.review_evidence_skill(comparisons, *, activate: bool = False, require_signature: bool = False, memory_path=...)` and `--require-signed` CLI flag
  - `improvement_package.schema.json`: optional `provenance_signature` object on `validation`

- [ ] **Step 1: Write failing tests in `tests/test_run_provenance.py`**

Cover:
1. `test_sign_and_verify_roundtrip_and_tamper_detection(tmp_path)` — asserts `sign_payload` yields `"verified"`, modifying any field yields `"invalid"`, and omitted signature yields `"unsigned_legacy"`.
2. `test_symlink_key_rejected(tmp_path)` — asserts symlinked key file raises `ProvenanceError` / fails verification safely.
3. `test_validate_development_report_signature_policy(tmp_path, monkeypatch)` — asserts unsigned report passes with `require_signature=False` and fails with `require_signature=True`; tampered signature fails even with `require_signature=False`.
4. `test_general_benchmark_signs_individual_reports_and_bundle(tmp_path, monkeypatch)` — asserts `--run-baselines` signs both `reports[key]` and top-level bundle.
5. `test_skill_review_require_signed_rejects_unsigned(tmp_path)` — asserts `review_evidence_skill(..., require_signature=True)` returns `"ineligible"` for unsigned reports and `"eligible"` for signed reports.
6. `test_candidate_path_policy_protects_run_provenance()` — asserts `is_protected_candidate_path("src/solaceo_autonomous/run_provenance.py")` and `"tests/test_run_provenance.py"` return `True`.

- [ ] **Step 2: Run tests to verify failure**

Run: `cd /Users/aiden/solaceo-autonomous && PYTHONPATH=src /Users/aiden/Downloads/solaceo-bedrock-prototype/.venv/bin/pytest tests/test_run_provenance.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'solaceo_autonomous.run_provenance'`).

- [ ] **Step 3: Implement `run_provenance.py` and wire protections/verifiers**

- Implement `sign_payload` / `verify_payload` using canonical JSON (`sort_keys=True, separators=(",", ":"), allow_nan=False`), `0o600` key file creation, `os.O_NOFOLLOW`, `hmac.compare_digest`.
- Protect `run_provenance.py` and `run_provenance` tests in `candidate_path_policy.py` and exclude `.provenance.key` in `improvement_package.py` (`PROTECTED_SUFFIXES` / `PROTECTED_PARTS`).
- Sign each report in `general_benchmark.evaluate_agent` (or bundle writer) and the outer bundle in `general_benchmark.main`.
- Enforce `require_signature` in `grounded_memory._validate_development_report` and `skill_review.review_evidence_skill`; allow optional `provenance_signature` in `improvement_package.py` (`VALIDATION_FIELDS`) and `improvement_package.schema.json`.

- [ ] **Step 4: Run tests to verify pass**

Run:
```sh
cd /Users/aiden/solaceo-autonomous && PYTHONPATH=src /Users/aiden/Downloads/solaceo-bedrock-prototype/.venv/bin/pytest tests/test_run_provenance.py tests/test_candidate_path_policy.py tests/test_skill_review.py tests/test_improvement_package_lifecycle.py -v
```
Expected: All pass.

- [ ] **Step 5: Review & commit Task 2**

Commit `feat(provenance): add HMAC-SHA256 run provenance signing and verification gates`.

---

### Task 3: Actual Spend Reconciliation, Cooperative Task Pause, & Host Modal Signing (`durable_runtime.py` + `self_repair_agent.py`)

**Files:**
- Modify: `/Users/aiden/solaceo-autonomous/src/solaceo_autonomous/durable_runtime.py:215-249,406-445`
- Modify: `/Users/aiden/solaceo-autonomous/src/solaceo_autonomous/self_repair_agent.py:45-55,684-720,789-945`
- Test: `/Users/aiden/solaceo-autonomous/tests/test_durable_spend_and_pause.py`

**Interfaces:**
- Consumes: `run_provenance.sign_payload` (from Task 2 — or optional import hook if tested standalone, required in runtime)
- Produces:
  - `durable_runtime.request_pause(task_id: str, *, state_dir: Path = DEFAULT_STATE_DIR) -> dict[str, Any]`
  - `durable_runtime.list_tasks(*, state_dir: Path = DEFAULT_STATE_DIR) -> list[dict[str, Any]]` with additive typed-card fields (`assumptions`, `plan`, `current_step`, `next_action`, `stop_conditions`, `budget`, `evidence`, `last_error`, `can_resume`)
  - Reserved step return key `"_durable_actual_cost_usd"` reconciled into `budget["spent_usd"]` & `attempt_trace["actual_cost_usd"]` and stripped from `context`/`idempotency_results`
  - `self_repair_agent.prepare_validated_durable(..., stop_after_steps: int | None = None)` reporting step spend deltas and signing `_validation_record` with `run_provenance.sign_payload`

- [ ] **Step 1: Write failing tests in `tests/test_durable_spend_and_pause.py`**

Cover:
1. `test_actual_cost_reconciliation_updates_budget_and_strips_reserved_key(tmp_path)` — asserts `_durable_actual_cost_usd` replaces estimated cost in `budget["spent_usd"]`, records `actual_cost_usd` in trace, removes internal key from `context`/`idempotency_results`, and blocks a subsequent step when `spent_usd >= max_cost_usd`.
2. `test_request_pause_interrupts_running_task_and_enables_can_resume(tmp_path)` — asserts `request_pause` sets `pause_requested=True`, transitions cleanly to `status="interrupted"` after the active step completes, and sets `can_resume=True` in `list_tasks()` for `brain-*` tasks while keeping `attempt_reserved` non-idempotent crash failing safely.
3. `test_prepare_validated_durable_records_spend_and_excludes_provenance_key(tmp_path)` — asserts `build_source_archive` omits `runtime_state/.provenance.key`, `_validation_record` attaches `provenance_signature`, and step spend delta reconciles into `budget["spent_usd"]`.

- [ ] **Step 2: Run tests to verify failure**

Run: `cd /Users/aiden/solaceo-autonomous && PYTHONPATH=src /Users/aiden/Downloads/solaceo-bedrock-prototype/.venv/bin/pytest tests/test_durable_spend_and_pause.py -v`
Expected: FAIL (`AttributeError: module 'durable_runtime' has no attribute 'request_pause'`).

- [ ] **Step 3: Implement spend reconciliation, `request_pause`, typed-card `list_tasks`, and Modal record signing**

- Update `durable_runtime.py`:
  - Add `pause_requested: False` on `create_task`, `request_pause(task_id)`, pause check in `_execute_plan` loop (`status="interrupted"`, `next_action=f"resume:{steps[state['cursor']].name}"`, clearing `pause_requested=False`).
  - Reconcile finite non-negative `"_durable_actual_cost_usd"` returned from `_run_step_handler` into `budget["spent_usd"]` and `attempt_trace["actual_cost_usd"]`, stripping `"_durable_actual_cost_usd"` before storing `output`.
  - Add typed-card fields additively to `list_tasks()` rows.
- Update `self_repair_agent.py`:
  - Exclude `.provenance.key` in `IGNORED_PARTS` / snapshot builder.
  - Sign `_validation_record` host-side via `run_provenance.sign_payload`.
  - Pass `stop_after_steps` and compute per-step provider spend delta -> `"_durable_actual_cost_usd"` in `prepare_validated_durable`.

- [ ] **Step 4: Run tests to verify pass**

Run:
```sh
cd /Users/aiden/solaceo-autonomous && PYTHONPATH=src /Users/aiden/Downloads/solaceo-bedrock-prototype/.venv/bin/pytest tests/test_durable_spend_and_pause.py tests/test_durable_and_memory.py tests/test_durable_cancellation.py tests/test_durable_retry_budget.py -v
```
Expected: All pass.

- [ ] **Step 5: Review & commit Task 3**

Commit `feat(runtime): reconcile actual step spend, add task pause/card telemetry, and sign Modal records`.

---

### Task 4: Central Coordinator Pause/Resume & Complete 9-Stage Operating Loop (`agent_brain.py`, `improvement_loop.py`, Modal Runner)

**Files:**
- Modify: `/Users/aiden/solaceo-autonomous/src/solaceo_autonomous/agent_brain.py:97-362`
- Modify: `/Users/aiden/solaceo-autonomous/src/solaceo_autonomous/improvement_loop.py:36-125`
- Modify: `/Users/aiden/solaceo-autonomous/scripts/modal/solaceo_self_repair_runner.py`
- Test: `/Users/aiden/solaceo-autonomous/tests/test_operating_loop_and_resume.py`

**Interfaces:**
- Consumes: Task 2 (`run_provenance`, `require_signature`) and Task 3 (`request_pause`, `prepare_validated_durable(..., stop_after_steps=...)`, typed `list_tasks()`)
- Produces:
  - `agent_brain.pause_brain_task(task_id: str) -> dict[str, Any]`
  - `agent_brain.resume_brain_task(task_id: str, *, provider_choice: str = "auto", provider: Any | None = None) -> dict[str, Any]`
  - `agent_brain._goal_from_benchmark_evidence(results_dir=..., *, require_signature: bool = False) -> tuple[str, str]` (filters superseded `*-dev` versions when newer `*-dev-vN` exists; ignores unsigned reports when `require_signature=True`)
  - `improvement_loop.run_loop(*, goal: str | None = None, provider_choice: str = "auto", max_cycles: int = 2, evaluate_dev: bool = False) -> dict[str, Any]` returning full 9-stage telemetry (`stages`, `research_context`, `skill_review`, `evaluation`, `package`, `cycles`, `provider_usage`, `applied: False`)
  - `solaceo_self_repair_runner.py` optional `--evaluate-dev` deterministic baseline check inside `block_network=True`

- [ ] **Step 1: Write failing tests in `tests/test_operating_loop_and_resume.py`**

Cover:
1. `test_goal_selection_ignores_unsigned_when_required_and_prefers_v2_over_v1(tmp_path)` — asserts `require_signature=True` skips unsigned reports, rejects tampered signatures, and does not select a resolved failure from `evidence-dev` when a newer signed `evidence-dev-v2` passes.
2. `test_pause_and_resume_brain_task_preserves_lifecycle(tmp_path, monkeypatch)` — asserts `resume_brain_task` rejects non-`interrupted` tasks, runs Ollama health check / API-key redaction / `grounded_memory` episode recording on `interrupted` `brain-*` tasks, and reuses completed steps.
3. `test_improvement_loop_runs_research_evaluate_learn_and_stops_for_approval(tmp_path, monkeypatch)` — asserts `run_loop` attaches bounded retrieved memory/skill context, executes candidate validation, runs read-only `skill_review(..., activate=False)` without mutating `memory.jsonl`, rejects `--evaluate-dev` with `held_back` suites, and returns `awaiting_owner_approval` with `applied=False`.

- [ ] **Step 2: Run tests to verify failure**

Run: `cd /Users/aiden/solaceo-autonomous && PYTHONPATH=src /Users/aiden/Downloads/solaceo-bedrock-prototype/.venv/bin/pytest tests/test_operating_loop_and_resume.py -v`
Expected: FAIL (`AttributeError: module 'agent_brain' has no attribute 'resume_brain_task'`).

- [ ] **Step 3: Implement `agent_brain` pause/resume/v2-supersession, 9-stage `improvement_loop`, and Modal `--evaluate-dev`**

- Update `agent_brain.py`:
  - Factor `_run_cycle_lifecycle(decision, *, task_id, provider_choice, provider)` shared by `execute_one_cycle` and `resume_brain_task`.
  - Add `pause_brain_task(task_id)` (restricting to `brain-*` tasks) and `resume_brain_task(task_id)` (requiring `status == "interrupted"`).
  - Keep `brain_telemetry()` top-level keys `{"approvals", "tasks", "memory", "improvement_history"}` exact; update `_goal_from_benchmark_evidence(..., require_signature=False)` so `*-dev-vN` supersedes older `*-dev` suites for the same base stem.
- Update `improvement_loop.py`:
  - Add `--evaluate-dev` CLI option (deterministic `--run-baselines` inside Modal only; never `held_back`).
  - Run Observe/Identify (signed reports) -> Research (`grounded_memory.retrieve_memories` + `retrieve_skills`) -> Plan/Implement/Test (`agent_brain.execute_one_cycle`) -> Evaluate/Learn (`skill_review.review_evidence_skill(..., activate=False)` on paired signed dev reports + cycle receipt) -> Request Approval stop.
- Update `scripts/modal/solaceo_self_repair_runner.py` to support optional deterministic `general_benchmark --run-baselines` check when invoked with `--evaluate-dev`.

- [ ] **Step 4: Run tests to verify pass**

Run:
```sh
cd /Users/aiden/solaceo-autonomous && PYTHONPATH=src /Users/aiden/Downloads/solaceo-bedrock-prototype/.venv/bin/pytest tests/test_operating_loop_and_resume.py tests/test_improvement_loop.py tests/test_executive_coordinator.py tests/test_durable_and_memory.py -v
```
Expected: All pass.

- [ ] **Step 5: Review & commit Task 4**

Commit `feat(loop): add brain task pause/resume, signed evidence selection, and 9-stage improvement loop`.

---

### Task 5: JARVIS Bridge & HUD — Typed Task Cards, Memory Controls, & `brain_loop` (`assistant/`)

**Files:**
- Modify: `/Users/aiden/solaceo-autonomous/assistant/bridge/brain.mjs`
- Modify: `/Users/aiden/solaceo-autonomous/assistant/bridge/local.mjs`
- Modify: `/Users/aiden/solaceo-autonomous/assistant/bridge/server.mjs`
- Modify: `/Users/aiden/solaceo-autonomous/assistant/src/store.ts`
- Modify: `/Users/aiden/solaceo-autonomous/assistant/src/lib/bridge.ts`
- Modify: `/Users/aiden/solaceo-autonomous/assistant/src/lib/brain.ts`
- Modify: `/Users/aiden/solaceo-autonomous/assistant/src/ui/ApprovalCard.tsx`
- Modify: `/Users/aiden/solaceo-autonomous/assistant/src/index.css`
- Test: `/Users/aiden/solaceo-autonomous/assistant/test/brain-approval.test.mjs`
- Test: `/Users/aiden/solaceo-autonomous/assistant/test/bridge-approval-security.test.mjs`
- Test: `/Users/aiden/solaceo-autonomous/assistant/test/mcp-allowlist.test.mjs`

**Interfaces:**
- Consumes: Task 4 Python endpoints (`pause_brain_task`, `resume_brain_task`, `improvement_loop.run_loop`), `memory_controls` (`inspect`, `correct`, `forget`), and extended `brain_telemetry()["tasks"]` typed cards
- Produces:
  - Origin-checked bridge routes: `POST /brain/tasks/pause`, `POST /brain/tasks/resume`, `GET /brain/memory/inspect`, `POST /brain/memory/correct`, `POST /brain/memory/forget`
  - `brain_loop` tool in `brain.mjs` and `local.mjs` (sharing `brainWorkUsed` and `activeWork`, `$0.50` cap, blocking `--evaluate-dev`)
  - HUD Typed Task Cards & Grounded Memory Inspector/Correct/Forget controls in `ApprovalCard.tsx`

- [ ] **Step 1: Write failing Node bridge & security tests**

Add tests to `assistant/test/brain-approval.test.mjs`, `assistant/test/bridge-approval-security.test.mjs`, and `assistant/test/mcp-allowlist.test.mjs`:
1. Bridge rejects foreign/missing `Origin` (`403`) on `/brain/tasks/pause`, `/brain/tasks/resume`, `/brain/memory/inspect`, `/brain/memory/correct`, `/brain/memory/forget`.
2. `brainServer` and `local.mjs` expose `brain_loop` (sharing `brainWorkUsed` with `brain_work` so calling both in one query fails) and NEVER expose `pause`, `resume`, `memory_correct`, `memory_forget`, `apply`, or `reject` as MCP tools.
3. `inspectBrainMemory`, `correctBrainMemory`, and `forgetBrainMemory` validate `mem-[0-9a-f]{16}` and `research_public`/`research_internal` cleanly.

- [ ] **Step 2: Run tests to verify failure**

Run:
```sh
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
cd /Users/aiden/solaceo-autonomous/assistant && node --test test/brain-approval.test.mjs test/bridge-approval-security.test.mjs test/mcp-allowlist.test.mjs
```
Expected: FAIL on missing handlers/routes.

- [ ] **Step 3: Implement bridge endpoints, `brain_loop` MCP tool, and HUD Typed Task Cards + Memory Controls**

- Update `brain.mjs`, `local.mjs`, and `server.mjs` with pause/resume, memory inspect/correct/forget, and `brain_loop` sharing `brainWorkUsed` + `activeWork`.
- Update `store.ts`, `lib/bridge.ts`, `lib/brain.ts`, `ApprovalCard.tsx`, and `index.css` so the `MEMORY & TASKS` drawer renders expandable Typed Task Cards (goal, plan steps, budget `$spent / $max`, assumptions, stop conditions, evidence, PAUSE / RESUME / CANCEL) and interactive Memory Controls (query/scope filter, provenance/status chips, inline Correct form, Forget button for non-managed entries).

- [ ] **Step 4: Run Node tests and Vite/TypeScript production build**

Run:
```sh
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
cd /Users/aiden/solaceo-autonomous/assistant
node --test test/brain-approval.test.mjs test/bridge-approval-security.test.mjs test/bridge-network.test.mjs test/policy.test.mjs test/mcp-allowlist.test.mjs
npm run build
```
Expected: All Node tests pass and `tsc -b && vite build` succeeds cleanly.

- [ ] **Step 5: Review & commit Task 5**

Commit `feat(jarvis): add typed task cards, pause/resume, memory controls, and brain_loop tool`.

---

### Task 6: Option B Signed Claude Dev Bootstrap, Fresh Holdout Check, Full Modal Verification & Handoff

**Files:**
- Create: `/Users/aiden/solaceo-autonomous/benchmarks/general_capability/general_suite_reasoning_transfer_held_back_v2.json`
- Modify: `/Users/aiden/solaceo-autonomous/benchmarks/general_capability/manifest.json`
- Create: `/Users/aiden/solaceo-autonomous/benchmarks/results/general_suite_evidence_dev_v2_signed.json`
- Create: `/Users/aiden/solaceo-autonomous/benchmarks/results/general_suite_hard_v2_dev_v1_signed.json`
- Create: `/Users/aiden/solaceo-autonomous/benchmarks/results/general_suite_reasoning_transfer_held_back_v2_signed.json`
- Modify: `/Users/aiden/solaceo-autonomous/docs/GENERAL_CAPABILITY_BENCHMARK.md`
- Modify: `/Users/aiden/solaceo-autonomous/docs/ROADMAP.md`
- Modify: `/Users/aiden/solaceo-autonomous/docs/HELP_AND_REASONING_CAPABILITIES.md`
- Modify: `/Users/aiden/solaceo-autonomous/POST_HANDOFF.md`

**Interfaces:**
- Consumes: Completed Tasks 1–5 (`run_provenance.py`, `general_benchmark.py`, `improvement_loop.py`, `assistant/`)
- Produces: Fresh signed `claude-haiku-5-5` dev benchmark runs (Option B), frozen unseen post-freeze `held_back` evaluation (`--evaluator-mode`), passing Modal CI/coverage gate, verified `improvement_loop` preview, and updated `POST_HANDOFF.md`

- [ ] **Step 1: Run full local Python test suite, Node tests, Vite build, and Modal validation gate**

Run:
```sh
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
cd /Users/aiden/solaceo-autonomous
PYTHONPATH=src /Users/aiden/Downloads/solaceo-bedrock-prototype/.venv/bin/pytest tests/ -q
cd assistant && node --test test/brain-approval.test.mjs test/bridge-approval-security.test.mjs test/bridge-network.test.mjs test/policy.test.mjs test/mcp-allowlist.test.mjs && npm run build
cd /Users/aiden/solaceo-autonomous
MODAL="modal" bash scripts/run_on_modal.sh tests
```
Expected: All local and Modal tests pass, coverage floors pass, scorecard check passes.

- [ ] **Step 2: Run Option B fresh signed `claude-haiku-5-5` dev evaluations (`evidence_dev_v2` & `hard_v2_dev`)**

Load `ANTHROPIC_API_KEY` from `assistant/.env` in subshell without echoing it, then run:
```sh
set -a && source /Users/aiden/solaceo-autonomous/assistant/.env && set +a
cd /Users/aiden/solaceo-autonomous
PYTHONPATH=src /Users/aiden/Downloads/solaceo-bedrock-prototype/.venv/bin/python -m solaceo_autonomous.general_benchmark \
  --suite benchmarks/general_capability/general_suite_evidence_dev_v2.json \
  --run-specialist-ablation --max-budget-usd 0.15 \
  --out benchmarks/results/general_suite_evidence_dev_v2_signed.json
PYTHONPATH=src /Users/aiden/Downloads/solaceo-bedrock-prototype/.venv/bin/python -m solaceo_autonomous.general_benchmark \
  --suite benchmarks/general_capability/general_suite_hard_v2_dev_v1.json \
  --run-specialist-ablation --max-budget-usd 0.20 \
  --out benchmarks/results/general_suite_hard_v2_dev_v1_signed.json
```
Expected: Both output JSONs contain valid `provenance_signature` entries verified by `run_provenance.verify_payload`, within `~$0.02–$0.05` total spend.

- [ ] **Step 3: Verify Phase 3 operating loop preview & `skill_review` against the signed dev reports**

Run:
```sh
cd /Users/aiden/solaceo-autonomous
PYTHONPATH=src /Users/aiden/Downloads/solaceo-bedrock-prototype/.venv/bin/python -m solaceo_autonomous.improvement_loop
PYTHONPATH=src /Users/aiden/Downloads/solaceo-bedrock-prototype/.venv/bin/python -m solaceo_autonomous.skill_review \
  --comparison benchmarks/results/general_suite_evidence_dev_v2_signed.json raw_claude_haiku benchmarks/results/general_suite_evidence_dev_v2_signed.json unified_claude_haiku \
  --comparison benchmarks/results/general_suite_hard_v2_dev_v1_signed.json raw_claude_haiku benchmarks/results/general_suite_hard_v2_dev_v1_signed.json unified_claude_haiku \
  --require-signed
```
Expected: Both commands exit cleanly with signed verification status and zero errors (read-only preview).

- [ ] **Step 4: Author & run one fresh post-freeze unseen holdout (`general_suite_reasoning_transfer_held_back_v2.json`, `--evaluator-mode`)**

Register an unseen multi-family held-back suite (`8` tasks across reasoning, evidence reconciliation, memory, planning, and transfer) in `benchmarks/general_capability/manifest.json`, validate via `--validate-only`, and run one frozen `--evaluator-mode` signed evaluation (`raw_claude_haiku` vs `unified_claude_haiku`, `--max-budget-usd 0.15`) without feeding it back into prompt/skill edits.

- [ ] **Step 5: Update docs and `POST_HANDOFF.md`, and run final verification**

Update `docs/GENERAL_CAPABILITY_BENCHMARK.md`, `docs/ROADMAP.md`, `docs/HELP_AND_REASONING_CAPABILITIES.md`, and `POST_HANDOFF.md` with all commits, signed benchmark numbers, verification commands, and remaining open frontiers, then commit cleanly on `main` (without pushing remotely).

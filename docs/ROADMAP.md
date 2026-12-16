# Solaceo Autonomous roadmap

Solaceo Autonomous is the general intelligence research program. Solaceo AI is a
separate mental-health companion and a possible downstream beneficiary. The program
will earn claims about capability through reproducible measurements; a broad mission
does not mean the current system is already generally intelligent or conscious.

## Target capability

Build an agent that can take unfamiliar but well-specified goals, learn enough about a
new domain, reason and plan over multiple steps, use tools reliably, remember relevant
experience, recover from errors, and improve its own methods based on independently
checked outcomes. It should know what it has and has not verified, and stop or ask for
help when its evidence or authority is insufficient.

This is an engineering and research target, not a claim that software has subjective
experience. We will measure observable abilities and limits.

## Current position

- The repository has an evidence registry, constrained experiment planner, policy
  checks, and an executive coordinator.
- A bounded source-code candidate, isolated Modal validation, and exact-package owner
  approval path are implemented.
- The first self-repair candidate (`improvement-20261215T175040Z-9a204ff57192`) passed
  isolated Modal validation and was applied with owner approval.
- A multi-dimension synthetic general-capability benchmark (`general_benchmark.py`) now
  covers `tool_use`, `reasoning`, `planning`, `memory`, `transfer`, `ambiguous_spec`
  (calibration/abstention), `code_debug` (AST-sandboxed multi-file debugging with hidden
  regressions), and `evidence_synthesis` across 13 manifest-registered suites. The
  evidence-synthesis track now includes `evidence_dev` (`n=5`), `evidence_dev_v2`
  (`n=5`), and `evidence_held_back_v1` (`n=12`, `--evaluator-mode`), where frozen
  `UnifiedAdaptiveAgent` scored **12/12 (1.0)** (Brier `0.010425`, `$0.00449`, `45.0s`)
  vs `raw_frozen` **8/12 (0.6667)** (`1` invalid call, Brier `0.238333`, `$0.01286`,
  `95.2s`), while `unified_planned` and `memory_planned` both reached **8/8 (1.0)** on
  `hard_v2-dev` (`n=8`).
- A durable checkpointed task state machine (`durable_runtime.py`), provenance-linked
  grounded memory (`grounded_memory.py`), failure-driven goal selection (`agent_brain.py`),
  JARVIS session persistence + click-to-approve (`assistant/`), and a bounded sequential
  specialist coordinator (`specialist_team.py`) are implemented and unit-tested.
- Paired ablations show `MemoryPlanClaudeAgent` reduces mean tool calls, API cost (-19.7%
  dev / -24.5% held-back), and Brier calibration error on frontier suites while preserving
  100% accuracy.
- Next horizon: unbounded open-world repository/tool environments (Milestone 8) and
  comparing `SpecialistBenchmarkAgent` against same-budget single-agent baselines on
  harder non-saturated tasks. Existing Solaceo AI safety evaluations remain separate.
- The local Ollama service was stopped at Aiden's request. The handoff records that the
  Anthropic API key is available from `assistant/.env`; the current candidate changes have
  not been model-evaluated.

The handoff records one end-to-end self-repair candidate that passed Modal validation and
was applied with owner approval. The current Phase 1 baseline hardens approval, report
admission, budget checkpointing, and self-repair path boundaries, and adds measured
evidence-synthesis (`evidence_dev_v2` 5/5 and `evidence_held_back_v1` 12/12 vs 8/12 raw)
and `hard_v2-dev` (8/8 planned) results. Because `evidence_held_back_v1` spans a single
synthetic task family (`clusters=1`) and Phase 2/3 runtime spend reconciliation and signed
provenance are still ahead, neither result supports a broad general-intelligence claim.

## Build sequence

### 1. Prove the existing improvement loop

**Build:** run one small, low-risk candidate change through source selection, proposal,
isolated validation, evidence capture, package creation, package verification, and the
owner's exact-digest apply step. Preserve failed proposals and validation traces as
development evidence.

**Pass when:** the run is reproducible from a recorded base commit; the candidate worker
cannot access the host, secrets, network, policy, or approval controls; all fixed checks
are attributable to the exact patch; the package validates; and the apply command rejects
any changed patch or stale base. A failed attempt must stop safely and remain diagnosable.

**Status:** one end-to-end candidate passed and was applied, according to the handoff.
Re-run this sequence against the hardened approval, memory-evidence, and candidate-path
controls before treating the current workflow as validated.

### 2. Build the capability measurement system

**Build:** define a versioned task schema and an independent evaluator for a balanced
suite covering:

- reasoning across multiple steps and constraints;
- planning, replanning, and completion of long-horizon tasks;
- tool selection, correct argument construction, and result checking;
- memory: retaining useful facts, retrieving them later, and respecting scope;
- learning and transfer to held-back task families;
- recovery from tool failures, incomplete information, and contradictory evidence;
- self-knowledge: calibrated estimates of what it can do and when it should stop.

Start with synthetic or public tasks whose permissions allow reuse. Keep task generation,
candidate training/development, and held-back evaluation separated. Report exact task
versions, baselines, sample counts, confidence intervals, failure categories, cost, latency,
and contamination risk. Score task outcomes with deterministic checks where possible;
use blinded human review for qualities that do not have reliable automatic measures.

**Pass when:** a fresh checkout can reproduce the baseline report; the evaluator is
independent from the candidate; held-back tasks are not exposed to candidate prompts or
memory; and every score is traceable to task IDs and evaluator version. A single aggregate
score cannot hide a severe weakness in one capability.

### 3. Establish the reliable agent runtime

**Build:** make tasks explicit, durable state machines: goal, assumptions, plan, current
step, tool request, observed result, evidence, stop conditions, and next action. Add
checkpoint/resume, timeouts, bounded retries, cancellation, resource budgets, and clear
status reporting. Keep model providers swappable; the model proposes decisions while
typed tools enforce what can actually happen.

**Pass when:** interrupted work resumes without duplicating side effects; retries do not
repeat non-idempotent actions; failures have a useful trace; and every action remains
within the predeclared scope and budget.

### 4. Add grounded memory and a trustworthy self-model

**Build:** extend the existing structural inventory into source-linked memories for
verified facts, task episodes, skills, failures, open questions, and decisions. Store
provenance, time, confidence, scope, and expiry. Retrieve only relevant entries and show
the supporting source. Detect stale or conflicting entries instead of silently merging
them. Keep raw private conversations and mental-health data out of this research memory.

**Pass when:** memory tests measure correct retrieval, useful retention, stale-fact
rejection, contradiction handling, privacy boundaries, and resistance to instruction
poisoning. The agent must distinguish remembered evidence from an inference or guess.

### 5. Improve reasoning and planning in measured vertical slices

**Build:** use benchmark failures to select one narrow capability gap at a time. Improve
the plan representation, decomposition, verification, search, or tool-use policy; compare
against a fixed baseline and ablations. Add skills only when they improve performance on
held-back tasks and do not cause regressions elsewhere. Keep model weights, prompts, tools,
and memory changes separately versioned so we can tell what caused a change.

**Pass when:** improvements replicate on fresh seeds or task variants, transfer beyond
the authored examples, and meet per-capability floors without unacceptable regressions.
Promising development results are hypotheses until independent evaluation confirms them.

### 6. Introduce specialist agents under one coordinator

**Build:** only after the single-agent runtime and evaluator are reliable, introduce
bounded roles such as researcher, planner, implementer, and critic. Give each role a
typed input/output contract and least-privilege tools. The central brain owns task state,
budgets, evidence reconciliation, and stop decisions. Specialists submit claims with
citations; they do not vote facts into existence. Start with sequential delegation to fit
the local machine and avoid uncontrolled parallel model use.

**Pass when:** the multi-agent version beats a same-budget single-agent baseline on
held-back tasks, handles conflicting specialist reports, stays within cost/time limits,
and can be disabled without losing task recoverability. Agent count alone is not progress.

### 7. Make self-improvement evidence-led and reversible

**Build:** allow the system to notice its own capability gaps, propose experiments,
modify candidate code or skills in an isolated workspace, run checks, compare against
baselines, and prepare a complete change package. The package contains the exact diff,
evidence, evaluation results, risks, and rollback instructions. Keep the approval
mechanism and evaluator outside candidate control. Aiden's one approval applies only to
the exact package reviewed.

**Pass when:** proposed improvements are attributable, reproducible, reversible, and
measured independently; rejected and failed work informs later experiments without
weakening evaluation; and the agent cannot modify or bypass its apply boundary.

### 8. Test generality and transfer

**Build:** evaluate the same core agent on held-back tasks from multiple unrelated domains
and tool environments, including unfamiliar combinations of known skills. Add controlled
distribution shifts and adversarial but in-scope failures. Evaluate continual adaptation
without allowing it to read the final test set.

**Pass when:** performance is broad rather than concentrated in one benchmark family,
transfers to new task compositions, recovers from unexpected but bounded errors, and
reports uncertainty honestly. Publish the capability profile and failure cases, not just
the best score.

## Operating rules

- Research can run autonomously inside a declared candidate workspace and resource
  budget. The agent may inspect, experiment, fail, retry within limits, and prepare a
  proposal without asking for approval at each step.
- Applying a concrete code or model change still requires Aiden to approve its exact
  review package. Approval is not standing permission for future changes.
- The candidate cannot rewrite the independent evaluator, policy, approval mechanism,
  or its own access boundary.
- Keep Solaceo AI's mental-health data and live conversations out of Autonomous training
  and evaluation. Any transfer into Solaceo AI goes through its separate clinical,
  privacy, safety, and release gates.
- Describe consciousness as an open philosophical and scientific question. Build and
  measure memory, self-monitoring, planning, and agency as observable functions; do not
  present those functions as proof of subjective experience.

## Next work package

1. Revalidate the hardened self-repair workflow in the isolated Modal worker using the
   already configured Claude provider; do not restart Ollama unless Aiden asks.
2. Diagnose and preserve any failure, then correct the workflow and repeat within the
   same bounded goal.
3. Review the exact-digest package and its validation evidence; do not infer current
   applicability from a historical passing validation record.
4. Add trusted signed provenance for benchmark results before memory or goal selection
   treats local report files as authenticated.
5. Expand held-back evaluations beyond single-family synthetic suites (`clusters=1` on
   `evidence_held_back_v1`) with multi-family independent holdouts and signed provenance.

## Downstream application: Solaceo AI

Solaceo AI's safety-routing and companion-quality work is a named downstream track, not
the definition of the Autonomous program. Synthetic downstream scorecard summaries can be
synced into `grounded_memory.py` (`scope="research_internal"`) and supplied to
`cycle.ModelPlanner` under `"application-auto"` without touching sealed test sets. Any
transfer into that product must pass the separate gates in `docs/governance/PROMOTION_GATES.md`.
Synthetic research success alone does not establish mental-health readiness.

# Help and reasoning capability plan

This plan describes the next capabilities to build for Solaceo Autonomous. It does not claim that the current system is general intelligence. New behavior should be measured on synthetic development tasks and an independently authored holdout before any capability claim is raised.

## Product direction

Build a visible Help & Reasoning workspace around a typed task record. For each user goal, the system should be able to clarify missing requirements, show a bounded plan and budget, gather evidence, keep observations distinct from inferences and assumptions, and present an answer with citations, uncertainty, limitations, and next steps. Users should be able to inspect progress, pause, cancel, resume, and correct or forget saved memory.

Evidence, plans, and approval state should use typed JSON records rendered by the application. The model should not author executable UI markup for these records. Package approval stays separate and requires the owner-controlled exact-digest action.

## Capability targets

| Capability | Existing foundation | Next capability | Acceptance measures |
|---|---|---|---|
| Reasoning | Constraint solving, ambiguous specifications, code debugging, role-structured review, confidence scoring | Evidence ledger that labels facts, inferences, assumptions, counterevidence, and unknowns; answer, clarify, or abstain based on evidence sufficiency | Accuracy, citation precision and recall, contradiction handling, clarification quality, abstention quality, Brier score |
| Learning | Grounded episodic memory, skill retrieval and pruning, failure-directed goal selection | Versioned skills linked to development reports, explicit eligibility, and a candidate/active/deprecated lifecycle | Improvements repeat on new seeds; no validation or held-back data enters retrieval, distillation, or goal selection |
| Planning | DAG planning, typed task cards, spend reconciliation, bounded retries, pause, resume and cancellation | Typed plan steps with dependencies, preconditions, effects, stop conditions, and bounded replanning when evidence changes | Resume preserves task identity and avoids duplicate effects; declared budgets are not exceeded; replanning is bounded |
| Tool use | Typed tool schemas, fault-injection worlds, AST-limited code checks | Capability registry declaring permission scope, reversibility, idempotency, retry class, cost, and verification rules | Zero unauthorized actions; recovery is measured separately for transient, permanent, and malformed results |
| Memory | Provenance, expiry, conflict checks and user controls to inspect, correct, rescope or forget | Show which memories supported each task decision | Measure retrieval and provenance accuracy; zero restricted, expired, superseded, or forgotten-memory leaks |
| Evaluation | Signed reports, manifest hashes, split checks, paired comparisons, failure taxonomy, cost, latency and calibration | Independent evidence-synthesis, clarify/abstain, causal-test, and changing-goal tasks with larger holdouts | Per-family uncertainty and cost/latency are reported; evaluator code and holdout payloads remain outside candidate edits and development runs |
| Self-repair | Source allowlists, local patch preflight, isolated Modal checks, hash-bound package, owner approval | Make each decision traceable from the proposed diff through its checks, owner decision and rollback instructions | A package is reproducible against its base, passes the fixed isolated check set, and cannot apply without exact owner approval |

## What is available

- **Inspect a task.** The task card shows the goal, assumptions, plan, step, budget,
  evidence and stop conditions. Pause requests take effect at checkpoints. An interrupted
  brain task can resume by ID. A stop switch blocks new and resumed work before model use.
- **Review memory.** Inspect, correct, rescope and forget entries through the assistant.
  The loop uses signed development evidence for automatic goal selection. When the
  current suite has a signed Unified result, the loop uses its failures and calibration
  instead of attributing baseline errors to Unified. Skill review uses the raw-to-Unified
  comparison when Unified is present and skips it without enough pairs. Review is read-only. Use `--no-distill` on development specialist ablations to preserve skills.
- **Plan or run work.** Claude and the local assistant share four bounded tools on
  `solaceo_brain`. Status and plan are previews. Work and loop can spend resources and
  stage a package. The owner controls application. History distinguishes applied and
  rejected packages and flags conflicting decisions.
- **Evaluate a candidate.** The optional CLI development evaluation binds the suite to
  its manifest path and digest in the isolated worker. The caller checks the returned
  suite, archive, source tree and patch. Held-back data stays outside the candidate archive.

## Current measured limit

The [signed evaluation](GENERAL_CAPABILITY_BENCHMARK.md#signed-wave-4-evaluation)
compares four configurations on two development suites and a frozen eight-family
holdout. Unified scored 5/5 on evidence development, 8/8 on hard development and
7/8 on the holdout. Raw Claude scored 1/5, 8/8 and 6/8 respectively. The hard-suite
tie prevented skill activation. The current preview targets the 0.14 confidence
gap on evidence development.

Small synthetic tasks cannot establish reliable performance on an unfamiliar
repository. For the next iteration, measure clarification quality, handling of changed
requirements, and recovery after a tool returns incomplete evidence. Use fresh
development examples for those tests.

# Architecture

## Program purpose

Develop Solaceo Autonomous toward general artificial intelligence: systems that can
understand their own state, reason across tasks, plan, learn from evidence, use tools,
evaluate themselves, and improve their own capabilities. The repository currently
contains an early, governed research loop; it is not itself a general intelligence.

Solaceo AI is a separate mental-health companion. Some Autonomous capabilities may
eventually transfer to that product, under its own safety and release requirements.
Current safety-routing, reply-quality, and companion research are downstream application
tracks and do not define Autonomous's overall mission.

## Current research architecture

**Knowledge base.** Append-only registry of experiments, datasets, and signed findings
(`control_plane.py`, `research_history.py`, `read_only_research_feed.py`) plus
human-readable `docs/LEARNINGS.md`. The planner reads only verified entries.

**Self-model.** `self_model.py` inventories the current source and documentation
structure, policy state, verified runs, and measured application-track gaps. It records
that the bounded code-writing/self-repair path is implemented but not yet demonstrated,
and that broad general capability evaluation and subjective consciousness are not
implemented or evidenced.

**Central brain.** `agent_brain.py` reads that self-model, prioritizes an outstanding
owner review over new work, and chooses one program-level action. It currently routes
work to the bounded self-repair workflow. Plan mode is read-only; execute mode performs
one candidate cycle and stops before package application.

**Planner.** `planner_provider.py` turns a goal, compact self-model, and verified
research evidence into one structured experiment proposal. The model output is validated
data, never executable code.

**Governor and executor.** `policy.json`, `control_plane.py`, and `operations.py` limit
the current loop to implemented operations, registered synthetic development data, and
configured resource limits. The existing sandbox's candidate execution path is disabled
pending independent isolation verification.

**Evaluation and record.** Separate evaluation contracts and the hash-chained registry
record results. These systems measure the current bounded experiments; they do not yet
measure general intelligence.

**Candidate approval.** The target architecture lets the agent edit and test a disposable
candidate workspace. `self_repair_agent.py` selects allowlisted source files, requests a
bounded patch from the configured model, and sends a filtered source snapshot plus patch
to a restricted Modal worker. The worker checks patch application, compilation, and the
test suite, excluding three tests that read held-back case content, with outbound
networking blocked. Fresh/sealed data, run artifacts, reports, and data-authoring files
are omitted from the candidate snapshot. A passing result becomes an immutable
package with evidence, check results, risks, and rollback plan. The owner approves that
exact package before it is applied. The current handoff records that a live candidate
passed validation and was applied; this checkout does not include that historical package
artifact, so current self-model output reports only passing packages it can inspect now.

## Current downstream application track

The current model experiments focus largely on Solaceo AI safety routing and companion
quality. If a candidate is intended for Solaceo AI, transfer goes through the separate
gates in `docs/governance/PROMOTION_GATES.md`. Synthetic results alone do not establish
mental-health readiness.

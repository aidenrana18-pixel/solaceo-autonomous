# Architecture

## Purpose
Make Solaceo AI better over time by: (1) building verified knowledge about what works, (2) proposing and testing improvements to models, prompts, safety rules and features, (3) drafting new versions for human approval.

## Components

**Knowledge base.** Append-only registry of experiments, datasets and signed findings (`control_plane.py`, `research_history.py`, `read_only_research_feed.py`) plus human-readable `docs/LEARNINGS.md`. The planner reads only verified entries.

**Planner.** An LLM behind `planner_provider.py` turns a goal plus the knowledge base into one structured proposal (hypothesis, dataset ids, metrics, stop conditions). `research_planner.py` and `proposal_preflight.py` reject anything malformed or unmeasurable. Proposals are never executed directly.

**Governor.** `policy.json` (human-owned, immutable to the agent) and `control_plane.py` decide whether a proposal maps to an approved operation, allowed data and limits.

**Sandbox.** `sandbox/` runs one fixed, approved operation per cycle in an isolated container under a watchdog. Candidates see inputs, never labels or the host.

**Evaluator.** A separate identity scores outputs (`independent_evaluator_contract.py`, `fixed_prediction_scorer.py`), applies regression floors and attribution (`research_loop.py`), and signs the result.

**Human gate.** Results land as `experiment_result`, `rejected` or `independently_verified`. Only a person promotes a change into Solaceo AI.

## Improvement targets (in order of risk)
1. Evaluation suites and benchmarks for Solaceo AI (lowest risk; improves measurement).
2. Prompt and retrieval changes, scored offline.
3. Small model adapters (e.g. LoRA) on synthetic data.
4. Feature proposals: drafted specs and code as pull requests for human review, never merged by the agent.

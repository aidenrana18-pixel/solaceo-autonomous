# Keep / discard record (2026-12-08)

Source: `Solaceo_Autonomous_Neural_Pathway_Complete_Code_2026-12-09.zip`, 596 files, about 25 MB unpacked, two repositories. No secrets, `.git`, links or unsafe paths were found. The zip stays in project uploads as the archive of record.

## Overall judgement

The old work had two very different halves.

1. **A governance and safety scaffold for an autonomous researcher.** Policy file, schema-checked manifests, an append-only hash-chained registry, a proposal validator, regression floors, an independent evaluator with signed results, and a sandbox design. This is exactly what a self-improving component needs, it is general, mostly standard-library, and tested. **Kept as the core.**
2. **One narrow research thread** (classifying a user's conversational intent and "pivots" for the mental-health prototype), iterated through about 60 versioned scripts and 100+ reports. Most versions were superseded by the next. **Only the latest generation was kept**, as one research track.

The autonomy loop itself never ran end to end: every cycle stopped at preflight or at the unverified sandbox. So the honest starting point is "strong guardrails, no working improvement loop yet".

## Kept

| What | Why |
|---|---|
| `control_plane.py`, `schema_validation.py`, 4 JSON schemas, `policy.json` | The authority model and registry. Generic, strict, fail-closed. |
| `research_planner.py`, `proposal_preflight.py`, `planner_provider.py` | LLM proposes structured experiments; output is validated data, never code. Provider adapter is Gemini today and can take another model. |
| `autonomous_research_loop_v2.py` (now `research_loop.py`) | Competing hypotheses, per-fold regression floors, attribution, bounded cycle chain. The best part of the loop logic. |
| `research_history.py`, `read_only_research_feed.py` | Basis of the knowledge base: only verified, signed findings are visible to the planner. |
| `independent_evaluator_contract.py`, `fixed_prediction_scorer.py`, `artifact_staging_contract.py` | Evaluation that the candidate cannot influence. |
| `sandbox/` (watchdog, secure runner, launcher, staging, signer, Dockerfile, network isolation) | Hardest piece to rebuild. Kept as reference; needs path config and isolation verification. |
| 11 test modules for the above | Regression safety for the core. |
| Latest intent-pathway work (v1.3 arbiter, v1.4 evidence representation and clause frames, Gate 3B clean run, eval protocols) | Latest generation only; reusable evidence/provenance idea and the best measured result. |
| Threat model, kernel isolation plan, evaluation boundary, governance approval, latest status docs (`docs/reference/`) | Decisions and open blockers that still apply. |

## Discarded

| What | Why |
|---|---|
| ~60 versioned pathway scripts (`pathway_network_v0_1..v0_9`, `concept_pathway_graph*`, `antecedent_resolver_*`, `mention_extractor`, `contextual_*`, `multiturn_*` v1 to v5.2, `pathway_mlp_training`, `pathway_router`, `pathway_composition_v1_0`, etc.) | Each was superseded by the next generation; lessons are summarised in `LEARNINGS.md`. |
| Per-version dataset authoring scripts and their synthetic datasets | Tied to dropped experiments. |
| ~20 v1.4 exploratory runners (gate3 POCs, ablations, audits, probes) | Exploratory; their conclusions are in the kept reports. |
| `autonomous_research_agent.py` | Hard-wired to a single experiment and a single report hash. Its observe/propose/validate shape is kept in `research_loop.py` and the new architecture. |
| `candidate_execution_broker.py` v1 and v2, `contrastive_benchmark.py`, `prediction_split_adapter.py`, `baseline_runner.py`, `runner.py` | Coupled to the old contrastive benchmark. The broker's "predictions only, labels never leave the host" rule is kept as a design rule. |
| SBOMs, SARIF scans, image security reviews, 4 older Dockerfiles | Stale on the next build; regenerate per image. |
| `runs/`, `registry.jsonl`, broker registries, cycle logs, reviewer package patches, author packets | Run outputs tied to old paths and experiments. Archive only. |
| `models/all-MiniLM-L6-v2` config files | Weights were not in the zip; re-acquire with the recorded hash when needed. |

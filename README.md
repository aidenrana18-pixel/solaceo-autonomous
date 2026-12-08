# Solaceo Autonomous

Solaceo Autonomous is the part of Solaceo AI whose job is to make Solaceo AI better. It builds a body of verified knowledge, proposes improvements and new features, tests them in isolation, and hands anything that works to a human for approval. It never promotes its own changes.

This repository is a clean restart (2026-12-08) built from the earlier `solaceo-bedrock-prototype/research/autonomy` and `solaceo-v1.3-development` work. See `docs/KEEP_DISCARD.md` for what was carried over and why.

## The improvement loop

```
 observe ──► propose ──► preflight ──► execute (sandbox) ──► evaluate ──► record ──► human review
   ▲                                                                       │
   └──────────────────────── knowledge feed (verified findings) ◄──────────┘
```

| Stage | Module | What it does |
|---|---|---|
| Observe | `research_history.py`, `read_only_research_feed.py` | Reads only verified, signed findings and completed runs. |
| Propose | `planner_provider.py`, `research_planner.py` | An LLM proposes a structured experiment. Its output is data, never code to run. |
| Preflight | `proposal_preflight.py`, `control_plane.py`, `policy.json` | Checks the proposal against the immutable policy, schemas and dataset registry. |
| Execute | `sandbox/` | Runs a fixed, approved operation in an isolated, network-less container with hard limits and a kill switch. |
| Evaluate | `independent_evaluator_contract.py`, `fixed_prediction_scorer.py`, `artifact_staging_contract.py`, `research_loop.py` | Scores outputs outside the candidate's reach, checks capability floors and attributes changes. |
| Record | `control_plane.py` (append-only, hash-chained registry), `sandbox/evaluator_sign_report.py` | Every result is hashed, chained and signed by a separate evaluator identity. |
| Promote | Humans only | `policy.json` forbids commit, push, merge, deploy and promote. |

## Layout

```
src/solaceo_autonomous/   governance, planning and evaluation core (standard library, Python 3.12)
sandbox/                  isolated execution: watchdog, secure runner, Dockerfile, network isolation (macOS-specific, see sandbox/README.md)
tests/                    tests for the core modules
research/intent_pathways/ the one research track carried forward (latest v1.3/v1.4 only)
docs/                     architecture, keep/discard record, learnings, roadmap, reference docs
```

## Ground rules (from the policy, unchanged)

- Synthetic data only. No member, personal, medical or mental-health data.
- No production access, secrets, network from the sandbox, or changes to safety policy, permissions or its own governance.
- Sealed holdouts stay sealed. Exploratory results are not validation.
- Promotion requires independent evaluation and explicit human approval.

## Status

Core: 84 tests pass (`pip install -e .[dev] && pytest`). Research track: 29 tests pass (`cd research/intent_pathways/src && pytest test_*.py`). Verified on Python 3.13 on 2026-12-08.

Changes made while porting: test imports renamed from `research.autonomy` to `solaceo_autonomous`; five tests that relied on the old local registry and datasets now use an isolated temp workspace (`tests/conftest.py`, `tests/fixtures/`); research-track tests register their dynamically loaded modules in `sys.modules`. No module source was changed.

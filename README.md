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
src/solaceo_autonomous/   governance, planning, evaluation core and the cycle runner (standard library, Python 3.12+)
src/solaceo_sandbox/      operator-only isolated execution: watchdog, secure runner, signing (see sandbox/README.md)
sandbox/                  container image, build script and network isolation config
tests/                    tests for the core modules
deploy/oracle/            run the continuous loop on a free Oracle Cloud VM
research/intent_pathways/ the one research track carried forward (latest v1.3/v1.4 only)
docs/                     architecture, keep/discard record, learnings, roadmap, reference docs
```

## Configuration

Machine-specific paths (kernel dir, exchange dir, evaluator key, Docker, OpenSSL, policy file) live in one place: `src/solaceo_autonomous/settings.py`. Override them with `solaceo.toml` (copy `solaceo.example.toml`) or `SOLACEO_<NAME>` environment variables. Defaults match the original Mac layout.

## Running a cycle

```
python -m solaceo_autonomous.cycle --dataset <registered-dataset-id> --attest-development-only
```

One cycle observes the verified registry, plans one experiment, preflights it against `policy.json` and the kill switch, registers it, runs one fixed operation from `operations.py`, records the signed-off summary, and checks that the next cycle can see the new finding. The first operation is `baseline_majority_class_v1`: the score floor any model has to beat. It is approved in `policy.json`.

With verified evidence in the registry, a language model can plan the next cycle:

```
python -m solaceo_autonomous.cycle --planner gemini --goal "Beat the majority-class floor on contrastive-dev-v3" --attest-development-only
```

The model (Gemini, via `GEMINI_API_KEY` in the environment or `.env`) only drafts the hypothesis, metrics and target from the latest verified finding. The cycle then picks the simplest approved operation that can test it and has not run on that dataset yet (`operations.OPERATION_LADDER`). Preflight rejects targets that are not above the best observed score. When the ladder runs out, the cycle stops and asks for a human to implement and approve a new operation.

To plan with a free, offline model instead, run [Ollama](https://ollama.com) on the same machine and use `--planner local`. To keep going cycle after cycle, use the continuous runner, which checks the kill switch before every cycle and stops when it needs a human:

```
python -m solaceo_autonomous.continuous --planner local --goal "..." --dataset <id> --interval-minutes 60 --attest-development-only
```

The local model goes through the same checks as Gemini and gets no extra authority. See `docs/LOCAL_PLANNER.md`.

## Knowledge base

`docs/KNOWLEDGE.md` is a leaderboard generated from the verified registry: `python -m solaceo_autonomous.knowledge --write docs/KNOWLEDGE.md`. Leave-one-out and grouped (paraphrase-held-out) scores are kept apart.

## Neural page and promotion tools

- `site/neural/` is a live 3D brain of Solaceo Autonomous: each region is one part of the system, and a higher percentage grows more pathways. `neural_status.py` builds its numbers from the registry; `.github/workflows/solaceo-neural.yml` publishes it. See `docs/NEURAL_PAGE.md`.
- `promotion_gate.py` records a human decision on G1 to G8 (`docs/governance/PROMOTION_GATES.md`) in `docs/governance/decisions/`. `review_packet.py` builds blinded A/B review sheets with a separate key. `calibration.py` reports ECE with its per-bin table.

## Ground rules (from the policy, unchanged)

- Synthetic data only. No member, personal, medical or mental-health data.
- No production access, secrets, network from the sandbox, or changes to safety policy, permissions or its own governance.
- Sealed holdouts stay sealed. Exploratory results are not validation.
- Promotion requires independent evaluation and explicit human approval.

## Status

Core: 126 tests pass (`pip install -e .[dev] && pytest`). Research track: 29 tests pass (`cd research/intent_pathways/src && pytest test_*.py`). Verified on Python 3.13 on 2026-12-08.

CI without GitHub Actions minutes: run the workflows on your Mac as a self-hosted runner. See [docs/SELF_HOSTED_RUNNER.md](docs/SELF_HOSTED_RUNNER.md).

Changes made while porting: test imports renamed from `research.autonomy` to `solaceo_autonomous`; five tests that relied on the old local registry and datasets now use an isolated temp workspace (`tests/conftest.py`, `tests/fixtures/`); research-track tests register their dynamically loaded modules in `sys.modules`. No module source was changed.

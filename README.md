# Solaceo Autonomous

Solaceo Autonomous is a general artificial intelligence research program. Its primary goal is to develop increasingly capable systems that can understand their own abilities and limits, learn from evidence, reason, plan, use tools, and improve their own agent through a reviewable process. It is not the mental-health companion.

Solaceo AI is a separate mental-health companion and one possible downstream application. Solaceo Autonomous may eventually help improve Solaceo AI, but the Autonomous program's research goal is broader than that application. The current repository is an early, narrow research system—not general artificial intelligence and not conscious. Its working loop currently tests bounded research methods, with a significant safety-routing track relevant to Solaceo AI. It records evidence, proposes improvements, and does not promote its own changes.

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
- `assistant/` contains the JARVIS-style React/Three.js interface. Its local bridge uses the server-side Claude API key and connects to the central coordinator for status, planning, and bounded candidate work. Candidate changes stop for exact-digest owner approval.
- `promotion_gate.py` records a human decision on G1 to G8 (`docs/governance/PROMOTION_GATES.md`) in `docs/governance/decisions/`. `review_packet.py` builds blinded A/B review sheets with a separate key. `calibration.py` reports ECE with its per-bin table.

## Self-repair candidate flow

`self_repair_agent.py` can use the configured Claude API or loopback Ollama model to
select relevant source files and draft a bounded patch from the self-model. Claude receives
the selected source context; the separate Modal function receives a filtered source
snapshot and patch, with outbound networking blocked, no secrets, restricted Modal access,
and fixed compile/test commands. Fresh and sealed dataset payloads, run artifacts,
research reports, dataset-authoring files, deployment content, and model weights are
omitted from the candidate snapshot. The test command skips three existing tests that
read held-back case content; all other tests run. A passing patch becomes an immutable package in
`improvement_packages/`; nothing is applied automatically.

```sh
python -m solaceo_autonomous.self_repair_agent
python -m solaceo_autonomous.self_repair_agent --provider claude
python -m solaceo_autonomous.improvement_package validate improvement_packages/<package>.json
python -m solaceo_autonomous.improvement_package apply improvement_packages/<package>.json --approve-sha256 <exact-patch-sha256>
```

Set `ANTHROPIC_API_KEY` in the local environment (or `assistant/.env` when launching
through JARVIS). Claude calls are pinned to the cheapest current model, `claude-haiku-5-5`,
with a hard $5 cap per JARVIS query and a conservative $5 token budget per self-repair
run. A JARVIS query reserves $0.50 for one nested self-repair call and caps its own Claude
Agent SDK work at $4.50; a standalone self-repair run can use up to $5. The self-repair
provider refuses other Claude model IDs. These are per-run software limits, not an
account-wide Anthropic billing cap. Ollama remains available only when
explicitly started and selected with `--provider local`. The last command is the one-time
approval and applies only the exact reviewed patch to the current worktree. It does not
commit, push, or deploy. The package gate protects policy, governance, evaluator, sandbox,
and approval files from candidate patches.

## Central brain

`agent_brain.py` is Solaceo Autonomous's executive coordinator. It reads the self-model,
checks for candidate packages awaiting review, picks one program-level action, and routes
work to the bounded self-repair agent. By default it only prints its decision. Add
`--execute` to run one candidate cycle; it stops with a review package and never applies
it. This is a software coordinator, not evidence of consciousness or general intelligence.

```sh
python -m solaceo_autonomous.agent_brain
python -m solaceo_autonomous.agent_brain --execute
```

## General capability benchmark pilot

`capability_benchmark.py` runs a visible, model-free synthetic inventory tool-use pilot.
It checks typed tool calls, budget/order constraints, goal verification, and recovery from
a simulated transient tool error. The fixed baseline and its eight-task development
report validate the harness only; they do not measure a language model or establish
general intelligence. See [`docs/GENERAL_CAPABILITY_BENCHMARK.md`](docs/GENERAL_CAPABILITY_BENCHMARK.md)
for the task separation and expansion plan.

```sh
PYTHONPATH=src python3 -m solaceo_autonomous.capability_benchmark --validate-only
PYTHONPATH=src python3 -m solaceo_autonomous.capability_benchmark --run-baseline \
  --out benchmarks/results/tool_recovery_dev_v1_baseline.json
```

## Relationship to Solaceo AI

Solaceo AI's mental-health domain has its own safety, privacy, clinical-review, and release requirements. Autonomous research must not use real conversations or clinical data. A candidate capability can move to Solaceo AI only through the downstream application gates in `docs/governance/PROMOTION_GATES.md`; success on synthetic experiments does not establish mental-health readiness.

## Ground rules (from the policy, unchanged)

- Synthetic data only. No member, personal, medical or mental-health data.
- No production access, secrets, network from the sandbox, or changes to safety policy, permissions or its own governance.
- Sealed holdouts stay sealed. Exploratory results are not validation.
- Promotion requires independent evaluation and explicit human approval.

## Status

Core: 126 tests pass (`pip install -e .[dev] && pytest`). Research track: 29 tests pass (`cd research/intent_pathways/src && pytest test_*.py`). Verified on Python 3.13 on 2026-12-08.

CI without GitHub Actions minutes: run the workflows on your Mac as a self-hosted runner. See [docs/SELF_HOSTED_RUNNER.md](docs/SELF_HOSTED_RUNNER.md).

Changes made while porting: test imports renamed from `research.autonomy` to `solaceo_autonomous`; five tests that relied on the old local registry and datasets now use an isolated temp workspace (`tests/conftest.py`, `tests/fixtures/`); research-track tests register their dynamically loaded modules in `sys.modules`. No module source was changed.

# Offline planner (Ollama)

The local planner lets Solaceo Autonomous plan its own cycles with a language model that
runs on the same machine. No API key, no per-call cost, and the prompt (verified evidence
and dataset inventory) never leaves the computer.

## What it can and cannot do

The local model has exactly the same job as the Gemini adapter, and nothing more:

- It drafts one proposal as JSON: hypothesis, metrics, target, rationale. Ollama constrains
  decoding to a fixed JSON schema (`planner_provider.PROPOSAL_JSON_SCHEMA`).
- Every value is then checked against the verified inventory and evidence by the same code
  that checks Gemini (`BoundedProposalProvider`). It cannot pick its own proposal ID,
  invent a dataset or baseline, or relabel data as validation.
- `cycle.ModelPlanner` picks the operation itself from `operations.OPERATION_LADDER`. The
  model never names code to run.
- Preflight still blocks anything outside `policy.json`, and the kill switch still stops
  every cycle. Results are recorded as development evidence that a human reviews. Nothing
  is promoted, committed or merged by the loop.
- The provider only accepts a loopback URL (`127.0.0.1`, `localhost`, `::1`) and ignores
  proxy settings, so it cannot be pointed at a remote service by config.

## Setup on a Mac

```
brew install ollama        # or download the app from ollama.com
ollama serve               # the app does this for you
ollama pull qwen3:8b       # ~5 GB; fine on a 16 GB Mac
python -m solaceo_autonomous.planner_provider --check
```

`--check` prints whether Ollama is reachable and the model is pulled. It generates nothing.

### Which model

| Machine | Model | Download |
|---|---|---|
| Mac with 16 GB or more | `qwen3:8b` (default) | ~5 GB |
| 8 GB Mac, or a CPU-only cloud runner | `qwen3:4b` | ~2.5 GB |

Any Ollama model works; set it with `SOLACEO_LOCAL_MODEL`. Small models fail the strict
checks more often than Gemini. A failed draft is rejected and logged, never run.

### Configuration

Set these in the environment or in the git-ignored `.env` at the repo root:

| Variable | Default |
|---|---|
| `SOLACEO_LOCAL_MODEL` | `qwen3:8b` |
| `SOLACEO_LOCAL_MODEL_URL` | `http://127.0.0.1:11434` |
| `SOLACEO_LOCAL_MODEL_TIMEOUT` | `300` seconds (10 to 900) |

## One cycle

```
python -m solaceo_autonomous.cycle --planner local \
    --goal "Beat the best verified accuracy on contrastive-dev-v3" --attest-development-only
```

## Running continuously

```
python -m solaceo_autonomous.continuous --planner local \
    --goal "Beat the best verified accuracy on this dataset." \
    --dataset synthetic-conversation-pairs-v1 --interval-minutes 60 --attest-development-only
```

Each iteration is one ordinary governed cycle; the policy is re-read every time. The
runner prints one JSON line per cycle and stops on its own when:

| Reason | Exit code | What to do |
|---|---|---|
| `kill_switch_engaged` | 0 | Checked before every cycle and every 5 s while waiting. Create `<kernel_dir>/STOP_CANDIDATE_EXECUTION` to stop it. |
| `needs_human_approved_operation` | 4 | Every approved operation has been tried. A human implements and approves the next one in `policy.json`. |
| `too_many_consecutive_failures` | 3 | Three failed or blocked cycles in a row (configurable). Read the log. |
| `max_cycles_reached` / `stop_requested` | 0 | `--max-cycles N`, Ctrl-C or SIGTERM. |

"Continuous" therefore means: it keeps working through every experiment humans have
approved, then waits for a human. It cannot grow its own permissions.

`--planner ladder --dataset <id>` runs the same loop with no model at all. Pass `--dataset` with a model planner too, to plan from the latest verified run on that dataset; without it the planner uses the latest run overall, which may be on a dataset the operations cannot use.

## Running on GitHub Actions (no machine needed)

`.github/workflows/solaceo-continuous.yml` runs one governed cycle every 4 hours on a
GitHub runner, with Ollama and `qwen3:4b` installed fresh each time. Tested 2026-12-08:
the model drafted a proposal that passed every check and the cycle ran
`nearest_centroid_bow_v1` in about 9 minutes of runner time.

- Each cycle's record comes back as a `solaceo-results/<run-id>` pull request. Merge it to
  add the finding to the knowledge base, or close it to discard. The next cycle waits
  until that pull request is merged or closed, so the hash chain never forks.
- It skips without starting the model when no approved operation is left on the dataset.
- **Kill switch:** set the repository variable `SOLACEO_KILL_SWITCH` to `on`
  (Settings > Secrets and variables > Actions > Variables), or disable the workflow.
- **Settings:** repository variables `SOLACEO_DATASET`, `SOLACEO_GOAL`, `SOLACEO_LOCAL_MODEL`.
- For it to open pull requests, tick *Allow GitHub Actions to create and approve pull
  requests* under Settings > Actions > General. Otherwise it pushes the branch and warns.
- **Cost:** private repos get about 2,000 free minutes a month. A cycle uses about 10, a
  skipped run about 1.

## Daily discovery and digest

`.github/workflows/solaceo-daily.yml` runs at 20:00 UTC (7 am Sydney in summer) and uses the
same local model to produce material for you to review. It runs nothing, registers
nothing and never touches `policy.json` or main (`discovery.py`).

- **Fresh challenge set:** about 24 new router test cases, de-duplicated against every
  existing set, opened as a `solaceo-challenge/*` pull request. Labels are the model's
  guesses. Check every `expected_route` before merging; only then register it. In the
  first test run several labels were debatable, which is why this step stays human.
- **Ideas:** up to 3 per day, as issues labelled `solaceo-idea`: new methods,
  combinations of approved operations that did well, new datasets, and failure types to
  hunt. Each must build only on approved operations and a registered dataset, and ideas
  that touch policy, permissions, production or personal data are dropped. Add the
  `approved` label to one you want built. Approval means it gets implemented and goes
  through the normal operation approval; nothing runs from the label alone.
- **Digest:** an issue labelled `solaceo-digest` (the previous one is closed): runs in
  the last 24 hours, new bests, surprises (a jump of 0.10 or more over the previous best
  real method, or a perfect score, which usually means leakage), and everything waiting
  for you. GitHub emails you when it is opened.

The kill switch variable stops this workflow too.

To run it on a free cloud VM instead, see `deploy/oracle/README.md`.

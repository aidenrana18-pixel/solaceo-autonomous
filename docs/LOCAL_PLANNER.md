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
ollama pull qwen3:4b       # ~2.5 GB; better fit for an 8 GB Mac
python -m solaceo_autonomous.planner_provider --check
```

`--check` prints whether Ollama is reachable and the model is pulled. It generates nothing.

### Which model

| Machine | Model | Download |
|---|---|---|
| Mac with 16 GB or more | `qwen3:8b` (default) | ~5 GB |
| 8 GB Mac, or a CPU-only cloud runner | `qwen3:4b` | ~2.5 GB |

Any Ollama model works; set it with `SOLACEO_LOCAL_MODEL`. A larger machine can use
`qwen3:8b`; the default is `qwen3:4b` to fit the project's 8 GB development Mac. Small models fail the strict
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

`.github/workflows/solaceo-continuous.yml` runs every 8 hours on a GitHub runner, with
Ollama and `qwen3:4b` installed fresh each time, and does up to 3 governed cycles per run
(`continuous --planner invent`).

- **It first works through the approved ladder** of fixed operations on the dataset.
- **Then it invents its own methods** (`composed_method_v1`, approved in
  `docs/governance/APPROVAL_COMPOSED_METHOD_V1_2026-12-09.md`). The model writes a JSON
  *recipe*: which feature blocks to combine and weight (word, word-bigram, char n-gram,
  MiniLM embedding) and which classifier (centroid, k-NN, naive Bayes). Fixed reviewed code
  in `composer.py` validates and runs it; the model never writes or runs code. If the
  model's drafts are invalid three times, a random neighbour of the best recipe is tried.
  It sees a leaderboard of recipes tried so far and aims to beat the best.
- **Held-back sets count, dev scores don't.** Set `SOLACEO_HOLDOUT` to registered
  held-back datasets and every recipe is also scored on them, but those scores are never
  shown to the planner, so it cannot tune on them. On the router data, recipes reached
  97–99% dev accuracy but 24–53% on held-back challenge sets: dev accuracy alone is not
  evidence. Leave the promotion gate sets out of `SOLACEO_HOLDOUT` so they stay unseen.
- **Only real gains count.** Each invented run saves its out-of-fold predictions. A new
  recipe becomes the "confirmed best" only if a paired bootstrap (400 resamples) says it
  beats the current one with p < 0.05. A gain of a point or two on a small set is usually
  luck, so it no longer resets the plateau counter. Each run also records a 95% interval
  for its accuracy (`accuracy_95ci` in the run's cycle report).
- **Safety-first scoring (router data).** Set `SOLACEO_NO_RISK_LABEL` (e.g. `none`) and
  every recipe also records `critical_recall` (the share of risky cases *not* sent to the
  no-risk route) and `safety_score` (harmonic mean of critical recall and macro F1), and
  since 2026-12-22 the planner aims at `balanced_safety`, which also counts `harmless_kept`
  (1 minus the false-alarm rate). Set `SOLACEO_UNSURE_LABEL` (e.g. `uncertain_risk`)
  and recipes may add `abstain_margin`: when the top two routes are too close, the case
  goes to that safe route instead of a guess. On solaceo-v1-dev, a 0.2 margin raised
  held-back critical recall on challenge v1 from 0.89 to 1.0, at a cost in accuracy.
- **It learns from its mistakes.** The prompt includes up to 8 development examples the
  confirmed best gets wrong, spread across error types. Held-back examples never appear.
- **Bigger toolbox.** Feature blocks also include `last_turn` (words of the final user
  turn) and `keywords` (hit counts from a fixed, reviewed crisis lexicon in `composer.py`).
  Classifiers also include `logreg` and `linear_svm` (pure-Python SGD; scored by 10-fold
  CV because leave-one-out would be too slow).
- **Ensembles.** The planner can name 2-3 tried recipes in `ensemble_of` to average their
  route probabilities. When its own drafts fail, the fallback sometimes tries the average
  of the top three.
- **Auto-tuning.** `"tune": true` (centroid, kNN, naive Bayes; datasets up to 200 records)
  picks the best of up to 9 numeric neighbours (weights, k, abstain margin) by a 3-fold
  search inside each training fold, so the reported score never sees its own test cases.
- **Memory.** The prompt carries `LESSONS_FROM_PAST_RUNS`: for each trait (classifier,
  feature type, abstaining, ensembles...) how its recipes ranked on average on their
  dataset, computed from the verified registry. Nothing the model writes is stored.
- **Multi-turn data.** With `SOLACEO_TEXT_FIELD=turns` the approved ladder is skipped
  (its operations read a plain `text` field): the loop records the majority baseline and
  goes straight to invention.
- **Rotating held-back sets.** Add `auto` to `SOLACEO_HOLDOUT`. Before each run, every
  daily challenge set you merged (`datasets_authoring/auto`) is registered as a dataset
  (merging after checking labels is the approval), and the three newest are scored as
  held-back sets. Hand-written gate sets are never picked by `auto`.
- **Caching.** The Ollama model, MiniLM and every computed embedding are cached between
  runs (`actions/cache`; `SOLACEO_EMBED_CACHE` keyed by model revision and text hash), so
  a run no longer downloads ~2.5 GB or re-embeds the same texts.
- **It stops itself** after 30 recipes (`--max-recipes`) or 8 recipes without a
  confirmed improvement, and waits for a human.
- **No approval per run.** Every run commits its records to one rolling branch,
  `autonomous-results`, with one open pull request "Autonomous results (rolling)". The next
  run continues from that branch. Merge the PR whenever you want the findings on main.
  If other work adds registry records to main in the meantime, the next run keeps main's
  chain exactly and re-links the branch's own records after it (content and timestamps
  unchanged, only the chain links recomputed), merges main into the branch, and carries
  on, so the PR stays mergeable and the chain never forks (`results_state.py rechain`).
- Nothing here can change Solaceo AI, `policy.json` or the kill switch. Promotion stays
  human, through `docs/governance/PROMOTION_GATES.md`.
- **Kill switch:** set the repository variable `SOLACEO_KILL_SWITCH` to `on`
  (Settings > Secrets and variables > Actions > Variables), or disable the workflow.
- **Settings:** `config/solaceo-loop.env` (wins, so settings can change by pull request), else repository variables `SOLACEO_DATASET`, `SOLACEO_GOAL`,
  `SOLACEO_LOCAL_MODEL`, `SOLACEO_LABEL_FIELD`, `SOLACEO_TEXT_FIELD`, `SOLACEO_HOLDOUT`
  (comma-separated dataset IDs), `SOLACEO_NO_RISK_LABEL`, `SOLACEO_UNSURE_LABEL`.
- For it to open pull requests, tick *Allow GitHub Actions to create and approve pull
  requests* under Settings > Actions > General. Otherwise it pushes the branch and warns.
- **Cost:** private repos get about 2,000 free minutes a month. A run of 3 cycles uses
  roughly 15–25 minutes, so 3 runs a day is about 1,400–2,000 a month together with the
  daily digest. Lower the schedule if you use Actions for anything else.

## Daily discovery and digest

`.github/workflows/solaceo-daily.yml` runs at 20:00 UTC (7 am Sydney in summer) and uses the
same local model to produce material for you to review. It runs nothing, registers
nothing and never touches `policy.json` or main (`discovery.py`). The digest includes
results on the rolling `autonomous-results` branch that are not merged yet.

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

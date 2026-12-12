# Running tests and evaluations on Modal

GitHub Actions minutes for this private repository ran out in December 2026. Modal runs the same
work in the cloud, billed per second, with $30 of free credit a month on the Starter plan
(checked 2026-12-12: CPU about $0.05 per core-hour, T4 GPU about $0.54 an hour).

| Task | Command | Hardware | Rough cost |
|---|---|---|---|
| Unit tests and coverage floors | `bash scripts/run_on_modal.sh tests` | 2 CPU | under 1 cent |
| One governed candidate cycle | `bash scripts/run_on_modal.sh candidate` | T4 GPU | 10-40 cents |
| Safety ensemble report | `bash scripts/run_on_modal.sh ensemble` | T4 GPU | 20-60 cents |

On a GPU the 8B judge answers in about a second instead of 10-20 seconds on CPU, so judge-heavy
runs that took an hour on a runner take minutes.

## First time

```bash
python3 -m pip install modal
python3 -m modal setup          # opens the browser: approve the login
bash scripts/run_on_modal.sh tests
```

The script runs from a Mac checkout of this repo. It clones the pinned Solaceo AI router with the
Mac's own git login (that repo is private), uploads both checkouts to Modal, and records the
results on a `solaceo-results/modal-*` branch, the same as the Mac scripts.

## Settings

`PLANNER`, `DATASET`, `JUDGE_MODEL`, `JUDGE_PROMPT`, `SETS` (comma-separated, for `ensemble`) and
`JUDGE_ALL=1` work as in `scripts/run_candidate_eval_mac.sh` and `scripts/run_ensemble_eval_mac.sh`.
The cycle's own rules apply unchanged: policy checks, sealed-set refusals, signing and recording.

Model weights (MiniLM, pinned by hash and verified at load) and Ollama models are cached in the
Modal volume `solaceo-cache`, so only the first run downloads them.

## What goes to Modal

Only this repository's code and registered synthetic datasets, plus the router code. No user,
member or clinical data. See `docs/governance/DATA_FLOW_MODAL.md`.

# Running CI on your Mac (no GitHub Actions minutes)

Jobs on a self-hosted runner don't use the private repo's Actions minutes. With the Mac
set up as a runner, the scheduled loop, the daily round, the evals and the unit tests keep
running when the hosted minutes run out or billing fails.

## Set up (about 10 minutes, once)

1. On GitHub: **Settings > Actions > Runners > New self-hosted runner**. Copy the token from
   the "Configure" box (the string after `--token`). It's good for one hour.
2. On the Mac, in this repo: `bash scripts/mac/setup_github_runner.sh <token>`
   It installs the runner for the Mac's real CPU (Apple silicon or Intel, even from a
   Rosetta shell), and the Ollama app if it's missing. It starts the runner as a login
   service. No Homebrew needed.
3. **Settings > Secrets and variables > Actions > Variables**: add `SOLACEO_RUNS_ON` with the
   value `["self-hosted","solaceo-mac"]`.

Every workflow reads `SOLACEO_RUNS_ON`. If you delete it, everything goes back to
GitHub-hosted `ubuntu-latest`. You don't need to change any code.

Keep the Mac awake while it's plugged in: **System Settings > Battery (or Energy) >
Prevent automatic sleeping when the display is off**. Jobs queue while the Mac sleeps and
start when it wakes. A queued job waits up to 24 hours.

## What differs on the Mac

- Ollama runs from the app at `127.0.0.1:11434`, and models stay in `~/.ollama/models`.
  They aren't downloaded again and aren't stored in the Actions cache.
- `.github/actions/solaceo-prep` clears the kernel folder and the Solaceo AI checkout left
  by the previous job, so each run starts as clean as a fresh hosted runner. It also adds a
  `timeout` command, which macOS lacks.
- Torch comes from PyPI on the Mac. The CPU-only wheel index is used on Linux only.
- One Mac runs one job at a time. Matrix jobs, like the distill workflow's eight routes,
  run one after another.

## Tests

`Solaceo tests` runs `pytest` on every pull request and push to main. It runs **only** on
the self-hosted runner and is skipped while `SOLACEO_RUNS_ON` is unset, so it never uses
hosted minutes. Without any Actions at all: `bash scripts/mac/run_ci_local.sh`.

## Hosted minutes, if you stay on hosted runners

The neural page used to rebuild every hour, which came to 24 billed runs a day. It now
rebuilds every 6 hours, and still right away on every push to main or to the results branch.
The other schedules are unchanged: the loop every 8 hours and the daily round once a day.

## A caveat

GitHub announced a per-minute platform charge for self-hosted runners in private repos,
counted against the plan's included minutes, then postponed it. If it ever starts,
self-hosted jobs may count against the same quota. The scripts in `scripts/mac/` (tests,
candidate eval, training data) run with no Actions at all and are the fallback.

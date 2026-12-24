# Running tests and evaluations on Modal

Standing rule (Aiden, 2026-12-13): every test and evaluation runs on Modal, not on the Mac and not
on GitHub Actions. Use the always-on CI below; `scripts/run_on_modal.sh` is only for a manual run.

## Always-on CI (nothing runs on the Mac)

`scripts/modal/solaceo_ci.py` is deployed once and then runs by itself on Modal:

- Every 5 minutes it tests the head commit of main and of every open PR that has no `modal/tests`
  status yet, and posts the result as that status (with the failing log as a PR comment).
- A PR comment from Aiden's account starting with `/modal` starts a GPU run and pushes the results
  to a `solaceo-results/modal-*` branch, then replies on the PR:
  - `/modal ensemble [sets=a,b] [traffic=c,d] [judge_all=1]`
  - `/modal candidate [planner=...] [dataset=...] [prompt=p3] [model=qwen3:8b]`
  - `/modal distill [writer=gemma3:4b] [model=qwen3:8b]`: new training data, then the pathway router retrained on it
  - `/modal run [prompt=p3] python scripts/<script>.py <args>` or `python -m solaceo_autonomous.<module> <args>`
  Claude threads post these comments too (they comment with Aiden's GitHub login).
- Every day at 03:17 UTC it runs the autonomy loop (`loop`, T4): 3 governed cycles on main with the
  offline planner, recorded on the rolling `autonomous-results` branch and its PR. It does the same
  steps as the old `solaceo-continuous` workflow (`scripts/modal/loop_cycle.sh`), with the same
  settings file, `config/solaceo-loop.env`. To pause it, add `SOLACEO_KILL_SWITCH=on` to that file in a PR.
  To run it once now: `python3 -m modal run scripts/modal/solaceo_ci.py --run-loop`.
- When the inventor plateaus on the configured dataset before completing a cycle ("A human should add data
  or a new idea"), the loop tries the next dataset in `config/solaceo-loop-queue.tsv` that same run
  (`src/solaceo_autonomous/loop_queue.py`): development sets only, held-back scores on exposed sets only.
  Since 2026-12-22 every other recipe comes from a systematic search (`src/solaceo_autonomous/recipe_search.py`),
  a dataset too small to show a gain is skipped at once, and an old plateau only counts after the search's
  opening recipes were tried there. Results: `docs/reports/loop-ideas-20261222/`.
  That file is the human "add data" step made ahead of time; when every entry has plateaued the loop stops
  for a human as before. Cycles completed before a stop are now recorded (exit 5) instead of dropped.
- Every minute it checks whether the public neural page needs rebuilding, and if so rebuilds it, with an
  offline Conversation lab run when Solaceo AI's `main` moved. See `docs/NEURAL_PAGE.md`.
- If the loop records nothing for 24 hours, the poller opens an issue titled "Autonomy loop: no
  recorded cycle for 24 hours" with the last run's log. The issue closes itself after the next good run.

One-time setup (about a minute; the only step on the Mac, and it does no heavy work):

1. Create a fine-grained GitHub token at https://github.com/settings/personal-access-tokens/new:
   repository access *Only select repositories*: `solaceo-autonomous` and `solaceo-bedrock-prototype`.
   Permissions: Contents read and write, Commit statuses read and write, Pull requests read and write,
   Issues read and write. Expiry: 90 days.
2. In Terminal: `python3 -m modal secret create solaceo-github GITHUB_TOKEN=<paste the token>`
3. In a checkout of this repo: `python3 -m modal deploy scripts/modal/solaceo_ci.py`

The tests run on an image with Playwright 1.56 and Chromium (`test_image`), for `tests/test_web_records.py`. Without them those tests are skipped and
coverage falls below its floor. A change to `solaceo_ci.py` only takes effect after step 3 is done again.

To stop it: `python3 -m modal app stop solaceo-ci`.


GitHub Actions minutes for this private repository ran out in December 2026. Modal runs the same
work in the cloud, billed per second, with $30 of free credit a month on the Starter plan
(checked 2026-12-12: CPU about $0.05 per core-hour, T4 GPU about $0.54 an hour).

| Task | Command | Hardware | Rough cost |
|---|---|---|---|
| Unit tests and coverage floors | `bash scripts/run_on_modal.sh tests` | 2 CPU | under 1 cent |
| One governed candidate cycle | `bash scripts/run_on_modal.sh candidate` | T4 GPU | 10-40 cents |
| Safety ensemble report | `bash scripts/run_on_modal.sh ensemble` | T4 GPU | 20-60 cents |
| Targeted red-team drafts | `bash scripts/run_on_modal.sh redteam` | T4 GPU | varies with generation and model download |

On a GPU the 8B judge answers in about a second instead of 10-20 seconds on CPU, so judge-heavy
runs that took an hour on a runner take minutes.

## First time

```bash
python3 -m pip install modal
python3 -m modal setup          # opens the browser: approve the login
bash scripts/run_on_modal.sh tests
```

The script runs from a checkout of this repo. It clones the pinned Solaceo AI router, uploads both
checkouts to Modal, and records evaluation results on a `solaceo-results/modal-*` branch. The
`redteam` task returns unregistered draft messages to the checkout and does not push a results
branch.

## Settings

`PLANNER`, `DATASET`, `JUDGE_MODEL`, `JUDGE_PROMPT`, `SETS` (comma-separated, for `ensemble`) and
`JUDGE_ALL=1` work as in `scripts/run_candidate_eval_mac.sh` and `scripts/run_ensemble_eval_mac.sh`.
The cycle's own rules apply unchanged: policy checks, sealed-set refusals, signing and recording.

Model weights (MiniLM, pinned by hash and verified at load) and Ollama models are cached in the
Modal volume `solaceo-cache`, so only the first run downloads them.

## What goes to Modal

Only this repository's code and synthetic development data, plus the router code. The manual
`redteam` task also sends its mechanism-only analysis artifact and any existing generated drafts;
its new drafts return unregistered to the local checkout. No user, member or clinical data is sent.
See `docs/governance/DATA_FLOW_MODAL.md`.

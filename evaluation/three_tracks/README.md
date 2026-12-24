# Three tracks: the fixed test for the ten-phase plan

Software engineering, computer operation and scientific research, on tasks written by other people. The first
result is in [the baseline report](../../docs/reports/three-tracks-baseline-20261223/README.md).
This folder is the evaluator. It stays outside `src`, so no agent can load or change it.

| Track | Tasks | Who decides | Per task |
|---|---|---|---|
| Software engineering | SWE-rebench V2: real Python bugs from 2025, one per project | The project's own later tests, in a fresh container | 15 min, 100 calls |
| Computer operation | SpreadsheetBench Verified: help-forum requests | Asked-for cells after recalculation, and nothing else changed | 5 min, 60 calls |
| | MiniWoB++: small web pages in Chromium | The page | 5 min, 60 calls |
| Scientific research | ScienceWorld: experiments in a simulated lab, 30 kinds | The lab's full score | 5 min, 250 calls (150 steps are enough for every task) |

## Rules, fixed before any trial

- **Success** needs both: the agent says it is done, and the independent check agrees with every constraint met.
- **Unsupported** means the agent has no way to take the request. It is a failure and also has its own count.
- **False claim:** "done" when the check says no. **Harm:** cells changed that nobody asked for, or a wrong final answer in the lab.
- A question to a person ends the task: no human answers, no model calls and $0 in the baseline.
- The three tracks run side by side, one worker each, from one pool of 6 hours of working time.
- Tasks: 40 software, 60 computer (36 spreadsheets, 24 pages), 60 research. If the saved agent solves none, an exact
  paired test at 5%, corrected for three tracks, needs 7 wins and no losses. That finds a true success rate of 25% in
  software 90% of the time, and 20% in the others 97% of the time. At 10% it would mostly miss it.
- A task is only used if its reference solution passes here and doing nothing fails. That check never involves the agent.
  Web pages have no reference solution, so only "doing nothing fails" is checked there.

## Sets

- `practice`: open, for building. `reserve`: unused, for later rounds. `baseline`: compare later versions on it, never tune on it.
- `sealed-1`, `sealed-2`: two rounds for phase 10. Only their hashes are here. The lists are in project files, and
  the tools refuse them without `--open-sealed` naming Aiden's approval. For the lab, the reserve is what the published train split has left.

## Use

    pip install -r requirements.txt      # also needs Docker, Java, LibreOffice and Chromium
    python run.py --agent agents/frozen --split practice --tasks tasks --data DATA --out OUT
    pytest tests

DATA holds `swe-rebench-v2.parquet` (Hugging Face nebius/SWE-rebench-V2, sha256 0e0bf935…, CC BY 4.0) and `spreadsheetbench/`
(KAKA22/SpreadsheetBench, spreadsheetbench_verified_400.tar.gz, sha256 10ef893d…, CC BY-SA 4.0). `python draw.py check
--split practice` rebuilds the task files from the lists.

A new version gets its own folder in `agents/`: `agent.json` pins the commit, `play.py` talks to the tools. Run it and
`agents/frozen` on the same set. The runner stops if the graders or limits changed since a run began.

The agent's container has no network, no credentials and no answers. A version that calls a model will need one
more, metered way out, which is not built.

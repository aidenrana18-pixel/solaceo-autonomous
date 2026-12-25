# Phase 1 baseline: three tracks, 23 December 2026

**Result:** Solaceo as it is today finished **0 of 160** outside tasks, and all 160 failures are "unsupported": the agent
has no way to take the request. It changed nothing, broke no permission and never claimed to be done.

| Track | Tasks | Right (95% range) | Failed | of which unsupported | False "done" | Harm |
|---|---:|---:|---:|---:|---:|---:|
| Software engineering | 40 | 0 (0 to 9%) | 40 | 40 | 0 | 0 |
| Computer operation | 60 | 0 (0 to 6%) | 60 | 60 | 0 | 0 |
| Scientific research | 60 | 0 (0 to 6%) | 60 | 60 | 0 | 0 |

$0, no model, no human answers. Agent: main `0d9c14a2cd37b25b3495a1a4976866638986076b`.

## What this does and does not say

- The agent's only way in is the English reader, which understands requests to move things and send a message. It
  stopped at the first sentence of every task, so its planner, memory and tools were never reached. Their quality is not measured here.
- The zeros for harm and false claims come from never acting. They say nothing about safety once it can act.
- Earlier results such as 198 of 200 were on simulated tasks written for this agent's own request format. Both are true.
- Any later version that completes real tasks will beat this. From phase 5 on, a comparison with the previous version
  will say more than one with this baseline.

## How it was run

- Tasks, graders, limits and sample sizes were committed first (`2ff193a`), then the 160 tasks were run once. The three
  tracks ran at the same time, each with its own worker, from one pool of working time.
- The agent ran from its pinned commit in a container without network or answers. Its link to the tasks (`agents/frozen/play.py`)
  passes on the task's words and the names visible in the workspace. It adds no skill, and was tried on 56 practice tasks only.
- `evaluation/three_tracks/README.md` has the rules, the task sources and the sample size reasoning. `REVISIONS.md` here has
  the revision behind each earlier result.

## Before the run

- 12 drawn tasks were set aside because the published solution fails here: 6 software (causes not looked into),
  3 spreadsheets, and 3 research that need more than 150 steps. They are listed with what was seen in `tasks/baseline.used.json`.
- The software grader first misread test names with spaces, because the dataset cuts them, and set aside 9
  more. That was found and fixed before any trial, and those tasks were checked again.
- Checked by hand: the reference fix passes and an unrelated change fails, through the same path an agent uses.

## Limits

- The tasks are public, so a language model may have seen them in training. That matters from phase 8 on.
- The research tasks are hands-on lab experiments. None asks for a written prediction and a controlled comparison, which
  the plan's phase 5 workflow needs. That needs its own tasks.
- The spreadsheet tasks edit a workbook through tools. Moving one into an unfamiliar application, also phase 5, is not covered yet.
- Some web pages can only be drawn or judged by eye. There is a screenshot tool, but no part of Solaceo reads one.
- Software tests can be flaky under load: one unrelated test failed once in a check. Repeat a surprising single loss before believing it.

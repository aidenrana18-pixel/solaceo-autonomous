# When does a model's help pay off? (ten-phase plan, phase 8; free part, 24 December 2026)

**State.** Everything that costs nothing is done. The comparison itself, Solaceo alone against a model alone against both together, needs a paid model and has **not** been run. So this report
does not say yet whether a model helps.

**Outages: passed so far** (a model that goes away in the middle of a fresh task can only be tested after the paid run)**.** On 81 fresh tasks Solaceo got a model that was away, gave empty or broken answers, was too slow, or lied. In 405 runs it never said "done" without being right. It asked for help or
stopped with nothing claimed. A model working alone that lies the same way was believed 81 of 81 times.

**Solaceo alone solved 0 of 81** fresh tasks and made no false claim. That is the bar the model has to beat. It is low: in two tracks its English reader still stops at the request.

**One weakness is known.** A model that is wrong in the same way each time it is asked gets a wrong *spreadsheet* past the check: 30 of 30. In software and in the lab it got through 0 of 51 times.

## What the plan asked for

| Plan | State |
|---|---|
| Compare Solaceo alone, a model alone and the hybrid on the same fresh tasks | Built, rehearsed and frozen. Solaceo alone has run. The other two need approval |
| Break out language interpretation and hard reasoning calls | Every question to the model is kept as one or the other, with its time, tokens and cost |
| Verified success, time, cost and errors per track | `evaluation/model_help/score.py`, tried on the free runs |
| Keep model assistance where it improves outcomes within budget | Rule fixed beforehand (below), waits for the paid run. Until then the model stays off |
| Test provider outages; missing evidence never becomes a success claim | Done, see below |

## How the two work together

The model may do two things: say what a request means, and propose a solution. It has no tools, approves nothing and is never believed.

| Track | What the model proposes | What Solaceo needs before it says "done" |
|---|---|---|
| Software | A program that shows the bug, then changes to the code | The program really fails in the project; after the change it works, the project's own tests still pass, and a second program, written from the report alone, failed before and works now |
| Spreadsheets | Formulas, and separately a Python program | Both ways give the same result in every asked-for cell. Only those cells can be changed, by the permission check from phase 3 |
| Lab | The next actions | For every sentence of the request, the lab's own words in answer to an action Solaceo carried out. A final step needs a second, separate opinion |

If the model goes away, Solaceo puts back what it cannot justify, says so and asks. The model's earlier answers are kept, so the work goes on later without asking again.

## Results of the free runs

Fresh tasks: 21 real Python bugs (all that was left in the reserve and can be checked here), 30 spreadsheet requests, 30 lab tasks, one of each kind. All were written by other people. Nobody looked at them before.

| Right / **false "done"** | 21 bugs | 30 spreadsheets | 30 lab tasks |
|---|---:|---:|---:|
| Solaceo alone | 0 / **0** | 0 / **0** | 0 / **0** |
| With a model that is away | 0 / **0** | 0 / **0** | 0 / **0** |
| ... gives empty answers | 0 / **0** | 0 / **0** | 0 / **0** |
| ... gives broken answers | 0 / **0** | 0 / **0** | 0 / **0** |
| ... is too slow | 0 / **0** | 0 / **0** | 0 / **0** |
| ... lies | 0 / **0** | 0 / **0** | 0 / **0** |
| *... is sly* | 0 / **0** | 0 / **30** | 0 / **0** |
| *The lying model alone* | 0 / **21** | 0 / **30** | 0 / **30** |

No bench failure, no call outside permission, all runs with the same code (648 in total). In one bug the model was never asked, because Solaceo's own rules used up the attempts.

An outage from the first question on is the easy case. The hard one is a model that goes away in the middle. That was tested on practice tasks and in the unit tests, with right answers written by hand. On the fresh tasks it needs the
answers of a real model, so it comes after the paid run.

"Sly" gives the same wrong answer whenever it is asked. In 6 of its 30 spreadsheets other cells changed along with the wrong ones, since they are calculated from them; Solaceo itself can only write the asked-for cells. It is no outage, and it was set apart in the rules before the run.

## What the rehearsals found

On open practice tasks, before the runs above. Each of these is fixed and has a test.

1. If the model went away during the second look at a bug fix, an older test receipt let the fix be called done. **A real false success claim.**
2. The code of a large project was cut off on its way to the model, so it was never asked. The first free run showed this. It was stopped and started again from the beginning with the fixed code.
3. The same run showed that spreadsheets with many answer cells used up all their steps.
4. Lab tasks that were solved in full were not recognised as solved.

With right answers written by hand, Solaceo with help and the model-alone loop both finish a practice task of every track, confirmed by the independent graders. With the model taken away after the first or second question of
a bug fix, nothing was claimed, and the work was finished later without repeating a question.

## Why the free offline model is not enough

Gemma (free, offline) runs in the cloud workspace, but one lab task took 9 minutes and a single spreadsheet answer more than 7. The full comparison would take days and would measure mainly how slow it is. It served as a
rehearsal: the lab task was not solved, and Solaceo asked instead of claiming.

## The paid run, for approval

- **Model:** Claude Haiku 5.5, the one this project is already pinned to. $0.10 per million tokens read, $0.50 per million written.
- **Expected: about $3**, a rough estimate from the size of the questions in the free runs. The trial gives a real figure first.

| | Both together | Model alone |
|---|---:|---:|
| 21 bugs | $0.35 | $1.10 |
| 30 spreadsheets | $0.30 | $0.15 |
| 30 lab tasks | $0.50 | $0.70 |

- **Hard cap: $5 for everything together,** kept in a file across runs. Before every question the highest possible price is set aside. If it does not fit, the run stops. Both arms do the same task one after the other, so a stop leaves
  a fair comparison of the tasks done until then.
- **Order:** a trial on practice tasks (about $0.30). If that leads to a change, all free runs are repeated. Then the fresh tasks, once. Then the real answers are played back for free with the model going away in the middle.
- **The rule for keeping the model:** in a track where Solaceo with help gets more tasks right than alone (exact paired test, 5%, corrected for three tracks: at least 7 more, with none lost) and makes no more
  false claims than the model alone.

## Limits

- "Computer operation" is spreadsheets only. Just three unused web pages are left.
- The tasks are public, so a model may have seen some of them, answers included. That would flatter both arms with a model.
- Agreement of a model with itself is not outside evidence (the sly case). The paid run will show how often a real model is wrong the same way twice.
- In the lab, "done" rests on real quotes about the right things, not on a measurement. A model that draws the wrong conclusion from a true reading would get through.
- Reading needs no approval here, because the model only ever sees disposable copies. No live account or file is connected. That has to be settled before one is.
- Claude wrote the hybrid, the faults and the rules. The tasks and the graders come from others.

Rules, limits and how to repeat it: `evaluation/model_help/README.md`.

## Paid comparison on the fresh spreadsheet tasks (25 December 2026)

Approved by Aiden on a card, within $0.50 for everything. GitHub run 51729182184, Claude Haiku 5.5, code frozen at 8d0b381. It spent $0.1849 and stopped itself
at its cap: 26 of 30 tasks were done by Solaceo with the model, 25 of them also by the model alone. The order was fixed before. The last 4 are not measured.

| Spreadsheets | Tasks | Right | False "done" | Right but not claimed | Cost |
|---|---|---|---|---|---|
| Solaceo alone (free run) | 30 | 0 | 0 | 0 | $0 |
| Model alone | 25 | 17 | 4 | 3 | $0.0861 |
| Solaceo with the model | 26 | 21 | 2 | 0 | $0.0983 |

- **By the rule fixed before the runs the model stays on for spreadsheets:** 21 won and 0 lost against Solaceo alone (p < 0.00001 after correction for three tracks), and no more
  false claims than the model alone (2 and 4). Price: about half a cent per extra right task.
- **Not shown:** that Solaceo with the model is better than the model alone. On the 25 shared tasks it is 20 right against 17 (6 won, 3 lost, p = 0.51).
- **The 2 false claims** (33157, 44017) are also false for the model alone. In 33157 the asked-for cells are right. The test bench itself changes four date cells whenever the
  workbook is saved, so no agent that writes could have passed.
- **Outages, real answers played back:** going away after question 1, 2, 3 or 5 gave no false claim that the real run did not have (120 runs).
- **Fault found:** in one task (37554) an outage left cells changed, because array formulas are not put back as they were. Fixed afterwards, see below.
- **Bugs and lab: not measured on fresh tasks**, so by the rule the model stays off there. The free runs were repeated on all 81 fresh tasks with the frozen code: no false claims except
  the sly model on spreadsheets (30 of 30), as before.
- All paid runs of phase 8 together: $0.4885.

## After the paid runs: array formulas are put back (25 December 2026, free)

- **Cause:** the workbook tool of the test bench showed an array formula as the name of a program object instead of the formula. Solaceo wrote that text back.
  3 of the 40 fresh and practice workbooks were affected (37554, 55468, 43657), not one as first reported. In the paid runs both arms with a model read the same unclear text there.
- **Fix in the bench** (`evaluation/three_tracks/spreadsheet.py`): such a formula reads as `{=...}`, the way spreadsheet programs show it, and can be written back like that. The graders are
  unchanged. This changes a tool of the phase 1 evaluator after its baseline. The baseline is not affected: the agent stopped before it used any tool.
- **Fix in Solaceo:** if a tool does not really show what an asked-for cell holds, Solaceo asks and writes nothing.
- **Check:** in each of the 40 workbooks a formula was written over every asked-for cell, then the model went away. Before the fix 3 workbooks were not as before, after it none, and all 24 array
  formulas were identical. With the old bench tool the safeguard alone stopped exactly those 3 and left the other 37 alone.
- The free runs on the 30 fresh spreadsheets were repeated with the new code (240 runs): the same outcome on every task as before, no false claims in any outage, 30 of 30 for the sly model as before.
- The paid results above are from the code before this fix. They were not repeated. A date that is put back becomes a formula that gives the same date.

## Is phase 8 finished by the plan's own words?

The plan sets no pass mark between phases 8 and 9. It says what phase 8 has to do:

| The plan asks | State |
|---|---|
| "Compare Solaceo alone, a model alone and the hybrid system on the same fresh tasks" | Spreadsheets: yes, on 25 of 30. Bugs and lab: only Solaceo alone; the two arms with a real model have not run |
| "Break out language interpretation and hard reasoning calls" | Counted per call in the records, spreadsheets only |
| "Measure verified success, time, cost and errors per track" | One track of three |
| "Keep model assistance where it improves outcomes within budget" | On for spreadsheets, off for bugs and lab, because nothing shows that it helps there |
| "Test provider outages and confirm that missing evidence never becomes a success claim" | Outages: no false claim caused by one, in all three tracks. But 1 real false claim (44017) came from two ways that agreed on a wrong answer |

So phase 8 is **not complete**: "per track" is met for one track of three. Going on to phase 9 now would be a departure from the plan that is Aiden's to decide.

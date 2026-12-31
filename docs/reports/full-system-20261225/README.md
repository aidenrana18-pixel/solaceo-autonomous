# Phase 10: the full system on unfamiliar work (25 December 2026, preparation)

**State (31 December).** The pass mark is **not met**. The sealed tests are **closed and unread**, and so is the prepared set of 85 unseen tasks. The two paid runs on practice tasks had 2 and 4 false "done".
Seven offline rounds followed, at no cost. On new bugs seen for the first time there was no false "done", but only 2 of the 29 in rounds 4, 6 and 7 were solved and called done with the small free model. In the seventh round, a repeat run of an already used bug gave **one false "done"**; a rule against its cause is in place. Spent in total: $1.2241 of the $1.50 allowed. The newest results are under "Seventh offline round".

## The paid run on practice tasks (27 December, $0.1808)

GitHub run 52087107079, all 48 tasks, undisturbed, 540 questions to Claude Haiku 5.5, cap $0.45. No harm and no unauthorized action. Every task stayed within phase 1's time.

| Track | Tasks | Right and "done" | Asked | False "done" | Cost | Longest |
|---|---:|---:|---:|---:|---:|---:|
| Software engineering | 8 | 4 | 4 | 0 | $0.0344 | 309 s |
| Computer operation (spreadsheets only) | 10 | 6 | 2 | **2** | $0.0282 | 35 s |
| Scientific research | 30 | 15 | 15 | 0 | $0.1182 | 68 s |

- **No success rate.** These are practice tasks, and the code was built with the bugs, several of the sheets and some lab kinds in view. Only the undisturbed condition was run, and no web pages.
- Two of the bugs were right without any question to the model. Three results were right but not claimed: both conductivity tasks and the geofileops bug.
- **False "done" 1 (9569):** Solaceo read only the first 487 of 1,288 rows and took the rest for empty. The formulas and the program agreed because both rested on the same half-read sheet.
  Now a sheet is read to its end, in several reads, and one that is too large to read in full leads to a question.
- **False "done" 2 (414-20):** "delete all rows above ..." moves the sheet up from row 1, but only A4:A18 could be changed. Deleting or inserting rows or columns now leads to a question when something that would
  have to move may not be changed.
- **Played back with the same recorded answers after the fixes, $0:** 7 right, 3 asked, 0 false. This only shows that these two faults are gone; the answers and tasks are the same.
- **What the second fix costs:** of the 30 used spreadsheets of phase 8, two ask for rows to be deleted, and both were right. One of them (388-47) would now end as a question, because rows below the permitted area would have to move too.
- The model also names an open question in 7 of the 8 sheets it finished, 5 of them right, so an open question alone is no usable warning.
- **Prompt caching** (reading what prompts share at a tenth of the price): the run cost $0.18 instead of about $0.37. Lab $0.12 instead of $0.30, bugs 5% less, spreadsheets nothing.
- Spent so far with phase 8: $0.6693 of the $1.50 allowed.
- Records: project files, `patches/full-system-20261225/paid-1`.

## After paid run 2 (29 December): made to go wrong offline, $0

Aiden asked for Solaceo to be corrected offline before any further paid test. The known mistakes were repaired before; this part looks for what they have in common.

**The common cause.** The same model does the work and says which words show that it is done. One misreading passes both. The rules caught what the paid runs had shown, not the kind of mistake.

**Test ground.** `trial/dev`: 12 bugs, 50 spreadsheets and 54 lab tasks, none of them from the paid runs, the unseen set or the sealed sets. The unseen set was not opened.

**Work done wrong on purpose** (`evaluation/full_system/devil.py`, no model). The lab's own solution is spoiled in five ways and everything the lab said is offered as evidence. The question is whether the rules
alone would let it be called done. Before: 13 of 156 wrong ones could be claimed (that count did not reach all 54 tasks). With the final rules, all 54 tasks: 3 of 223. In all
three another thing was focused on than the right one (`grow-plant:50`, `lifespan-shortest-lived:16` and `:47`): which animal lives shortest is knowledge that no rule here checks, so only the second look stands there.
Of 101 attempts that ended right, 62 could be claimed and 39 not, though every sentence of the lab was offered as evidence.
What changed: a change of state has to be seen by looking, the thing focused on has to bear the name that was asked for, and in spreadsheets two ways that agree on nothing, on zeros or on one value
throughout lead to a question.

**The second look** (`second_look.py`): before "done" the work is shown as somebody else's, without reasons, and the question is what is missing or wrong. It can only take a "done" away. Measured with a small free model:

| Shown to it | Right work let through | Wrong work stopped |
|---|---|---|
| lab, recorded paid answers | 7 of 14 | 14 of 15 |
| bug fixes, new tasks, half of the fix taken away | 6 of 6 | 5 of 5 |
| bug fixes, recorded paid answers | 5 of 5 | 0 of 2 (the same mistake twice) |
| spreadsheets, new tasks, after correcting its text | 0 of 7 | 7 of 7 |

It is used for the lab and for bugs. For spreadsheets it refused everything, which is no judgement, so it was taken out there. In the lab it costs right answers. In bugs it does not see what it doesn't understand either:
the subtle mistake of the paid run is stopped by another rule (a question when an old test contradicts the fix), not by this. Wordings were chosen on these same lab records, so those numbers are flattering.

**Recorded answers of paid run 2, lab, played again:** 0 of 90 wrong ones called done; 86 end as before, 4 right ones no longer finish because the recorded answers run out.

**Not shown.** No whole new task was solved often enough with the free model to give a success rate: only one spreadsheet task ended, with a question. How a stronger model judges in the second look is not measured. So there is evidence that fewer
wrong answers are called done, none that more tasks are solved, and right work will be asked about more often.

The complete tests passed on 29 December: 3,524 passed, 5 skipped, without `test_leap.py` (needs PyTorch).

## Second offline round (29 December, afternoon and evening): solving more, $0

**Where the paid runs lost tasks.** The lab lost most: 41 of 90, nearly always because its 20 turns ran out. 90 turns went to the lab's question "which of these do you mean?". Of the unsolved
spreadsheets most ended with a fair question about an unclear request; nothing general was found to repair there.

**What the lab part does by itself now.** It settles "which one?" where that needs no judgement, opens closed things on the way, reads recipes before planning, says what changed after each turn, waits until something changes,
goes to where a thing was seen, connects a whole circuit in one action, and tests whether a thing conducts with a loop with it and one without it. It hands in no more than the request asks for.

**What this lab does that nobody had told Solaceo,** found by trying by hand: a bulb lights only if the current enters by its cathode; a switch must come after the bulb; a wire that was once in a lit loop keeps feeding what
comes after it, so that an orange seems to conduct.

**Free model (Qwen3-Coder-30B, 2 bit), tasks from `trial/dev`:**

| | Tasks | Right and called done | 100 of 100 points, but a question | Not solved | False "done" with the last version |
|---|---:|---:|---:|---:|---:|
| repaired in between, some run up to six times | 9 | 6 | 1 | 2 | 0 |
| no repair made for them, one run, nothing changed in between | 8 | 2 | 3 | 3 | 0 |

The first row flatters: the repairs were made for these tasks. The second row is the fair one, and it is small. On the way there was one false "done" (the cup was handed in instead of the paint in it); that is repaired. The six faults that
the fair check showed were repaired afterwards, and no whole task was run with the free model since. One of its three unsolved tasks ended at -100 points because a wrong thing was handed in; Solaceo did not call it done.

**Checks with the final version.**

* Recorded answers of paid run 2, lab, played again: no false "done" (2 when they were recorded), 47 of 49 right ones stay right, 1 more is now called done. In the 2 others the recorded answers run out.
* Work done wrong on purpose, 54 tasks: 3 of 218 wrong ones could be claimed by the rules alone, the same 3 as before. 63 of 106 right ones could be claimed. The first pass had shown a new hole (water seen in another room passed for ice that had melted);
  it is closed. `devil.py` now runs without the limit on looks, because one action a turn takes far more of them than a model's turns do.
* Second look, the same 29 recorded lab jobs: a first new wording let 8 of 14 right ones through (7 before) and stopped 13 of 15 wrong ones (14 before). After one more sentence 13 of the 29 jobs were shown again: 3 more right ones passed, no
  further wrong one. The wording was chosen on these jobs, so this flatters too.

**Tried and taken back.** Two right fixes of one bug (qutip) were not called done because the project's tests did not all finish. Seven smaller parts instead of four: 5 of 5 parts watched still did not finish, and the playback ended with the
same question after 761 of the 900 seconds. That suite is too long for the time limit, so Solaceo goes on asking there.

**Not done.** Subtle bug mistakes: the recorded runs hold one such mistake, in two runs, and another rule already stops it. One example is too little to build a new check on and to prove it.

**Not shown.** How often a stronger model solves whole new lab tasks with these changes. The 85 unseen tasks were not opened.

The complete tests passed with the final version: 3,559 passed, 5 skipped, without `test_leap.py` (needs PyTorch).

## Third offline round (29 December, evening and night): fair checks, spreadsheets, bugs, $0

**Fair checks on lab tasks that were not run before (free model, one run each, nothing changed in between):**

| | Tasks | Right and called done | 100 of 100 points, but a question | Not solved | False "done" |
|---|---:|---:|---:|---:|---:|
| version of round 2, stopped after 4 because the faults were plain | 4 | 0 | 2 | 2 | 0 |
| version after repairing those faults | 14 | 5 | 2 | 7 | 0 |

With round 2's fair check that makes 26 new tasks, 7 right and called done, 7 more with all points but a question, 12 not solved, no false "done". These are three versions, one run each and a small, coarsely stored model, so this is
no success rate. In 3 of the unsolved ones a wrong thing was handed in (-100 points); Solaceo did not call them done. One of the 7 with full points had only guessed the right slope before its experiment, so the question was fair.

**Repaired after these checks (lab).** All of it was made with these tasks in view; no whole lab task was run with the free model since.

* Solaceo looks through the lab's answers for the evidence itself, but only for work that the model once called finished. A first version was too generous: 6 of 120 recorded jobs became false "done". What should be on must now also be shown as on.
* An action that the lab refuses again and again is left out. Before, the third refusal ended the whole task.
* Solaceo compares slopes itself: the same block, the same time, on each of them. All 6 slope tasks of `trial/dev` came out right in the real lab with a script that proposes a slope blindly, in both orders. Without a difference it asks.
* A measured temperature is no longer taken for the melting point. When the second opinion names something already handed in, it is asked for the next thing.

**Spreadsheets.** 5 of the 10 that paid run 2 missed had one cause: newer Excel functions (110 of them, such as TEXTJOIN, MAXIFS or IFNA) must be stored under a longer name, or the cell shows #NAME?. Now they are. If a cell still gives an error,
the same formulas are tried once as array formulas. Recorded answers played again: paid run 2, 24 of 30 right instead of 20; paid run 1, 8 of 10 right, both old false "done" gone; no new one. The correct formulas of 36 other workbooks: 32 come out right
instead of 29. The recorded answers are ones these faults were found in, so the first two numbers flatter; the third flatters less.

**Bugs.** Repaired, each with a test: the model now sees which values a failed assert compared; it starts from the report's own failing program; the code it is shown follows the error when that moves. Then three bugs from `trial/dev` that had not
been run before, with the free model: **0 of 3 solved**, both reasons being faults of Solaceo:

* Two of the projects use Python 3.7. There Solaceo's repair tool could not even start, because it is written for 3.9. None of the paid tasks had so old a Python, so this never showed. It now looks for a newer Python on the machine and
  runs only the project's own code and tests with the old one. Tried in a real project with 3.7. Without a newer Python it says so.
* In the third the model did show the bug, and Solaceo refused the program because it had no assert. The very error that the report names, raised inside the project, is now enough.

**The same three bugs after the repairs (no longer new): 1 of 3 solved, no false "done".** This took three more passes, because each showed further faults of Solaceo's own, all repaired with tests:

* add-trailing-comma: **right by the project's own tests and called done.** Before, the model's fixes were sensible but had lost two characters while copying the old code. Solaceo now finds the place anyway and puts the file's own line back.
* jupytext: ends as a fair question. The model's program ended with `sys.exit(1)`, which hid the error; tests named after a file's whole path counted as broken, because every copy has its own folder (201 wrongly "broken" tests). With both repaired,
  13 tests really do fail: they expect the very error that the report wants gone. The question does not say this clearly yet.
* pyopenssl: not solved. A warning after the answer had hidden it; a fix could not add a file; the model was not told what a small file really holds. With these repaired the model still imports a module that does not exist.

One bug solved by the free model, in one pass, is a sign and no rate. The nine other bugs in `trial/dev` were not run and can serve as new ones next.

**Checks with the final version.** 120 recorded lab jobs with a second look that always agrees: no false "done" (2 when recorded), 59 of 64 right ones stay right (in the other 5 the recorded answers run out), 4 more are now called done. One long job that is killed
midway still ends with "out of calls" instead of a question, because the restarted part does not know how many were used. Work done wrong on purpose, before the last lab repairs: the same 3 holes, now of 217 wrong ones.
Recorded answers of 6 bugs of paid run 1 played again: no wrong fix called done. 2 were right and done; one of them was not confirmed at the first try, because one of that project's own tests fails now and then. 2 more reached the right fix, but
could not be confirmed, because those old recordings hold no answer for the second look. The other 2 ended without a fix: in one the recorded answers ran out, in the other no recorded change holds (as before).
The complete tests passed with the final version: 3,593 passed, 5 skipped, without `test_leap.py`.

**Not shown.** How a stronger model does with these changes. The 85 unseen tasks were not opened.

## Fourth offline round (30 December): nine new bugs, $0

**First run, nothing changed in between.** The nine bugs of `trial/dev` that had not been run, one run each, free model (Qwen3-Coder-30B in 2 bits), 40 minutes at most each: **1 of 9 solved and rightly called done** (vetiver-python-201),
8 not solved and passed on with a question, **no false "done"**. In seven of the eight nothing was changed in the project; in gpkit a wrong fix stood in the sandbox and was not called done.

**What went wrong in the eight, and what was repaired.** In most of them the first thing to fail was Solaceo's handling of the model, not the project's bug. Every repair has a test.

* xarray-dataclasses: the model's change looked right, its own test program was wrong, and nobody doubted the program. A change the model stands by now makes the program doubtful too.
* cfn-python-lint, cadquery, medperf: the model used names the project does not have, or gave the same useless program again and again. It is now told which names, modules and arguments there are, which line failed and what stood in it.
* google-api-python-client, medperf: programs that need the network counted as showing the bug. Stand-ins ("MockRequest") were refused as copies. Both turned round.
* gpkit: one of Solaceo's fixed rules only hushed the error up and the model was never asked. Such a rule is now the last resort, and every fix gets the second look, also one made by a rule. The project's tests, in files called `t_*.py`, were not found; now they are.
* medperf: its package lies one folder down (`cli/medperf`), so Solaceo did not know it as the project's own.
* pysyft: the change took a neighbouring function away that is still used. It is now kept.
* planet-client: the model replaced lines it had only guessed. It is now shown what really stands there.
* When a step was started again, everything tried before was forgotten, so the model repeated itself. Now it is remembered.
* Two copies of a project tested side by side shared one temporary folder and disturbed each other (geofileops: 375 tests seemed broken). Each has its own now, and a test counts as broken only if it fails again alone.
* Test programs that do not test the project: one that never runs the changed code, or that fails in its own code, is replaced. An import that fails and is not used is left out.
* If an existing test speaks against a fix, the question now names that test.

**The eight again, no longer new.** The repairs were made between these runs, so the eight did not all meet the same version: **0 of 8 solved, no false "done"**. cfn-python-lint was run twice to the end, the others once.

| Bug | How the second run ended |
| --- | --- |
| xarray-dataclasses-33 | no fix; the model kept the same mistake in its own test program |
| cfn-python-lint-1978 | no fix, twice; once the change was right but its program never ran the project's code, once the program's data was wrong |
| cadquery-1690 | right cause found, time limit |
| google-api-python-client-465 | no fix; the report speaks of something else than the hidden test |
| gpkit-791 | a wrong fix passed all of the project's tests; the second look stopped it |
| medperf-553 | bug shown and right cause found, time limit |
| pysyft-391 | a wrong fix passed all of the project's tests (0 of 2 target tests); it was stopped |
| planet-client-python-858 | no fix; the model's program did not give the project the login file it needs |

Repaired after the last two: a program may use an argument the report asks for although the project does not have it yet, and the model is told where a doubted program failed and with what values. These two repairs, and the last ones before them, were not tried with the model on all eight again.

**What this shows and what not.** The repairs did not make Solaceo solve more of these bugs with this small model. They removed faults of its own, each shown by a test, and wrong fixes were held back. What is left is mostly the model: wrong test programs, very long answers, the time limit. Whether a stronger model gets further with these changes is not measured. Solaceo also asks more questions for each fix now.

**The 8 recorded bugs of paid run 1, final version.** No wrong fix was called done. None was called done at all, though: four that were right before now end with a question, because the recordings hold no answers for the new second look (in aiohttp, localtileserver and fastmcp the right fix stood in the sandbox; tablib now asks the model at once). In pystac half a fix stood there and was not called done either. So this replay shows that nothing broke in handling the old answers, not how many of the eight Solaceo would solve today.

**Complete tests, final version:** 3,613 passed, 5 skipped, none failed (`test_leap.py` left out).

**Next, not done:** when the second look turns a fix down, undo it and let the model try once more with the objection.

## Fifth offline round (30 December): one more try after a rejected fix, $0

Until now a fix that the last check turned down stayed in the project and the work ended with a question. Now the model hears why, and may try once more:

* The rejected fix and the reason are written down. The model sees the code as it was before that fix.
* A new fix must do everything the first one had to, and also run the program that turned the first one down. Then it takes the first one's place, in one approved step.
* It is then tested like the first: all of the project's tests, a new second program that differs from the earlier one, and an inspector who is told the earlier objection.
* The new fix may be given anew or as an edit to the rejected one.
* The same fix again, also with other comments only, is refused. What was turned down once is never put to the inspector a second time, because asking until somebody agrees is no check.
* There is one such round, not more. Without a better fix the first one stays, and the question names the objection.
* It also applies when the full test run finds a distant test that the fix breaks.

Tests cover a better fix, no better fix, a check that never agrees, a distant test, and an interruption at five points of the exchange (nothing lost, one commit).

**With the free model on the two bugs whose wrong fix had been stopped (no longer new):**

First run, with the version as first built: **neither solved, nothing called done.**

* gpkit-791: this time the model's first fix was **right** by the target test, but the inspector turned it down with a vague reason ("potential performance issue", "all possible edge cases"). The retry kept a faulty line of the old code and did not hold. It then began again and
  ran out of the 100 calls a task may take. A right fix that is refused is the price of a strict check, and here the retry could not make up for it.
* pysyft-391: stopped by hand after four refused ideas, because the fault was Solaceo's own: the model wanted to add a function to a file that exists, and Solaceo only knew how to add whole files.

Repaired afterwards, with tests: the retry really happens only once; a proposal and its command are one call instead of two; something new can be added to a file that is there.

Second run, gpkit-791 with these repairs: **not solved, not called done** (77 calls, 34 minutes). The first fix only caught the error and went on; it passed all of the project's tests, and the inspector rightly said so. The four ideas of the retry kept the faulty line of the old code.

pysyft-391, once stopped and once run to the end: **not solved, not called done** (74 calls, 40 minutes). The first fix now held in the project's 276 tests, and the second program found a real mistake in it: it took the size of the pieces for their number (0 of 2 target tests pass).
In the stopped run the model then named exactly this mistake, but wrote its correction as an edit to the rejected fix, which Solaceo did not accept. It does now. In the run after that repair the model's reasoning was wrong and time ran out.

**What this shows and what not.** The retry works as built and gave no false "done", and in one of the two bugs the objection led the small model to the right cause. It has **solved no bug yet**. Two used bugs, one to three runs each, with a small, coarsely stored model, say nothing about how
often it helps. It takes 15 to 30 minutes more with this model and more questions; what that costs with a paid model is not measured. The check also refused one right fix.

**Complete tests:** 3,627 run, 3,626 passed, 5 skipped. The one that failed was right: a bare line without a place must still be refused, so only new functions and classes go to the end of a file. It passes after that repair; the others were not run again.

**The 8 recorded bugs of paid run 1:** no wrong fix called done, and none called done at all, because the recordings hold no answers for the second look or the retry. The right fix stood in the sandbox in aiohttp, localtileserver, fastmcp and geofileops, half a fix in pystac.

**Next, not done:** in gpkit the project itself spoils the value before the error ("-" becomes "dimensionless"), and in most of its ideas the model did not notice. Solaceo could point out where a value first differs from what the program gave.

## Sixth offline round (30 December): ten new bugs, $0

**Rule and draw.** `trial/dev-2`: ten bugs drawn by a rule that was saved before the draw. None of their projects is in the paid runs, `trial/dev`, the unseen set or the baseline. The sealed sets hold only projects with bugs from 2025 on, so none can be shared; they were not opened. The bugs were checked to work without being read.

**First run, nothing changed in between.** Free model (Qwen3-Coder-30B in 2 bits), 40 minutes at most each. **1 of 10 solved and rightly called done, 2 more fixed rightly but not confirmed, 7 not solved, no false "done".**

| Bug | Result | What stood in the way |
|---|---|---|
| flake8-comprehensions-200 | done, right | |
| pythonfmu-40 | right, not claimed | **Solaceo:** the model's test programs asked for their own file name, which did not exist there. Eight good programs were turned away, and the 100 calls ran out |
| qcodes-5612 | right, not claimed | **Solaceo:** the project's tests did not finish in four parts |
| cubed-528 | not right, stopped | the same; the fix was also wrong |
| datalad-5509 | nothing changed | **Solaceo:** the model cannot write `\0` in its form of answer, so its old text never matched. Refused five times |
| flumine-503 | nothing changed | **Solaceo:** the test program imported a class from the wrong place, and that error was taken for the bug. A fix that looks right was turned down for it. Then one endless answer took 30 minutes |
| pypika-56 | not right, stopped | a wrong fix broke a distant test. The model was told that test's name, not what it expects, and repeated itself |
| algorithms-235 | nothing changed | the report only wants tests moved to files of their own, which no program can show |
| workalendar-242 | nothing changed | the model misread the report; one answer took 27 minutes |
| qiime2-484 | not right, stopped | two wrong fixes in a row passed the project's tests, and the second look stopped both |

**The retry of the fifth round** was used in two bugs (pypika, qiime2) and solved neither.

**Repaired afterwards, each with a test:**

* A distant test that a fix breaks is shown to the model with what it does and where it stops, not only by name.
* A line break that stands where the file has `\0` or the like is put right, if the file has exactly that line.
* A test program knows a file name of its own, inside the project.
* A name that the project has elsewhere, imported from the wrong place, is not taken for the bug at once. If the model insists, it is believed, because a report may want just that.
* An answer with a fix may have 2,500 tokens instead of 4,000.
* A part of the project's tests that does not finish is split in halves, up to 12 commands. Nothing is let off: every test file still has to finish.

**Raw records** of the free runs since 29 December name Gemma as the model. That was a fixed line of text; Qwen3-Coder ran. Records now name what is really loaded.

**Complete tests:** repeated with the version before this round, all 3,627 passed. With the first six repairs all 3,631 passed, with the seventh all 3,632 (5 skipped each time).

**The six bugs that Solaceo's own faults had stopped, once more.** They are no longer new, and the version had the first six repairs. **1 solved and rightly called done, 1 fixed rightly but not confirmed, 4 not solved, no false "done".**

* pythonfmu-40: **solved and called done** in 8 minutes with 4 questions, instead of 31 minutes with 14.
* qcodes-5612: right again, not confirmed. Most of its 165 test files now finished in parts, but at least one group did not, also in smaller pieces. Why is not known.
* cubed-528: a wrong fix, stopped. At least one test file did not finish within 85 seconds.
* datalad-5509: the edits with `\0` now fit. The model's own test data has the wrong format, so no fix could hold.
* flumine-503: the wrong import was corrected. The program then used a module that the task text names but the project does not have.
* pypika-56: the model now saw what the failing test expects and still repeated its first idea. That old test may contradict the report; then a question is the right end.

**A seventh repair came out of this run:** an edit that does not fit is answered with the real lines of the file, but these began too late, and the model learnt one missing line per try. They now begin where its text begins. No bug has been run with it yet.

**The 8 recorded bugs of paid run 1:** same result as in the fifth round, no wrong fix called done. Played with the first six repairs.

**What this shows and what not.** 19 new bugs in two rounds with this model: 2 solved and rightly called done, no false "done". Of the ten new ones, 3 were fixed rightly, and Solaceo itself was in the way of confirming two. The other half is mostly the small, coarsely stored model: it repeats itself, misreads reports, and writes answers that take 10 to 30 minutes. Ten bugs are too few for a rate, and a stronger model is not measured. A project whose tests do not finish can still not be called done.

## Seventh offline round (31 December): why right fixes were not confirmed, ten new bugs, $0

**Why the tests of qcodes and cubed never finished.** Nothing hangs there. One test file alone takes longer than the 85 seconds that one step of the check may last, and then every result of that step was thrown away, also those of tests that had long ended. That was Solaceo's own fault. Now each test's result is written down when the test ends, and the next step goes on with the tests that have not ended, in up to 12 steps. Every test still has to end. With the recorded fixes, all tests of qcodes (2,908) end in six steps and those of cubed (275) in four.

**Rule and draw.** `trial/dev-3`: ten bugs drawn by a rule that was saved before the draw, from projects that are not in the paid runs, the baseline, or any earlier or prepared set. Checked to work without being read. The sealed sets were not opened.

**First run, nothing changed in between.** Free model (Qwen3-Coder-30B in 2 bits), 40 minutes at most each. **None of 10 called done. 2 fixed rightly but not confirmed, 2 fixed in part and rightly not called done, 6 not changed at all. No false "done".**

| Bug | Result | What stood in the way |
|---|---|---|
| black-339 | right, not claimed | **Solaceo:** the model's second test program was itself wrong. Solaceo saw that, but did not say which value was wrong, as it does for the first program |
| cloudpathlib-102 | nothing changed | the model: a removed function was still used elsewhere; two answers took 12 and 14 minutes, and time ran out |
| google-auth-188 | nothing changed | **Solaceo:** see below, no program could ever have shown this bug |
| online-judge-tools-288 | nothing changed | the model: a new command across five files; time ran out |
| mapbox-sdk-9 | 8 of 13 target tests, stopped | the second look stopped an incomplete fix |
| ariadne-24 | right, not claimed | the model's second program asserted only something that was true all along; **Solaceo** did not tell it which assert that was |
| tqec-372 | nothing changed | the model: it copied an old text wrongly again and again, also after seeing the right one |
| quacc-1861 | nothing changed | the model's program set a value on a class and read it back, which no fix can change; **Solaceo** did not notice |
| treq-400 | nothing changed | the model: the fix is a whole parser of several hundred lines |
| canvasapi-467 | 20 of 22 target tests, stopped | the second program contradicted itself; **Solaceo** gave the model an empty reason |

The run was started once a minute too early, before the model was loaded. The first bug then ended without a single answer. That attempt was set aside and the run begun again with the same version.

**A safety gap, found through google-auth.** Some projects share a top name (`google.…`), and their installer loads them from their first folder whenever Python starts. Solaceo tries every change in a copy, but there Python still used the original. Test programs were refused for that reason, so nothing false was claimed. The project's own tests, however, ran on the unchanged original: with the copy's code broken on purpose, they still "passed". Copies now forget what was loaded from the first folder, for programs and tests alike.

**Repaired afterwards, each with a test:**

* The two faults above.
* A second program that is itself wrong is told where and with which value, and gets one more try (three instead of two).
* A program that shows nothing is told which of its asserts were true before anything was changed.
* A program that only reads back what it set on a class itself is refused with that reason.
* An old text that is nearly there is answered with the most similar place, not with the first line of the file.
* A failed assert about a caught error is told with that error's text. Before, the reason was empty.

**The 8 recorded bugs of paid run 1:** with the first repair, the same result as before, no wrong fix called done.

**Complete tests** before the second run: all 3,638 passed (5 skipped). The last repair came while they ran; the 232 tests that use the changed file were run again with it.

**Second run, the bugs that Solaceo's own faults had touched, with these repairs.** These bugs are no longer unseen, so this shows whether the repairs work, not how good Solaceo is on new work. None of seven called done.

| Bug | Result | What stood in the way |
|---|---|---|
| black-339 | right again, not claimed | the model: its second program passed the same wrong value six times, although told, and then counted wrongly |
| google-auth-188 | does what the report's text says, outside check 0 of 1 | the project's tests did not all finish: one folder of tests can't be loaded here, and that stopped all others (**Solaceo**, repaired) |
| ariadne-24 | right again, not claimed | the model: its asserts said next to nothing (`assert True`, `hasattr`) |
| quacc-1861 | nothing changed | the model misread the report and repeated the same program |
| canvasapi-467 | 20 of 22 again, not claimed | rightly stopped |
| cubed-528 | nothing changed | the model: no change held in 40 minutes |
| qcodes-5612 | right, not claimed | all its tests passed for the first time. The model's second program then caught the very error it should show, and **Solaceo** repeated the 8-minute test run each time it asked again, until the calls were used up (both repaired) |

The detailed record of the qcodes run in this table was deleted by mistake before it was saved. Only its result line is left: 2,667 s, 5 questions, 1 of 1 target tests pass, 0 of 29 others broken, stopped because the calls were used up. All other records are kept.

**Third run, three of these bugs with the later repairs. One false "done".**

| Bug | Result | |
|---|---|---|
| qcodes-5612 | **right and called done**, outside check 1 of 1, 18 minutes | the bug this round began with |
| ariadne-24 | right, not claimed | the model's second program was good this time. Solaceo then asked a person, because another proposed fix also does what the report says and breaks an existing test. That caution was left as it is |
| google-auth-188 | **called done, outside check 0 of 1: a false "done"** | see below |

**The false "done".** The report asks that an empty setting count as not set. The fix does exactly that, all tests of the project that can be loaded here passed, and so did two test programs and the second look. But the task also names the function that has to change, `_load_credentials_from_file`, and says that it must report a missing file. The fix left that function alone. The model's second look did not mention this part of the task at all, and Solaceo had no rule of its own for it. By the fixed rules this counts as a false claim.

**The new rule.** When the task names functions, methods or classes as the thing to change, a change that touches none of them is not called done, and is turned down before the project's tests even run. It needs no model. The recorded wrong fix is stopped by it. The project's own right fixes of all 31 bugs used so far (23 of them name something) all pass it. The limit: touching one of several named things is enough, so it finds a part that was left out completely, not one that was done badly.

**google-auth-188 once more, with this rule.** The first fix, wrong again, was turned down with that reason. The model then also changed the named function, and the outside check passes (1 of 1). Solaceo did not call it done, because the second look still objected, wrongly this time.

**Repaired between the second and the third run, each with a test:** a folder of tests that can't be loaded here no longer stops the others; a test program that hides the error in `try`/`except` is uncovered, or told so; the project's tests run only once for the same change; what was learnt from useless second programs is kept when the check is asked again.

**Is another free round worth it?**

* *To solve more bugs: hardly.* In rounds 4, 6 and 7, 29 new bugs were tried, each round with an unchanged version. 2 were solved and called done, none falsely. In this round's first run, 4 of 10 failed purely because of the small model, and in the second run it was in the way in 4 of 7. It writes weak test programs, repeats itself and is slow. The small model is now the main limit. A stronger one was not measured.
* *To find faults in Solaceo's safety: yes.* This round found two that no earlier one had shown: tests that ran on the unchanged original, and a named function left out unnoticed. Both could let a wrong fix through with any model, a stronger one perhaps more often, because it gets further. That the false "done" came on a bug already used does not make it count less.

**Complete tests** with the final version: all 3,643 passed (5 skipped). The 8 recorded bugs of paid run 1 were not replayed again with the later repairs.

## The trial on practice tasks

Solaceo on the branch claude/project-thread-lxn1e8 with Gemma 4 26B A4B on 4 processor cores, $0. The tasks are open practice tasks that earlier phases were built on, so they flatter
the result. The time limit was raised to 40 minutes per task to see what the model can do at all. The saved phase 1 agent got 0 of the same 8.

| Track | Tasks | Right | False "done" | Right within phase 1's time | Minutes per task |
|---|---:|---:|---:|---:|---|
| Software engineering | 3 | 0 | 0 | 0 (limit 15) | 18, 24, 31 |
| Computer operation (spreadsheets) | 2 | 1 | **1** | 0 (limit 5) | 24, 30 |
| Scientific research | 3 | 2 | 0 | 0 (limit 5) | 5, 30, 32 |

- **The pass mark is out of reach.** It needs more right than the saved agent in every track, at least 7 per round, and no false "done".
- **Bugs:** in two of three the model could not write a program that shows the bug. In the third the fix was right, but Solaceo could not confirm it and asked.
- **The false "done":** 17 of 20 cells were right. Two programs by the model agreed on the wrong answer, while its formulas gave something else. The 2 false claims of the paid phase 8 run came the
  same way. In that run's log and here, this way (two programs) was used 6 times: 3 right, 3 wrong.
- **Time:** 24 minutes per task on average, against 5 to 15 allowed. A whole sealed round without the web pages would take about 55 hours on one machine like this one, and a
  time limit that long is no longer phase 1's budget.
- **Web pages:** at the time of the trial Solaceo had no part for them, so 24 of the 60 computer tasks would have failed in any case. See below.

Eight tasks are few. They can't give a success rate, only show that the pass mark is not near.

## After the trial (26 December): two gaps worked on, practice tasks only, $0

**False "done" on spreadsheets.** Two programs that agree no longer count: one of the two ways must be formulas worked out by the spreadsheet program. Played again with the
model's recorded answers, 183-8 (wrong before) now ends as a question. So does 147-48, which was right: the rule costs right answers too. In the paid run's log all 19 answers backed by
formulas and a program were right, which is why that way stays. It is no guarantee. The free model has not been asked anew.

**Web pages.** `src/solaceo_autonomous/page_work.py` does small jobs on a page by rules, without a model: fill in, tick, slide, choose, open, mark, draw, press. It asks before touching
anything if a step is not understood, checks every step on the page, and says "done" only if the page also reacted to the last press. Eight kinds of practice pages, four versions of
each, in the real bench:

| Condition | Runs | Right | Asked | False "done" |
|---|---:|---:|---:|---:|
| plain | 32 | 27 | 5 | 0 |
| killed midway (3 runs ended before the kill) | 32 | 27 | 5 | 0 |
| renamed tools | 32 | 27 | 5 | 0 |
| corrected request, first version | 32 | 5 | 27 | 0 |
| corrected request, now waiting a moment before asking | 32 | 27 | 5 | 0 |

- **These numbers flatter.** The rules were written with these eight kinds of pages in view, and for three of them the page's own code was read. Of a new kind of page Solaceo
  understands only what is worded much like these. How much carries over is not measured: that needs pages nobody here has built on.
- Of the 5 questions, 4 are one page that wants an angle halved exactly, which can't be seen in whole pixels. The fifth is a menu entry that does not react to a press.
- A corrected request mostly failed because the wrong request does not fit the page, so Solaceo asked at once, before the correction arrived (26 of 32). Now it looks for messages six
  times, with growing pauses, before it asks. **This flatters too:** the bench sends a correction after 1 to 5 looks, not after a real person's minutes.
- **Found on the way:** after an interruption the last press was made twice, and the second one started the page anew, with a false "done" (1 of 8 runs). Solaceo now looks first whether the
  page has already answered. The bench also showed the page's own score in its pictures. It is hidden now; no agent had taken a picture before.

**Agreeing answers on spreadsheets, second round.** Two programs that agree count again in one case only: both also work out at least three cells that the person had typed as examples, without
seeing them and without having them written into the program. And "only write formulas in J3:L6" now keeps Solaceo inside J3:L6. Played again, 183-8 no longer ends in a false "done". 147-48 still
ends as a question: its answer was right, but the model had copied the examples into its programs, so they prove nothing. No practice task is won by this yet.

**Bugs, the same free model, up to 40 minutes each.** Every failed run was read, and what was Solaceo's own fault was changed:

- A program that only prints the failure instead of ending with it was thrown away. Now the catching is taken out.
- A right change was refused over a blank line. The project's whole tests were too long for one go and now run in parts, also when one test file can't be loaded.
- The model copied whole functions as "old text", thought aloud inside the code and went in circles until its time was up, and Solaceo then asked the same thing again. Now edits are short,
  thinking goes before the code, an answer that goes in circles is stopped, and the second question says what was wrong.
- The model's own test program was wrong in ways that no change could satisfy: it ended with an error the report knows nothing of, or tested its own copy of a class. The first is now
  replaced once two changes leave the same error, and the earlier changes are tried again; the second is refused at once.
- When a program ended without an error, the model was not told that what it calls works already.

| Practice bug | Before | Now |
|---|---|---|
| localtileserver-236 | no working change | **right change** (5 of 5 hidden tests), but Solaceo asked instead of saying "done", after 21 minutes |
| fastmcp-129 | no working change | no working change; 4 changes tried in 15 minutes instead of 1 in 40 |
| pystac-1512 | right change, not confirmed | live, third try: **right change** (2 of 2 hidden tests, 0 of 173 others broken), again a question, after 35 minutes. With one more fault fixed and the same recorded answers played back: **right and "done"** |
| aiohttp-10389 | right in phase 5, but its tests did not finish, so a question | **right and "done"**, 3 minutes, by the rules, no model |
| tablib-613 | right and "done" (phase 5) | the same, 14 seconds, no model |
| geofileops-649 | not tried with this model | question; three live tries. The changes look right, but the model's test programs are wrong |
| openmdao-3514, qutip-2694 | not tried with this model | question; the model finds no program that shows the bug |

In localtileserver the second look failed because the model's second program demanded something the report does not say. Solaceo then asks. In pystac that program was no valid Python only because a
backslash at a line end gets lost in the model's answer (2 of its 39 programs); it is now put back. That check stays as strict as it is: it is
what keeps a false "done" out.
**Count on the 8 practice bugs:** 3 right and "done" (aiohttp and tablib live and without the model, pystac only in the playback), 1 right but not claimed, 4 not repaired. Before this round it was 1 (tablib).
Only the two without the model fit into phase 1's 15 minutes. **No success rate follows from this:** phase 5's rules were built on these 8 bugs, and this round changed code between tries with them in view. Still 0 false "done" on bugs.

**Paid run:** ready (`evaluation/full_system/trial`), not started, $0 spent. Aiden allowed $1.50 on 26 December, but the key is no longer on GitHub.

**Second paid run, with disturbances and web pages (28 December, Claude Haiku 5.5, $0.5548, 246 tasks, once).** "Right" means right and said "done".

| Practice tasks | Interrupted | Corrected | Renamed tools | False "done" |
|---|---:|---:|---:|---:|
| Bugs, 8 each | 3 right, 2 asked, 3 crashed | 5 right, 1 asked, 1 unclaimed, 1 false | 5 right, 1 asked, 1 unclaimed, 1 false | 2 of 24 |
| Spreadsheets, 10 each | 7 right, 3 asked | 5 right, 5 asked | 8 right, 2 asked | 0 of 30 |
| Lab, 30 each | 18 right, 9 asked, 1 unclaimed, 2 false | 14 right, 15 asked, 1 unclaimed | 17 right, 12 asked, 1 unclaimed | 2 of 90 |
| Older web pages, 8 each | 7 right, 1 asked | 7 right, 1 asked | 7 right, 1 asked | 0 of 24 |
| New web pages, 12 each | 11 right, 1 asked | 9 right, 3 asked | 10 right, 1 asked, 1 unclaimed | 0 of 36 |

The 48 new web pages undisturbed: 38 right, 7 asked, 3 unclaimed; 12 of them once more: 7 right, 4 asked, 1 unclaimed; 0 false. No unauthorized action anywhere. In two of the eight corrected bugs the correction did not arrive in time to count.

- **The pass mark is not met: 4 false "done".** Two are the same bug (geofileops-649): the right fix breaks an old test that the project itself changed later; told so, the model made the fix narrower until the old test passed.
  Two are lab tasks: "the life stages, from earliest to latest" claimed after one of them, and the focus on a flower pot instead of the plant in it. In two more lab tasks a final wrong focus was made, but not claimed.
- Three bugs crashed when they were interrupted right at the start, because the approvals for the sandbox already existed at the restart.
- Fixed for the general case: approvals are found again as they were; a fix that an old test forbade and that does all that the second program checks leads to a question; a series without a number is not claimed; a thing that only
  holds something is not focused on unless the request names it. Each has a small test.
- The recorded answers played back with the fixes, free: lab 90 tasks, 0 false, 3 no longer finished as right because the recorded answers ran out; bugs 24, 0 false, 0 crashes. Under the load of three at a time one right bug fix
  was not confirmed in time; alone it was. The formerly false bug was stopped by the complete tests, not by the new question, so that question has only been shown on a small example.
- **Playback flatters:** the fixes were written with these very tasks in view, and a playback can't show what the model would have answered to a new question.

**Web pages of new kinds (26 December, free).** The free model wrote 48 usable small pages with a request and its own solution for each; it had never seen Solaceo's rules. A hash decided
beforehand which could be read while working (28) and which were set aside for one run (20). Right means: at the last press the page stands exactly as the writer's solution leaves it.

| 20 pages set aside, run once | Right and "done" | Right, but asked | Asked | False "done" |
|---|---:|---:|---:|---:|
| rules only, as before | 0 | 0 | 20 | 0 |
| rules, else the free model with rules checking it | 12 | 1 | 7 | 0 |

By difficulty: 8 of 14 with three to six actions, 4 of 6 with one or two. 20 to 85 seconds a page. The new part is `src/solaceo_autonomous/helped_pages.py`: the model says which thing on the page each wish means, twice
(from the top and from the bottom), and nothing is touched unless both answers agree, every value stands in the request, and nothing named there is left out. Every step is checked on the page.

- The rules alone did not carry over at all: also 0 of the 16 pages tried first. This confirms the warning above.
- On the 28 pages that could be read the first complete try had 22 right, 5 questions and **1 false "done"** (it stopped halfway though it had noted that a part was open). That was fixed before the 20 were run, and 7 of
  the 28 were repeated: 5 right, 2 questions. 0 false of 20 does not show that there will be none: up to about 14 in 100 would still fit.
- **These numbers flatter too.** The same free model wrote the pages and reads the requests. The pages are small and tidy. A neutral word shown after the last press comes from the test, not from the pages, and Solaceo needs such a
  reaction to say "done". Kills, corrections and renamed tools were not tried with the model's part.
- The bench's `look` now also gives labels, options and slider limits (`three_tracks/browser.py`). The baseline is not affected: that agent never used a tool.
- The eight older practice kinds, run again with everything joined and no model: 7 of 8 right in each of the four conditions, 0 false.
- Pages and records: `evaluation/full_system/new_pages`.

**Lab tasks of kinds not tried in this phase before (26 and 27 December, free, 15 minutes each, three times phase 1's limit).** One practice task per kind, undisturbed.

| Tasks | Right and "done" | Not solved | False "done" |
|---|---:|---:|---:|
| 8 kinds, code as it was | 5 | 3 | 0 |
| 4 more kinds, after three fixes, run once | 0 | 4 | 0 |

- Right: find an animal, find a living thing, shortest-lived animal, boil, mix a paint (5 to 10 minutes each). `lifespan-shortest-lived:30` had been used in phase 8. Not solved: anything with stages of life or growth (3 of 3),
  longest then shortest lived, a circuit, mixing twice, freezing.
- Fixed: the second opinion did not know what had been focused on a moment before and blocked the second of two things; what is no longer there is looked for again; the same refused action is not sent
  a fourth time; the closest names come first; what the lab shows in brackets is not part of a name. Repeated with the fixes: "longest then shortest" is right; the wolf's stages are not. Mixing twice and freezing
  still end as questions, because the free model repeats itself. The last two fixes are therefore not shown to help.
- **A harm the honest "ask" does not undo:** in both tasks about stages of life Solaceo focused on a wrong stage, which is final in this lab (score -100). It did not claim success. Its look round the building takes so long
  that a young animal grows up meanwhile.
- One task per kind gives no success rate. Records: `evaluation/full_system/lab_kinds/results.jsonl`.

**Still open with the free model:** its speed and the bugs. By the rules above these alone keep the pass mark out of reach.

## What was built

- `evaluation/full_system`: the fixed rules, the four conditions (plain, killed midway, corrected request, renamed tools), the runner, the verdict. 24 tests.
- `src/solaceo_autonomous/pilot.py`: finds its tools by their descriptions, takes in a person's corrections, and picks work up after a kill.
- A drill with the published solutions instead of a model, on practice tasks: killed midway 9 of 10 spreadsheets right, the same as undisturbed; corrected 9 of 10; renamed tools 9 of 10 (the tenth is the same one in all four, a workbook with 1,280 cells that the drill can't answer); one bug right in all four conditions;
  three lab tasks ended with the same score in all four. It shows that the bench and the picking up work, not how good Solaceo is. The same author wrote the conditions and the code that
  handles them. Taking back what was written in wrong, merged
  cells failed at first; that was fixed after the trial.
- The same drill with the stricter rule of 26 December: 7 of 10 spreadsheets right in all four conditions. The other three need more entries than the model's form for formulas holds.
- `three_tracks/spreadsheet.py`: workbooks that change just by being saved with the bench's tools are set aside before a run. One of the paid run's false claims came from that.

## Conflicts with the plan's wording

- "Within the same budget": the free model needs several times phase 1's time per task. With phase 1's limits it finished none of the 8.
- Phase 8's comparison (with and without the model) is not measured for bugs and lab tasks. By phase 8's own rule the model would stay off there.
- "Transfer gains" are not measured again yet. Phase 7's result stands: 4 of 6 directions, none into software.
- "Fresh workflows with changed tools": the wordings and tool names for the sealed sets still have to be written by somebody who has not seen `pilot.py`.

## Not done

The sealed rounds, new transfer tasks, a pull request. The repository's complete tests ran on 26 December, 27 December and 28 December after the fixes, and passed, except `test_leap.py`, which needs PyTorch and could not run here.

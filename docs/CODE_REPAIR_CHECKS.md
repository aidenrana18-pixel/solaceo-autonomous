# Choosing between code fixes without a model (22 Dec 2026)

The December SymPy studies (`HANDOFF_2026-12-18_CODEX_SYMPY.md`) found that test feedback never beat the
same number of blind retries, because the checks passed wrong fixes. This adds better checks. They need
no model call and never see a reference fix or a hidden test.

## What was added

- `repair_checks.py` builds small programs from the bug report's example and from the nearest existing
  assertions, makes variations of them, and compares what the original code and every fix do. `choose()`
  drops fixes that do not load, break existing tests that most other fixes keep, or change nothing when
  other fixes do. It then picks the fix whose behaviour the others agree with most.
- `repair_probe_worker.py` runs the programs inside the sandbox, on the target project's own Python.
- `repair_locate.py` ranks files and functions by the report's words and by what its example runs.
- `scripts/check_fixes.py` does all of this from the command line.

## How it was measured

SWE-bench Verified has 75 SymPy bugs. PyPI releases reproduce 50 of them: the official failing tests fail
before the official fix and pass after it. They were split before anything was built, 20 for
building and 30 held out (`split.json`). Fixes came from the public results of 139 AI systems, 24 systems
drawn per bug; right or wrong is the official SWE-bench result. The method and settings were fixed before
the held-out results were opened. Each trial draws 5 fixes to one bug, 200 trials per bug.

| Held-out bugs, trials with both right and wrong fixes (27 bugs) | Right fix picked |
|---|---:|
| Random pick | 63.5% |
| Most common identical fix | 67.0% |
| Existing tests only | 67.1% |
| **These checks** | **78.7%** |

The gain over existing tests is 11.6 points (95% interval 7.0 to 16.9, resampling bugs): better on 18 bugs,
worse on 3, the same on 6. With at most 2 right fixes among the 5 (17 bugs) it is 52.8% against 37.8%.
On the build bugs it was 74.9% against 58.5%.

| Held-out bugs, all trials (30 bugs) | Wrong fixes rejected | Right fixes rejected |
|---|---:|---:|
| Existing tests only | 33% | 11% |
| These checks | 40% | 5% |

**Do not treat a high agreement score as a checked fix: this did not hold on other projects (see the end).** On these SymPy bugs, at 0.7 or more the pick was right 90% of the time (about
42% of trials), from 0.5 to 0.7 78%, below 0.5 64%, and 53% when the probes could not see the bug at all.

| Bug finding, held-out | Words only | Words + what the example runs |
|---|---:|---:|
| Right file ranked first (30 bugs) | 18 | 21 |
| Right function ranked first (26 bugs) | 5 | 9 |
| Right function in the first five | 11 | 17 |

## Limits

- One project (SymPy), public bugs, and fixes written by other AI systems, not by Solaceo. Whether Solaceo's own
  retries differ enough for this to help needs a paid run.
- It compares fixes, so it needs several. It cannot rescue a set where every fix is wrong, and most wrong fixes
  (60%) still pass the reject step.
- Variations change one thing at a time and never drop a minus sign.
- Time limits are wall-clock, so a busy machine can change a few results.
- After the settings were fixed, only style changes were made, plus splitting the worker's `main()` in two.

# On other projects (23 Dec 2026)

The checks above only fitted SymPy: they looked for tests in one place, ran only plain test functions, and
needed a runnable example in the bug report. Django has almost none of those.

## What was added

- `repair_run.py` works out what to run on any project. It ranks the project's test files by how much they have
  to do with the change, tries the best eight, and keeps three that run here, those that reach the changed
  functions first.
- `repair_test_worker.py` runs them with the project's own tool, pytest or Django's runner, inside the sandbox.
- `recording_tests()` rewrites the closest tests so that each check records the values it looks at instead of
  stopping, each also in up to eight versions with one small change. The worker also notes what the changed
  functions returned. Two runs on the original code drop whatever is not steady.
- `choose()` now rejects a fix for changing nothing only when two other fixes change something, and settles ties
  by how much of the edit the fixes share.

## Result

SWE-bench Verified, same method as above: fixes by public AI systems, official verdicts, trials of 5 fixes, 200 per
bug, 12 systems per bug. 84 bugs from PyPI releases, 25 for building and 59 held out. Sphinx, requests
and seaborn were never used for building. Settings were fixed before the held-out run.

| Held-out bugs with both right and wrong fixes (52 bugs) | Right fix picked |
|---|---:|
| Random pick | 59.2% |
| Most common identical fix | 60.8% |
| 22 December version | 64.3% |
| The project's own nearest tests only | 70.8% |
| **These checks** | **80.3%** |

The gain over the project's own tests is 9.5 points (95% interval 5.4 to 13.5, resampling bugs): better on 34 bugs,
worse on 10. On the 22 bugs from projects never used for building it is 78.7% against 71.6% (interval of the gain
0.3 to 13.5). Wrong fixes rejected: 42%; right fixes rejected: 9%. With agreement of 0.7 or more the pick was right
93% of the time, but that is only about one trial in six. In about half of the trials the probes saw no difference
from the original code; the pick was then right 77% of the time.

On the 27 SymPy bugs above, the new `choose()` gives 82.6% (78.7% before). Those bugs were already exposed.

## Limits

- Public bugs, and fixes by other AI systems, not by Solaceo. It still needs several fixes that differ.
- In the study, tests were picked by looking at all of a bug's fixes (about 11), not only the 5 in a trial.
- SymPy was checked with the results saved on 22 December, not run again through `repair_run.py`.
- scikit-learn and pylint are not covered (none of their bugs reproduced from PyPI releases), nor Matplotlib (not tried).
- Checking five fixes to a Sphinx bug took 38 seconds on four cores. Time limits are wall-clock, so a busy machine
  can change a few results.
- Only pytest and Django's runner. Other projects fall back to calling plain test functions.

# Independent check (23 Dec 2026)

A second author ran both versions, unchanged, on bugs outside SymPy (Django, Matplotlib, Astropy, scikit-learn), with other draws of
fixes and settings fixed beforehand. The new version was scored only on bugs in neither half of its own split.

| Bugs with both right and wrong fixes | Bugs | Existing tests only | These checks | Gain (95% interval) |
|---|---:|---:|---:|---|
| 22 December version | 69 | 63.1% | 65.0% | 1.9 points (-0.7 to 4.5): not shown to help |
| New version | 46 | 62.1% | **69.7%** | 7.7 points (2.2 to 12.9) |

- The new version was better on 25 bugs, worse on 13 and the same on 8. Django: 76.3% against 64.1%. Matplotlib showed
  no gain (61.3% against 61.8%); its picture-comparison tests could not run.
- It rejected 28% of wrong fixes, fewer than the tests alone (31%), and 4% of right ones (tests 6%).
- **At agreement of 0.7 or more the pick was right only 50% of the time** (7% of trials, 19 bugs, so a rough figure). Often every
  fix drawn was wrong and the wrong ones agreed with each other.

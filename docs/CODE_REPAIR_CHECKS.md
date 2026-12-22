# Choosing between code fixes without a model (22 Dec 2026)

The December SymPy studies (`HANDOFF_2026-12-18_CODEX_SYMPY.md`) found that test feedback never beat the
same number of blind retries, because the checks passed wrong fixes. This adds better checks. They need
no model call and never see a reference fix or a hidden test.

## What was added

- `repair_checks.py` builds small programs from the bug report's example and from the nearest existing
  assertions, makes variations of them, and compares what the original code and every fix do. `choose()`
  drops fixes that do not load, break existing tests that most other fixes keep, or change nothing when
  another fix does. It then picks the fix whose behaviour the others agree with most.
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

The pick's agreement score says how far to trust it: at 0.7 or more the pick was right 90% of the time (about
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

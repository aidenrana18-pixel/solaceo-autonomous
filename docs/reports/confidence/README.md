# Knowing its limits: confidence score and "ask for help" (build phase 7)

22 Dec 2026. No model calls: everything here uses answers saved from campaigns 1, 2 and 2c and the
general capability suite. The code is `src/solaceo_autonomous/confidence.py`; rerun the numbers with
`PYTHONPATH=src python scripts/eval_confidence.py`.

**Updated 23 Dec 2026** (`../confidence-gaps/README.md`): the family-story checker reads more stories and can answer
`open`, runs in which a step was refused are now noticed (`refused`), and each kind of task keeps its own record inside
its group. The tables below are the new numbers; the 22 Dec ones are in brackets where they differ.

## What it does

It looks up how often past answers with the same signals were right: type of task, whether a second
method gave the same answer, the model's stated confidence, and an outside check. Below 50% sure, or
with no answer, or after a failed check, it asks for help.

## Results on test answers

Learned from 1,252 practice answers (groups dev and A, and the development suites). Tested on group B
and the held-back suites. 90 CLUTRR questions whose published answer contradicts the story are left out.

| Test answers | Wrong if it always answers | Wrong if it asks when unsure | Right answers held back |
|---|---|---|---|
| Plain model's answers, 3 campaigns (357) | 57 | 4 | 4 |
| Solaceo's own answers, 3 campaigns (364) | 7 | 5 | 0 (1) |
| General suite, no second method (113) | 15 | 10 (13) | 0 |

Brier score (lower is better), against the usual success rate for that kind of task, or against stated
confidence for the general suite:

| Test answers | This score | Compared with | 95% interval of the difference |
|---|---|---|---|
| Plain model's answers | 0.018 | 0.115 | -0.123 to -0.073 |
| Solaceo's own answers | 0.015 | 0.018 | -0.010 to +0.001 |
| General suite | 0.095 (0.117) | 0.123 | -0.077 to +0.018 |

## What this does and does not show

- A second method that disagrees is a very strong warning about the plain model's answer. This also held
  for each campaign when the score had learned only from the others (`unseen_campaign` in `results.json`).
- On its own the score caught **none** of the 7 wrong answers Solaceo's own solvers gave. The 2 it now catches
  come from the story checker (`text_check`). That is too few to call a
  proven gain, and the interval above includes zero.
- `text_check` was added after the first test, and its author had already looked at group B. The checker's patterns
  were written on the practice stories, so its practice record is flattering.
- The checker's author found 9 more questions whose published answer looks wrong. They are kept in here, because the
  tool being scored helped find them. Leaving them in can only make the results look worse for it.
- The logic checker was run on the actual ProofWriter answers. It rejected all 16 wrong plain answers on group B and
  no right ones, but the score already asked for help on those, so the counts did not change.
- With only stated confidence to go on, the gain on the general suite is not distinguishable from chance.
- The second method here is Solaceo's solver, which is the more accurate of the two. Repeated
  attempts by the same small model were later measured and did not help (`../confidence-gaps/README.md`).
- Test answers were graded in earlier campaigns, so they are not sealed, and the plain and Solaceo answers
  come from the same model. The approach was chosen on practice answers.
- One change came after the first look at test results: the cut-off chosen on practice was 23% (11% with the check results), which would
  let it give answers more likely wrong than right, so it now has a floor of 50%. The campaign counts were
  the same either way; on the general suite it went from 15 wrong to 13.
- With the 90 contradicted questions kept in, CLUTRR goes from 50 wrong to 16, with 7 right ones held back.
- A bug was fixed after testing: a signal with no past record (such as a passed check) used to hide the ones
  before it, so two methods disagreeing plus "passed" scored 91% instead of 22%. No saved answer combines two
  signals, so the counts above did not change.
- `check: "passed"` has no graded answers behind it, so it adds nothing yet. In the reasoning thread's trial with
  a small model, 8 of 19 "passed" answers were wrong, so it needs its own record before it counts.
- Nothing calls this yet. The frozen campaign 4 calibration set (MMLU-Pro) was not opened and its code was not
  changed; it remains the real test, and needs a paid run.

## Using it

```python
from solaceo_autonomous import confidence
confidence.load().decide({"kind": "clutrr:solver", "group": "solver", "samples": 2, "agree": 1})
# {"action": "answer" or "ask", "probability": ..., "reason": ...}
```

`samples` and `agree` must count separate readings of the problem. The CLUTRR solver's own `samples` counts
routes through one reading, so don't pass it on as agreement: pass its `check` result only. Pass `refused` with the
number of steps that were turned down for breaking a rule, a limit or a tool's format.

Pass `abstain` or `error` when there is no answer, and `check` for a test
that the extracted facts agree with each other, and `text_check` for a separate reading of the original text (the
story and logic checkers). A failure in either always asks for help. Their records are only used for the exact kind of task
they were measured on.

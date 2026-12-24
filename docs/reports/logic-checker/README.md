# Logic puzzle checker

22 Dec 2026. No model calls. Code: `src/solaceo_autonomous/logic_checker.py`. Numbers: `results.json`, rebuilt by
`scripts/eval_logic_checker.py`.

## Why and what

Solaceo has a model translate a puzzle and an exact solver finish it. If the model miscopies a fact, the solver
confirms a wrong answer. This checker reads the original text with fixed patterns, uses its own small solvers, and
compares only the final answer. If any sentence does not fit a pattern it returns `not_checked`.

It covers ProofWriter facts and rules, "who is where in the order" puzzles, and truth-teller puzzles.

## Results

The code was frozen on practice puzzles, then run once on the held-back ones.

| Held-back puzzles | Puzzles | Checker's own answer matches the published one |
|---|---|---|
| ProofWriter, group B | 150 | 150 |
| Ordering, three objects | 171 | 171 |
| Ordering, five objects | 173 | 173 |
| Truth-tellers | 174 | 174 |

Against saved ProofWriter answers from campaign 1:

| Answers | Wrong ones rejected | Right ones rejected |
|---|---|---|
| Plain model, group B (held back) | 16 of 16 | 0 of 134 |
| Solaceo, group B (held back) | none were wrong | 0 of 149 |
| Plain model, dev and A (practice) | 20 of 20 | 0 of 190 |
| Solaceo, dev and A (practice) | 1 of 1 | 0 of 209 |

Solaceo gave no answer on the 150th group B puzzle.

## Limits

- Solaceo's own method has one known wrong answer here, and it is in the practice groups. Held-back data therefore
  shows that right answers are not rejected; it says little about catching Solaceo's own mistakes.
- These puzzles are computer-written from a few sentence patterns, and the held-back ones use the same patterns. A perfect
  score means the patterns are covered, not that the checker reads free English. Reworded puzzles would mostly be
  `not_checked`.
- On these formats the checker is itself a solver, so it could answer them without a model. That is not evidence of
  better general reasoning and should not be counted as a benchmark gain for Solaceo.
- `results.json` works from right or wrong only. The checker was later run on the actual saved answers and gave the
  same counts.
- Next to the confidence score it changed no answer-or-ask decision on group B: the score already asked for help on
  those 16, because Solaceo's own method disagreed. The checker adds something only where there is no second method.
- The puzzles are public. Group B was graded earlier; the ordering and truth-teller files are BIG-Bench Hard (MIT). No
  puzzle text is stored here.
- `campaign/bbh.py` draws its future test puzzles from these same files. They were only machine-scored here: no
  held-back puzzle text was read, but this checker's patterns now cover that format.

## Using it

```python
from solaceo_autonomous import confidence, logic_checker
found = logic_checker.check_theory(theory, statement, answer)   # or check_ordering / check_liars(problem, answer)
confidence.load().decide({"kind": "proofwriter:solver", "group": "solver", "text_check": found["check"]})
```

Nothing calls it yet. `text_check` needs the 22 Dec update of the knowing-limits patch.

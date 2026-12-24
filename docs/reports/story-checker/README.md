# Story checker: a second reading that shares nothing with the first

22 Dec 2026. No model calls. Code: `src/solaceo_autonomous/story_checker.py`. Numbers: `results.json`, rebuilt by
`scripts/eval_story_checker.py`.

## Why

The confidence score (build phase 7) caught none of the 7 wrong answers Solaceo's own method gave on test group B.
All 7 are CLUTRR family stories (campaign 2c). Methods that start from the same extracted chain repeat its mistakes.

## What it does

It takes the story, the two people and the final answer. It does not see the extracted chain, the learned rules or
any model output except that answer. It reads the relations stated in the English text with fixed patterns, builds
every family that fits them, and compares. The result is a verdict to pass to `confidence.decide` as `text_check`:
`failed` makes Solaceo ask for help. `not_checked` covers stories it cannot connect, that contradict
themselves, or that leave the answer open.

## Result on group B (looked at once, after the code was frozen)

The 90 questions already known to have faulty labels are left out. "Marked wrong" and "marked right" follow the
published labels.

| Solaceo's answers (consolidated rules), 125 given | rejected | confirmed | not checked |
|---|---|---|---|
| Marked wrong: 7 | 2 | 3 | 2 |
| Marked right: 118 | 1 | 93 | 24 |

| Reset arm (the model composes each step), 117 given | rejected | confirmed | not checked |
|---|---|---|---|
| Marked wrong: 24 | 11 | 4 | 9 |
| Marked right: 93 | 0 | 73 | 20 |

The 7, one by one, after reading each story:

| Question | Solaceo said | Label | Checker | What the story says |
|---|---|---|---|---|
| k10/29f3c32b | niece | aunt | rejected | aunt: a real mistake, caught |
| k9/8446beb5 | brother | uncle | rejected | uncle: a real mistake, caught |
| k3/2159424d | mother-in-law | mother | confirmed | "her husband [Wesley]", "[Wesley]'s mother [Frances]": Solaceo was right |
| k4/6ef29bdf | mother-in-law | mother | confirmed | the husband's mother: Solaceo was right |
| k7/f34b3229 | grandmother | aunt | confirmed | "her daughter's son", and he is the first person's brother: Solaceo was right |
| k4/b590067b | father | father-in-law | not checked | "his grandfather" with no side given: both fit |
| k8/42791451 | sister | granddaughter | not checked | her child's father's sister, so a sister-in-law: both are wrong |

The one "right" answer it rejected (k3/76b99caf, "father") is the father of the other parent of her child. That is
a father-in-law if the parents are married, which the checker assumes, so the label looks wrong there too.

On the practice groups (dev and A) it rejected 6 of 10 answers marked wrong and 2 of 163 marked right. Both of those
have the same father/father-in-law label problem. Practice numbers are not evidence: the patterns were written on them.

## Limits

- 7 is a small number, and the reading of each story above was done by the author of the checker, not by a second person.
- Group B was graded in an earlier campaign, so it is held back from this work but not sealed. 76 of the campaign 2
  stories are also in group B; they were removed before campaign 2 was used for practice.
- Group B shares sentence templates with the practice stories. On freely written stories expect many more
  `not_checked`, and possible misreadings. That has not been measured.
- It leaves about a fifth of Solaceo's answers unchecked (26 of 125).
- It covers family stories only. The idea (read the original again, compare) carries over to other tasks; the patterns do not.
- It assumes one marriage per person, that a child's two parents are married, and that an aunt or uncle is a
  parent's sister or brother. Step-families, half-siblings and unmarried parents would be rejected wrongly.

## Using it

```python
from solaceo_autonomous import confidence, story_checker
found = story_checker.check(story, [first, second], answer)
confidence.load().decide({"kind": "clutrr:solver", "group": "solver", "text_check": found["check"]})
```

Nothing calls it yet. `text_check` needs the 22 Dec update of the knowing-limits patch, which was refitted with
these results; `check` there is the family solver's own consistency test, which is a different thing. Do not count it as an extra vote in `agree`/`samples`: pass it only as `text_check`.
It is an addition to the frozen campaigns, not a change: no campaign code was touched.

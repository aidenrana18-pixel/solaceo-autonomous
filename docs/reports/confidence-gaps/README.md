# Closing gaps in the confidence score

23 Dec 2026. Free work only: no paid calls, nothing run on Aiden's Mac, nothing pushed. This builds on
`../confidence/README.md` and `../story-checker/README.md`.

## What changed

1. **The story checker reads more.** More wordings, fewer guesses when "his" or "her" could mean two people,
   and brothers- and sisters-in-law. A new verdict, `open`, says the answer fits but the story does not settle it.
   Before, some of those were rejected and some were passed.
2. **The score notices refused steps.** If a tool turned a step down for breaking a rule, a limit or its format, that is
   now evidence (`refused`). The agent could already see this while working, but the score ignored it.
3. **Each kind of task keeps its record inside its group.** Debugging tasks filed under planning (6 of 6 right) used to
   hide the poor record of the same kind filed under tool use (1 of 6 right).

## Results

**960 published family stories no earlier Solaceo work had used** (CLUTRR gen_train23 test; 186 whose text contradicts
their label left out). Each story was checked twice: with the published answer, and with the wrong answer Solaceo's own
rules give after one link is misread. Numbers: `fresh_stories_old.json`, `fresh_stories_new.json`.

| | Before | After |
|---|---|---|
| Wrong answers rejected | 752 of 960 (78%) | 785 of 960 (82%) |
| Published answers rejected | 41 (4.3%) | 26 (2.7%) |
| Wrong answers confirmed | 2 | 2 |

**The score on the earlier test answers** (graded before, so not unseen):

| | Wrong if it always answers | Before | After |
|---|---|---|---|
| Solaceo's own answers (364) | 7 | 5, and 1 right held back | 5, and 0 right held back |
| General suite (113) | 15 | 13 | 10, 0 right held back |

Of the 5 own answers still given that are marked wrong, the checker's author had judged 3 to be right with a faulty
label. The other two (k4/b590067b, k8/42791451) are now reported `open`, but the score still answers them, because
`open` answers were usually right in practice.

**Real mistakes by a small free model** (Qwen2.5-3B, in the cloud container, reading for Solaceo's family solver):

It answered 23 of 48 unused stories; on the other 25 the solver already declined to answer.

| | Wrong answers given | Right answers held back |
|---|---|---|
| Always answer | 9 of 23 | 0 |
| With the text check and the score | 0 of 14 | 0 |

- The old checker also caught all 9, so this shows that the approach works on real mistakes, not that today's change helped.
- **Asking the same model again does not help.** Over all 34 answers (16 practice stories included), a second try gave
  the same answer for 11 of 20 right ones and 7 of 14 wrong ones. This was the unmeasured signal in the last report.
- The family solver's own consistency test passed 12 of the 14 wrong answers, so it should still not count.
- Model replies were not forced into the answer format, unlike the campaign runs. The sample is small.

## Limits

- The wrong answers in the 960-story test are simulated. The real ones come from a small model, not from Claude.
- The stories were unused, but about half their sentence templates also appear in the practice stories. Freely written
  stories are unmeasured. After the first run on them, three wordings were tightened on principle ("step son", "former
  husband", "[A]'s brother married [B]"); both runs gave the same counts.
- `refused` works partly by definition here: the general suite marks any run with a refused step as failed. All 5 test
  answers with one were wrong; the score now asks on them. In looser settings an agent can recover from a refusal, so it
  must build its own record.
- On the general suite the gain in Brier score is still not distinguishable from chance (95% interval -0.077 to +0.018).
  The 10 mistakes left there have no second method and no warning sign in the saved runs. They need a second method.
- 173 of 960 stories (18%) still can't be checked. In most of the unread practice stories we looked at, a link was never stated ("[A] and
  [B] went bowling").
- One existing test expectation changed: a son's uncle can be a brother or a brother-in-law, not only a brother.
- All 960 stories are now used. Don't tune on them.

## Rebuild

```
PYTHONPATH=src python scripts/refresh_confidence_evidence.py --campaign CAMPAIGN_2C_DIR --answers clutrr-2c-answers.json
PYTHONPATH=src python scripts/eval_confidence.py
PYTHONPATH=src python scripts/eval_story_checker_fresh.py --stories STORIES.json --chains train_chains.json
```

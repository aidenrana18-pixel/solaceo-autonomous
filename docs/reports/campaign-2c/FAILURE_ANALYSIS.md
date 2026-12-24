# Campaign 2c failure analysis: the answer key, not missing rules (22 December 2026)

Campaign 2c scored Solaceo 249/342 (72.8%) on CLUTRR and failed the "earlier skills retained" check. The report named
`unknown_rule` as the main failure. This rereads the saved receipts to see why. No model was called for sections 1 to 3.

## 1. The rules are not missing

Given the published relation chains, the learned rule table solves 407 of the 411 frozen questions. The chains
that got stuck are ones where the model's reading differs from the published chain, usually by one flipped direction
("father" where the label has "son" 37 times, "mother" where it has "daughter" 15 times, counting both arms).

## 2. The model was often right and the label wrong

Example `B:k4/04ee1bae`: the story says "[Tracy] went to dinner with her daughter [Shantel]". The published
chain says Tracy is Shantel's *daughter*. The model answered "mother", which is what the story says, and the rest of
the question then has no answer in the benchmark's vocabulary.

`kinship.label_conflicts` finds such cases from the story and label only: it never sees a model answer. It flags a
question when plain wording ("[P] ... his/her REL [Q]", "[P]'s REL [Q]") contradicts the published edge and
nothing in the story supports it. It flags 90 of the 411 questions (`story_conflicts.json`) and 194 of the 1,048
in the official test file. It is a floor, since other wordings are not checked.

| Groups A and B | n | Solaceo | Reset baseline |
|---|---:|---:|---:|
| All questions (official score) | 342 | 249 (72.8%) | 209 (61.1%) |
| Story agrees with label | 268 | 235 (87.7%) | 189 (70.5%) |
| Story contradicts label | 74 | 14 (18.9%) | 20 (27.0%) |

- 43 of the 56 `unknown_rule` failures are on contradictory questions. Refusing to answer was the right behaviour.
- Retention: 12 of 42 short questions were missed. 7 contradict their story. In the other 5 the answer differs from
  the label only by parent versus parent-in-law (a husband's mother labelled "mother"). None shows a lost skill.
- The gate needs 95% in each group. Contradictory questions are 22% of each group (24% and 14% of the short ones),
  so a system that reads every story correctly cannot pass it, except by luck.

The official score, rating (7) and gate result stay as published. The sound-question view is a second reading made
after the run, on questions already seen, so it is a diagnosis and not a new result.

## 3. The development rounds measured nothing

The three improvement ideas were rejected on failed API calls (HTTP 400): 45, 69 and 69 of 69 tasks. The runner
scored those as wrong answers ("50 -> 0"). None of the three was tested.

## 4. What changed

- `campaign/kinship.py` and the `named_links` option: the model lists facts with both names, and the solver turns them
  round, tries every route and order, and composes with the learned rules. Where the training data gives two readings,
  its usual one is used and the answer is marked `check: failed`. If nothing can be derived it returns `abstain`.
  It is off by default and enters a campaign as a development candidate.
- `freeze` marks contradictory questions, and the report adds a `without_story_conflicts` table. Selection, official
  score and gate are unchanged.
- A development experiment with more than 10% infrastructure failures is recorded as not measured. The three void 2c
  experiments are left out of the research record, which was rebuilt.

## 5. Evidence for the new solver

No Claude call was made, so whether this helps Solaceo's own model is unproven.

**Solver alone, with perfect facts.** On the 532 official test questions that were not in campaign 2c and whose story
agrees with the label, with each fact stated from a random side: 514 right, 2 abstentions, 16 parent versus
parent-in-law mismatches, no other error. The old reducer gets 518 when handed the published chain. The solver is not
better at composing; what it adds is not needing the model to work out directions.

**With a small free model** (Qwen2.5-3B-Instruct, 4-bit, CPU, temperature 0, at most 600 output tokens), on 32 more
of those questions, 8 each of 2 to 5 links, after one bug fix made on a separate practice sample:

| Reading | Right | Wrong | No answer |
|---|---:|---:|---:|
| Old: ordered chain | 0 | 1 | 31 |
| New: named facts | 13 | 9 | 10 |

13 gained, 0 lost (exact p = 0.0002). This model is far weaker than Claude Haiku, which already reads most of these
stories, so the size of the gain will not carry over. The new reading also gave more wrong answers, because the small
model invents facts. `check: passed` means only that the facts it read agree with each other: 8 of the 19 answers that
passed were wrong. It is not a sign that the story was read correctly.

**Next step when paid runs resume:** try `named_links` as a development candidate, on questions outside campaign 2c.

## 6. Later addition

The story-checker thread, reading more wordings, reports 9 further faulty labels among the 411, mostly parent versus
parent-in-law. They are not in `story_conflicts.json` or the table above.

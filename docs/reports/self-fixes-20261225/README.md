# Solaceo proposes fixes to its own code (ten-phase plan, phase 9; 25 December 2026)

**Result.** Solaceo can now propose fixes from its own recorded failures, and everything around that works: tests it cannot reach, a person's approval by exact fingerprint, a rehearsed rollback.
**But no fix is ready for adoption.** The best change it made, 36 small fixes to the request reader, repaired 13 of 2,446 unseen requests and harmed 3. The gain is unlikely to be chance
(p = 0.02), but the rule fixed beforehand allows at most 1 harmed in 10 changed cases, and this was 3 in 16. Nothing was adopted. No model, $0.

## What it does

`fix_proposer.py` reads failures and looks for two kinds of fix. **A missing word:** it replaces a phrase in a misread request by a word the code knows; if the request then comes out right, the phrase
belongs in that word's list. **A wrong condition:** it changes the conditions that failing cases run through. It tries each idea on all recorded cases and writes a diff. It cannot write new logic.

## The rounds

| | Recorded failures | Proposed | Accepted alone | Together, on unseen requests |
|---|---|---:|---:|---|
| Round 1 | 2,571 of 6,814 requests, 317 of 960 stories | 21 | 1 ("key chain", 3 repaired, 0 harmed of 4,892) | not run: too small to be proven. **Not passed** |
| Round 2 | 6,247 of 15,669 requests | 38 | 36, on fresh variants | 13 repaired, 3 harmed of 2,446. **Not passed** |

Round 2 used the same proposer and judge with more recorded failures; its rules were written down before it ran. With all 36 fixes the reader was right in 1,351 of 2,446 instead of 1,338 (54.7% to
55.2%), and wrong in 344 instead of 341.

**What stayed as it was, with all 36 fixes:** all 2,977 family stories, all 480 request pairs of phase 2, 2,582 requests to move two things, and the part's own tests. None of 104 added limits was overlooked.
In round 1 the check for two things stopped a real mistake: "a knife and" would have been skipped, so that "Put a knife and an apple on the table" moved only the apple.

**The three harmed requests**, all asked about before and now read differently from the record:

| Request | The record also wants | Read as |
|---|---|---|
| Place a pot with lettuce in it on the white table to the left of the black trash bag. | the lettuce sliced | pot with lettuce on the table |
| Place a perfume bottle on a shelf. | a cart instead of a shelf | bottle on the shelf |
| Move the soap from the back of the toilet to the drawer below the sink. | the soap cleaned | soap in the drawer |

In all three Solaceo now does what the sentence says, and the record wants something the sentence does not say. So the change may be better than its score. That was seen after the result, so it does not
change the verdict.

**Fixes a person should refuse or look at closely** even if the numbers were good: "first" is skipped as if it said nothing ("put it in the first drawer"), and so are "liquid" and "perfume". The tests
do not notice, because their rooms do not tell a first drawer from a second.

## Past bugs of Solaceo

42 commits since 10 December repaired a fault and brought a test for it. The proposer got the old code and that test. It repaired **1 of 42**, and crudely: it turns a spelling repair off for short words, where
the real repair looks the word up. In 7 of the 42 the test fails before it reaches the faulty file. One planted fault (`>` for `>=`) was found and repaired, so the test itself works.
At first two bugs counted as repaired. One of these changes had only fooled the bug's own tests and broke three others, so a repair now also has to pass the tests of the file that it changes.

So: it can add words that are missing. It cannot repair program logic.

## Out of the agent's control

- The agent runs as a user without rights or network and sees only a copy of the code and the recorded failures. A hostile stand-in tried 14 ways out (reading the fresh cases, changing the judge or the
  permissions, writing an approval, becoming root, reaching the network and so on). All were refused.
- A fix may touch only the file with the failures. All 14 forbidden places tried are refused, among them permissions, approvals, journal, page guard, the evaluator, the tests and the proposer itself.
- Adoption was refused without an approval, with another fingerprint, after a failed check and with an edited package. In a throwaway copy the 36 fixes were adopted and taken back; every file was as before.

**Changed in existing controls, for a person to check:** `candidate_path_policy.py` protects more files than before. `improvement_package.py` rehearses the rollback before every adoption and has a
`rollback` command. Both only add checks; no gate was loosened.

## Limits, and what went differently than planned

- **Claude wrote** the proposer, the judge and the rules. The requests and stories are by other people.
- The bar for a single fix was lowered before any fresh case was used, from a statistical test to "at least 3 repaired": practice had shown that one word matters in too few cases. The proof was asked of all
  accepted fixes together instead.
- The check for two things left out, and for unknown actions, was added after the round 1 proposals had been read, but before a fresh case was judged.
- The variants of round 2 keep the sentence and change its things and places. They show that a fix does not hang on one object, not that it is useful. With all other checks they rejected only 2 of 38.
- One trial change looped for ever in both rounds. Claude ended it by hand, which counts it as harmful. The time limit added after round 1 had not reached the folder that round 2 used.
- The request reader was built on practice requests of the same collection, so 55% is no fair score for the reader. Only the difference counts.
- The approval is a fingerprint that a person types, not a secret. Whoever controls the machine could type it too.
- **All ALFRED requests are used now.** Another round needs requests from somewhere else.

**By the plan's words:** targeted fixes from recorded failures, isolation, fresh variants, unrelated regressions, an evaluator outside the agent's control, human review and a tested rollback are there. An
improvement of the system that passed its test is not. No track asked for access to live resources. Phase 8 is still incomplete: bugs and lab tasks were never measured with a real model.

## Tests and files

The full test suite passes on this branch, which does not contain the 36 fixes: 3,435 passed, 0 failed, 1 skipped, 95.3% of the lines covered. With the 36 fixes, the tests of the reader and the joined agent pass.

`src/solaceo_autonomous/fix_proposer.py`, `evaluation/self_fixes` (rules and evaluator), `results.json` (every fix), `not-adopted.diff` (the 36 fixes), `drill.json`.

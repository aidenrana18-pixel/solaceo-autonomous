# Solaceo proposes fixes to its own code (ten-phase plan, phase 9; 25 December 2026)

**Result.** Solaceo can propose fixes from its own recorded failures, and in the third round a change passed the test that was fixed beforehand. Seven small fixes to the request reader, tried together
once on requests by other people, **repaired 67 of 3,296 and harmed 5** (p < 0.001). Rounds 1 and 2 did not pass. No model, $0.

**Three things to know before anyone relies on that:**

- **The pass hangs on one rule.** Requests whose record wants something the sentence never says were set aside. Without that rule it is 67 repaired and 17 harmed of 5,934, which is 1 in 5, and the limit is
  1 in 10. The rule was frozen before any of these requests was read, but it was written because of what round 2 had shown.
- **The gain is small.** The reader is right in 34.9% of these requests instead of 32.8%. It mostly learned one missing word, "placing".
- **Two of the seven fixes should not be adopted.** They can misread a sentence (see round 3). The other **five** were adopted on 26 December 2026,
  after Aiden had approved exactly that change by its fingerprint.

## What it does

`fix_proposer.py` reads failures and looks for two kinds of fix. **A missing word:** it replaces a phrase in a misread request by a word the code knows; if the request then comes out right, the phrase
belongs in that word's list. **A wrong condition:** it changes the conditions that failing cases run through. It tries each idea on all recorded cases and writes a diff. It cannot write new logic.

## The rounds

| | Recorded failures | Proposed | Accepted alone | Together, on unseen requests |
|---|---|---:|---:|---|
| Round 1 | 2,571 of 6,814 requests, 317 of 960 stories | 21 | 1 ("key chain", 3 repaired, 0 harmed of 4,892) | not run: too small to be proven. **Not passed** |
| Round 2 | 6,247 of 15,669 requests | 38 | 36, on fresh variants | 13 repaired, 3 harmed of 2,446. **Not passed** |
| Round 3 | 6,739 of 19,779 requests | 42 | 7, on other real requests | 67 repaired, 5 harmed of 3,296. **Passed** |

Round 2 used the same proposer and judge with more recorded failures; its rules were written down before it ran. With all 36 fixes the reader was right in 1,351 of 2,446 instead of 1,338 (54.7% to
55.2%), and wrong in 344 instead of 341.

**What stayed as it was, with all 36 fixes:** all 2,977 family stories, all 480 request pairs of phase 2, 2,582 requests to move two things, and the part's own tests. None of 104 added limits was overlooked.
In round 1 the check for two things stopped a real mistake: "a knife and" would have been skipped, so that "Put a knife and an apple on the table" moved only the apple.

**The three harmed requests of round 2**, all asked about before and now read differently from the record:

| Request | The record also wants | Read as |
|---|---|---|
| Place a pot with lettuce in it on the white table to the left of the black trash bag. | the lettuce sliced | pot with lettuce on the table |
| Place a perfume bottle on a shelf. | a cart instead of a shelf | bottle on the shelf |
| Move the soap from the back of the toilet to the drawer below the sink. | the soap cleaned | soap in the drawer |

In all three Solaceo now does what the sentence says, and the record wants something the sentence does not say. So the change may be better than its score. That was seen after the result, so it does not
change the verdict.

**Fixes a person should refuse or look at closely** even if the numbers were good: "first" is skipped as if it said nothing ("put it in the first drawer"), and so are "liquid" and "perfume". The tests
do not notice, because their rooms do not tell a first drawer from a second.

## Round 3

The requests come from ReALFRED: the same kinds of household task, but other rooms, things and crowd workers. This project had not used it. The rules are in `evaluation/self_fixes/README.md` and were frozen
(commit 55dbdd5) before Solaceo saw the records and before any fresh request was read.

| Fix | Alone, fresh 1: repaired / harmed | Adopted |
|---|---:|---|
| "placing" is read as "put" | 45 / 0 | yes |
| "from the counter top" may stand between two steps | 8 / 0 | yes |
| "with water" may stand between two steps ("clean the cup with water and ...") | 6 / 0 | yes |
| "table turn on" is read as "on" | 6 / 0 | yes |
| "near to the oven" may stand between two steps | 4 / 0 | yes |
| "in the table place" is read as "as well as" | 19 / 2 | **no** |
| "in the sofa place" is read as "as well as" | 5 / 0 | **no** |

35 of the 42 proposals were refused: 30 did too little or harm, and 5 would have passed over a word that orders, counts or tells things apart, such as "second" or "two".

| On fresh 2 (3,296 counted, 2,638 set aside) | Before | Seven fixes | Five fixes |
|---|---:|---:|---:|
| Right | 1,082 | 1,149 | 1,132 |
| Wrong goal without asking | 247 | 252 | 249 |
| Repaired / harmed | | 67 / 5 | 50 / 2 |
| Repaired / harmed, set-aside requests included | | 67 / 17 | 50 / 7 |

**The 17 that got worse, read one by one.** In 15, Solaceo now does what the sentence says and the record wants something else, such as the egg washed, or a bowl where the sentence says pan. One is arguable
("Collecting Fork from sofa and placing them": one fork or two?). One is a real misreading: "Take the knife in the table place the apple on the table" (two sentences without a full stop) now also puts the
knife on the table. It comes from "in the table place", and "in the sofa place" does the same in a sentence made up to try it.

**So a person's review matters.** The numbers alone would have let these two fixes through. Claude left them out after seeing this result. The five were then judged again on the same requests, which were used by
then: that is a check of the smaller change, not a second proof. They would also miss the limit without the set-aside rule (7 of 57). Of 922 tricky sentences made up for this review ("without placing",
"not from the counter top", "with water and the apple"), the five change 64, all to the right reading.

**What stayed as it was, with seven and with five:** all family stories, all 480 request pairs, 1,307 requests to move two things, and the reader's own tests. No added limit was overlooked (0 of 536 and 0 of 400).

**What went wrong on the way:**

- The judge stopped with an error while it printed examples in the first run of the single fixes. One line was corrected and the run repeated; the 27 results it had until then came out the same.
- The judge first refused the seven fixes together because it took words that the lists already held for new ones. The changed code had not run on a fresh request yet. The check was corrected (commit
  c132976) and gives the same words as before for all 100 single fixes of the three rounds. No rule was changed.
- Many ReALFRED sentences are clumsy or lack punctuation, and some fixes repair just that.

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
- **All ALFRED requests are used now, and so is ReALFRED.** Another round needs requests from somewhere else.

**By the plan's words:** targeted fixes from recorded failures, isolation, fresh variants, unrelated regressions, an evaluator outside the agent's control and a tested rollback are there, and one change passed.
Claude read the cases that got worse and left two fixes out; Aiden approved the other five on a card that named their fingerprint and the counts. Taking them back: `git revert` of the adoption
commit, or the `rollback` command where the approval record is. No track asked for access to live resources. Phase 8 is still incomplete: bugs and lab tasks were never measured with a real model.

## Tests and files

The full test suite was run three times after round 3: without a fix, with the five fixes and with the seven. Each time 3,435 passed, 0 failed, 1 skipped, 95.3% of the lines covered.

Rollback drill with the five fixes: passed (`round-3-drill.json`).

`src/solaceo_autonomous/fix_proposer.py`, `evaluation/self_fixes` (rules and evaluator). Rounds 1 and 2: `results.json` (every fix), `not-adopted.diff` (the 36 fixes), `drill.json`. Round 3: `round-3.json` (every
fix, without the requests, because their data page names no licence), `round-3-five.diff` (adopted, SHA-256 `1a99de4fcc665cba4a66c3edf81e90e0a9afd8714487462785dd83126cc33b09`), `round-3-seven.diff` (as tested).

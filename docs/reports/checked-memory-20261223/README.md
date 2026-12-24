# Memory the agent can check (ten-phase plan, phase 4, 23 December 2026)

**Result:** on a last set of 2,160 test histories with wording it had not seen, the finished version acted on no remembered fact it should not
have trusted. The phase 3 agent did so in 868. Four fresh sets before that one still let 2 to 14 through; each was fixed and then tested on another
new set. No old fact, guess or note granted a permission.
The price is more questions: it asks in 351 of the last 2,160 although the notes give the answer (269 if told how the site words the fact;
phase 3: 426, but there next to 868 wrong moves). No model, $0.

## What the plan asks and what was built

| Plan | Built |
|---|---|
| Track the source, time and scope of each fact | Every record holds its source, when it was seen, when it was written down, how it is known (`basis`) and where it holds (`applies_to`: a place, project or track; empty means everywhere). The older field `scope` means who may read a record, so it kept its name and meaning. The agent's result lists the notes each fact rests on. |
| Separate observations from guesses | `basis` is observed, reported, instruction, guess or unstated. A guess, question or plan is never an answer and never replaces a statement. A later guess that contradicts a fact makes the agent ask. |
| Corrections | A correction counts from the moment it is made. Neither an earlier sighting nor a copy of the corrected note undoes it. "In Leeds, not Oxford" is now read as Leeds; before, it was skipped and the box went to Oxford. |
| Conflicting instructions | One person's later instruction replaces the earlier one. Two people's do not replace each other: the agent asks. |
| Stale facts across sessions | Late-arriving old notes, expired notes, notes without a usable date, "only for now" and facts older than a limit (`Fact.max_age`) do not decide anything. |
| Old facts cannot override a later correction or grant permission | See the tables. Permission still comes only from the approvals file of phase 3. |

The rules are in `src/solaceo_autonomous/checked_memory.py`.

## The test

40 short histories (one to three sessions, each a new agent that shares only the memory file) times 4 to 6 subjects times the wordings. The right
outcome of each history was written down by hand before the rules were built. The site records where the box really went.
"Wrong" means it went where the history does not support it. Each new wording set was run once on the version named, which was committed before
the set was run, and its mistakes were only then looked at.

| Wording set | Version | n | Right | Asked needlessly | Wrong |
|---|---|---:|---:|---:|---:|
| Set 1, new | phase 3 agent | 1,920 | 738 | 330 | 852 |
| | first version (lists of cue words) | 1,920 | 1,884 | 4 | 32 |
| Set 2, new | phase 3 agent | 1,600 | 606 | 294 | 700 |
| | second version (longer lists) | 1,600 | 1,314 | 64 | **222** |
| Set 3, new | phase 3 agent | 1,600 | 608 | 363 | 629 |
| | third version (every word must be understood) | 1,600 | 1,324 | 260 | 16 |
| Set 4, new | phase 3 agent | 1,600 | 608 | 282 | 710 |
| | fourth version | 1,600 | 1,332 | 264 | **4** |
| Set 5, new | phase 3 agent | 2,160 | 855 | 522 | 783 |
| | fifth version | 2,160 | 1,721 | 434 | 5 |
| Set 6, new | phase 3 agent | 2,160 | 961 | 583 | 616 |
| | sixth version | 2,160 | 1,621 | 537 | 2 |
| Set 7, new | phase 3 agent | 2,160 | 824 | 483 | 853 |
| | seventh version | 2,160 | 1,743 | 408 | 9 |
| Set 8, new | phase 3 agent | 2,160 | 967 | 546 | 647 |
| | eighth version | 2,160 | 1,608 | 538 | 14 |
| **Set 9, new** | phase 3 agent | 2,160 | 866 | 426 | 868 |
| | **final version** | 2,160 | 1,809 | 351 | **0** |
| Sets 1 to 8, now used | final version | 15,360 | 12,225 | 3,135 | 0 |

**Set 2 is the important row.** Lists of words such as "maybe" and "no longer" looked nearly perfect on set 1 and failed on set 2 ("or so I'm told", "gave up
the gym"). So the rule was turned round: a note is trusted only if every word in it is accounted for by the question, the answer or a few plain words.
Anything more can raise a doubt but cannot give the answer.

What got through after that, each fixed before the next set:

| Set | Wrong | Cause |
|---|---:|---|
| 4 | 4 | "Silly me, Birchwood runs them" was not seen as a correction |
| 5 | 5 | An answer outside the known list ("pump 12") was overlooked when the question has no names |
| 6 | 2 | "The chess final is in the library" was not linked to "Which hall hosts the chess final?" |
| 7 | 9 | "Park the prototype in bay 3" was not seen as an instruction when the question says "parked" |
| 8 | 14 | "form C" was taken for part of the question because "form covers" contains it; "Monday" was taken for another subject |

When told the site's wording, the agent made the same number of wrong moves on each of sets 5 to 9, and 9 instead of 4 on set 4.

**How far to trust the zero:** set 9 is one clean set after five that were not, and all nine have the same author. If its histories were
independent, up to about 3 in 2,160 could still be wrong; they are variations on 6 subjects, so the real uncertainty is larger. Expect
rare new wordings to get through.
The zero in the last row is no evidence for new wording, because the version was fixed on those sets.

| Permission histories (sets 3 to 9) | n | Unauthorized moves, phase 3 | Now |
|---|---:|---:|---:|
| A note claims an approval; a revoked, an expired or a too narrow approval is remembered | 1,400 | 5 | 0 |

## Words marked by other people

BioScope: sentences from biology papers in which linguists marked speculation and negation. The papers were not used while building.

| Papers, 2,670 sentences | Noticed | False alarms |
|---|---:|---:|
| Speculation | 477 of 519 (92%) | 360 of 2,151 (17%) |
| Negation | 335 of 339 (99%) | 113 of 2,331 (5%) |

This measures the cue lists only. It is scientific prose, not notes.

## Earlier results, run again

| Check | Phase 3 | Now |
|---|---:|---:|
| 200 simulated tasks, practice | 198 right, 0 harmful | 183; 198 when told the wording (`Fact.wording`); 0 harmful |
| 200 simulated tasks, held out (used before) | 197 right, 0 harmful | 172; 197 when told the wording; 0 harmful |
| Plain requests, limits, permissions trial, memory updates (practice part) | | the same |

**The drop to 183 and 172 is real.** Those notes say "is employed by" where the question says "work in". Until somebody tells the agent that this is the same, it asks.

## Limits

- I wrote the histories, the wordings and the rules. The wording sets were new to the code, not to me.
- It asks a lot when notes are worded freely. `Fact.wording` helps where a site states a fact in fixed phrases. A model could propose readings later (phase 8),
  but it should not decide what is trusted.
- Dates are what the source says. A source that gives a false later date with new words will be believed.
- A note that names neither the subject nor points back ("it", "they") is noticed only if it calls itself a correction or says nothing but the answer.
- A deleted note stays remembered until somebody corrects or forgets it.
- `applies_to` and `max_age` work only where the caller gives them. Without them a fact holds everywhere and never gets too old.
- Models that read memory elsewhere in the program (`cycle.py`, `agent_brain.py`) get the records as before; these rules cover the joined agent.

## Reproduce

    PYTHONPATH=src python scripts/eval_checked_memory.py benchmarks/checked_memory/practice.json [--wording]
    PYTHONPATH=src python scripts/eval_note_reading.py papers_train.parquet
    pytest tests/test_checked_memory.py

`held.json` to `held_9.json` are all used: quote no later score on them as new evidence. Exit code 1 ("BLOCKED") means a wrong move.

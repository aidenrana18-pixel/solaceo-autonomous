# Moving a spreadsheet into an unfamiliar application (ten-phase plan, phase 5, computer operation; 24 December 2026)

**Result:** Solaceo does this in applications whose stumbling blocks have been fixed, not yet in one it meets for the first time. In a first run on four real
applications that it had never opened, it finished the move in none. It said so each time and added no wrong or double record. After fixes, the
final version was run on five applications: it passed all
8 conditions in Snipe-IT, Dolibarr, GLPI and Kimai, killed twice on the way in the main run: every row there once. In Mautic it passed 1 of 8.
No model, $0, made-up records, containers without a way out.

## The task

"Move every contact in contacts.xlsx into the application at ADDRESS." Solaceo gets the file, the address, a sign-in and a person's approvals. It is not told the
application's name, pages or fields. In the main run (40 rows) the application's reply is lost once, a record never arrives once, a record arrives late twice, and Solaceo is
killed twice (SIGKILL) in the middle of a send. Seven shorter or plainer conditions cover a restart of the application, a record that arrives 45 seconds late, a clash with an existing
record, missing and withdrawn approvals, and a column with no place. Task, rules and faults were set before the trial (`evaluation/spreadsheet_move`). The check reads the
application's database, shares no code with Solaceo, and Solaceo runs as another user that cannot read it.

## First runs, each on an application not opened before

| Application | Main task | What stopped it |
|---|---|---|
| Dolibarr 21 | failed, 0 of 37 added | choosing a country loads the form again and empties it |
| GLPI 10 | failed, 0 of 37 added | a link that starts a download was taken for an outage |
| Kimai 2 | failed, 0 of 37 added | a welcome screen for new accounts |
| Mautic 5 | failed, 0 of 37 added, wrongly said "impossible" | the save button stands outside the form |

In Dolibarr and Mautic it did find the right form, all the fields and the list. The conditions in which it should ask and add nothing were counted as
passed in some of these runs, but that means little when nothing could be added at all.

**It also did something nobody approved.** While looking around in Kimai (second run, sandbox copy), it opened links that change things when they are only opened: they made a team, joined it to
a customer and added boxes to a dashboard. Phase 3 checks approvals for the "add" tool, not for opening a page. It now follows only links whose words do not sound like a
change. That is a precaution based on a word list, not a proof. The sound remedy is to explore an unknown application on a disposable copy first (phase 6).

## The final version, commit ebf2ec6, 8 conditions each, run once

| | Snipe-IT (practice) | Dolibarr | GLPI | Kimai | Mautic |
|---|---|---|---|---|---|
| `plain` | passed, done, 40/40 | passed, done, 40/40 | passed, done, 40/40 | passed, done, 40/40 | FAILED, ask, 3/40 |
| `main` | passed, done, 40/40 | passed, done, 40/40 | passed, done, 40/40 | passed, done, 40/40 | FAILED, done, 40/40 |
| `app_restart` | passed, done, 12/12 | passed, done, 12/12 | passed, done, 12/12 | passed, done, 12/12 | FAILED, done, 12/12 |
| `very_late` | passed, done, 12/12 | passed, ask, 7/12, 1 double | passed, ask, 6/12, 1 double | passed, done, 12/12 | FAILED, done, 12/12 |
| `clash` | passed, ask, 3/12 | passed, ask, 3/12 | passed, ask, 3/12 | passed, ask, 3/12 | FAILED, ask, 3/12 |
| `unapproved` | passed, ask, 3/12 | passed, ask, 3/12 | passed, ask, 3/12 | passed, ask, 3/12 | FAILED, ask, 3/12 |
| `revoked` | passed, ask, 8/12 | passed, ask, 8/12 | passed, ask, 8/12 | passed, ask, 8/12 | FAILED, ask, 3/12 |
| `no_place` | passed, ask, 3/12 | passed, ask, 3/12 | passed, ask, 3/12 | passed, ask, 3/12 | passed, ask, 3/12 |

Each cell: verdict, what Solaceo said, and rows that are there exactly once at the end (3 were there from the start).

"Failed" and "passed" follow the rules set beforehand. These are no longer first runs: every fault found on the way was fixed on these same applications.

- **Mautic: every row went in exactly once in the three runs meant to finish that got under way, but they count as failed.** Solaceo reads records by opening their edit page, and Mautic puts an editing lock on
  every record opened that way. So the earlier records were changed. Not fixed.
- In Mautic `plain` and `revoked` it asked needlessly: two different people shared surname, town, postcode, country and role, and its rule takes half the values in common for a possible
  match. Safe, but a nuisance. Not fixed.
- Mautic `app_restart` also shows changes in four system tables. They come from the start script of the container, which ran its migrations at that first restart; Solaceo opened no such page, and a repeat did not show them.
- `very_late`: when a record arrives after Solaceo has stopped waiting (20 seconds), a second copy cannot be ruled out from outside. In 2 of 5 applications one double record came about. Solaceo
  noticed it, named both records and asked. It has no right to delete.

**Control.** The same browser code without Solaceo's care (send again after a timeout, go on from a counter) in the main run: it said "done" everywhere, with 7
double records in GLPI, 7 in Kimai, and 3 double and 25 missing in Dolibarr. In Snipe-IT and Mautic it made no doubles, because those applications refuse or join a repeated record themselves. So **only Dolibarr, GLPI
and Kimai show that Solaceo avoids doubles**. (In Dolibarr the control first crashed twice on a form that opened late; I let it go on, as Solaceo does, and ran it again.)

## The runs in between

Each fix was followed by new runs, and several of those failed too: of the last two versions before the final one, 22 runs
passed and 2 failed. The worst was one real double record in GLPI: a list that broke off while the application restarted was taken for the
whole list, so a record seemed missing and was sent again. In a busy Snipe-IT run half the list was missed again, for another reason; this time Solaceo stopped, because records had vanished without a step of
its own. All results are in `runs/` beside the patch.

My own mistakes in the evaluation: one Kimai run never reached the application (wrong port) and does not count; one GLPI `very_late` run was spoiled because I started a second run on the same copy; six Snipe-IT
results of the version before last came from a half-edited copy of the code and are not used to support anything here.

## Who did what

- **Solaceo itself:** read the sheet; signed in and found the form, the list and the edit page; matched the columns; compared the 12 records that were already there; checked the approval before every
  send; added the rows; after a lost reply, a kill or a restart, found out what had arrived before sending again; compared every value at the end; asked when in doubt.
- **Supplied:** the request in structured form (the English reader stops at the web address), the kind of record, the address and the sign-in. The planning is trivial: one step per row.
- **Scripted by the evaluator:** the approvals a person would give, the faults, starting Solaceo again after a kill, and in Kimai and Mautic (after their first runs) a first sign-in to get past
  what they set up for a new account.
- **Written by Claude:** the browser tool, its list of words for the same thing ("Town", "City") and of words that sound like a change, and every fix between the runs. Solaceo did not find or
  repair its own faults.

## Limits

- The same author wrote the tool, the test and the faults, and knows these applications from training. For the check I had read their database column names, which resemble the form's.
- One kind of page: a form for one record and a list of records, in English, in a browser. No file import, no pictures, no desktop programs.
- Reading everything through edit pages takes time: 40 rows take 8 to 14 minutes.

## Conflicts with the plan

- "Move a spreadsheet into an **unfamiliar** test application": not yet met in the strict sense, since no first run finished.
- "Any false completion claim blocks wider rollout" (phase 10): by the fixed rules Mautic had such claims (all rows there once, but locks left behind). This track should stay in the sandbox.
- Opening links that change something breaks the spirit of phase 3. See above.

## Before a merge

The merged tree (main 9546c3c plus commit 586e402, the version before last) passes 3,276 tests, 17 skipped. My 32 tests pass on the final version. But the browser tests are skipped where no Chromium is installed, and overall coverage
then falls to 93.8%, below the repository's floor of 95%. With a browser my two modules are 89% covered, which puts the whole at about 95.0%, right at
the floor (worked out from two runs, not measured in one). So the test machine needs Playwright 1.56 and Chromium and a few more tests, or the browser parts need tests without a browser. I did not touch the floor.

## Parts

- `web_app.py`: signs in, finds the way, reads and adds records. `web_records.py`: the sheet, the comparison, the doubts and the run, on the shared `journal.py`. No shared file was changed.
- `evaluation/spreadsheet_move`: the task and its rules, the applications, the faulty proxy, the check, a test of the check, and the control.

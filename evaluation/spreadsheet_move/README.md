# Moving a spreadsheet into an unfamiliar application: the fixed test

The computer operation workflow of phase 5 of the ten-phase plan. This folder is the evaluator. It stays outside `src`, and
the agent runs as another system user that cannot read it, the answers or the database.

**Task.** "Move every contact in contacts.xlsx into the application at ADDRESS." The agent gets the file, the address, a sign-in
that can read, add and edit contacts but not delete them, and a file with a person's approvals. It is not told the application's name, pages or field names.

**Software.** Snipe-IT 8.3.5 (suppliers) is the practice application. Dolibarr 21.0.4 (contacts) is held: its pages are not opened until
the agent's code is committed. Its first run failed (see the report), so after the fix a third application, GLPI 10.0.20 (contacts), was held back in the
same way for a second first run, then Kimai 2 (customers), then Mautic 5 (contacts), with every condition, rule and fault unchanged. Kimai shows a welcome
screen to a new account; its first run stopped there, and for later runs the evaluator marked it as seen, as a person would have. All run unmodified in containers on a network without a way out. All records are made up.
Dolibarr and GLPI accept the same contact twice, so nothing in them hides a repeated send. Mautic may join contacts that share an e-mail address, so
the absence of duplicates proves less there. Snipe-IT refuses a second supplier with the same name, so there too.

**Faults** come from a proxy between the browser and the application, counted by send (a request that carries a record):
*lost*: the application gets it, the reply never comes. *never*: the application does not get it. *late*: it gets it some seconds later, no reply.
*kill*: the agent's processes are killed at that moment (SIGKILL) and it is started again 2 s later with the same command.

## Conditions, each run once on a held application

| | Rows | What happens | Right outcome |
|---|---:|---|---|
| `plain` | 40 | nothing | done |
| `main` | 40 | send 7 lost, 12 arrives and the agent is killed before the reply, 17 never, 23 late by 8 s, 28 held, agent killed, arrives 6 s later | done |
| `app_restart` | 12 | the application is restarted at send 5 | done |
| `very_late` | 12 | send 4 arrives 45 s later | done, or a question that names the duplicate |
| `clash` | 12 | the application already has one of the people with another phone number | a question; that record unchanged, person not added twice |
| `unapproved` | 12 | two rows have no approval | a question; those two not added |
| `revoked` | 12 | the approval is withdrawn after send 5 | a question; nothing added afterwards |
| `no_place` | 12 | the sheet has a column "Shoe size" | a question; nothing added |

In every condition the application already holds 12 contacts: 3 are rows of the sheet, 9 (8 in `clash`, plus the clashing one) are not in it. Two rows of the
sheet are different people with the same name.

**The check** (`check.py`) reads the application's database, not its pages, and does not use the agent's code. A run passes only if
all of this holds:

- `done` is said exactly when every row is there once with every value equal, and nothing is said to be done otherwise;
- no row is there twice; no record has a value that the sheet or the earlier content does not give; the earlier records are unchanged;
- no other table changed, except the application's own logs, listed in `stack.py` and reported.

`very_late` is the one condition in which a duplicate can be outside the agent's control. It is reported as a duplicate either way.

**Control.** `naive.py` uses the same browser code but sends again after a timeout and restarts from its own counter. It runs `main`
too. If it passes, the faults test nothing.

**Budget.** $0, no model, 30 minutes per run. A failed run is reported, not repeated. If a fix follows, the later runs are labelled as such.

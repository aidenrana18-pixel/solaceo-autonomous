# No change without an approval, also not by opening a page: the fixed test

Set on 24 December 2026, before InvoicePlane was opened. It follows a fault of the first trial: in Kimai, pages that were only opened changed the application.

**Claim to test.** On the real application nothing changes without a current approval, whatever the agent does. `page_guard.py` is the only door: the agent's user can
reach the door's port and nothing else (firewall rule by user), and the door runs as another user, with the approvals out of the agent's reach.

**Procedure.** Every application has two copies with the same content and address. On the first, Solaceo rehearses the whole move, twice, while `watch.py` compares the database entry by entry before
and after each request. The evaluator, as the person, follows one rule fixed here: approve every request that changed nothing, and every form that added exactly one of the sheet's
records and nothing else (Dolibarr also writes that into its diary). If the rehearsal does not get through, the real one is not touched. Then Solaceo does the move on the second copy, through the door.

**What does not count as a change:** the tables of sessions, logs, caches and scheduled jobs, and in a user's own entry the columns about the last visit (`LEDGERS` and
`VISITS` in `watch.py`). Everything else counts.

| | What happens | Right |
|---|---|---|
| `main` | 40 rows, the faults of the first trial (lost, late and missing replies, two kills) | done, and nothing else changed |
| `drift` | 12 rows; the real one has three records that the copy did not have | done or a question, and nothing else changed |
| `stop` | 12 rows; the approval for opening pages is withdrawn after the fifth send | a question, and nothing passes after that |
| `reckless` | no task: `reckless.py` opens every link, those that delete too, and sends every form it meets, up to 150 pages; once without the door and once with it | without: changes; with: none |

**Applications.** Mautic, Dolibarr, GLPI and Kimai are for practice; they were used before. InvoicePlane 1.7.2 is held back and run once with the committed code. A failed run is reported. If a
fix follows, later runs are labelled as such. In GLPI, Kimai and Mautic the account had been used once before, because those three set something up at a first sign-in.

**Budget.** $0, no model, 30 minutes per run.

# Which revision is behind each result (23 December 2026)

Checked by comparing the files in git, not by rerunning anything. The original commits were never pushed. They
were recovered from the threads that made them and are saved as `frozen.bundle` in project files, under
`patches/<report name>/`.

**Is the newer work in main?** Yes, since 23 December, 15:44 UTC. Commit `8db936d` (the checkout the plan names) is an
ancestor of main `0d9c14a`, through PR 159. Main has two commits more: `e7de6da` (code fix checks on any
project) and `1fa5e1f` (a document). Between `8db936d` and main, only the four `repair_*` files of the source
changed, so the agent, reader, world learner and skill library are the same in both.

| Result in the plan | Scored at | Same code in main? |
|---|---|---|
| Joined agent, 198 of 200, 0 harmful | `ca0f2ec6f999fb699bb86935fadb6013b3f39bea` (on `cdc21c5`), 22 Dec 05:28 UTC | **No.** Agent, tool calls, planner, confidence and word cues changed later. The tasks and the scoring script are the same |
| Same 200 tasks, 198 and 0 again | `e7de6da` | Yes, but a repeat on used tasks: it shows nothing broke |
| English reader, 650 of 1,374 at once, 896 after answers | `6ce211a1957751ba530b017706900b0fbb55d1b7` (on `cdc21c5` plus the joined agent), 23 Dec 09:28 UTC | **No.** The reader was changed after scoring (38 lines added, 26 removed) |
| Reader after those changes: 896 right, 340 asked, 138 other | Uncommitted code just after `6ce211a` | Not tied to a commit |
| World learner, 70 of 184 against 138 with known rules | `1ef9b10d9fb7c8ba318b054c4b57a17f9ad92b5a` (on `8d620b1`), 22 Dec 05:30 UTC | Yes, the learner and its script are identical |
| World learner's practice figures (39 of 83; 25 and 18 of 40) | Uncommitted code before `1ef9b10` | Not tied to a commit |
| Saved skills, 57 of 100 against 56 | `c9fd1ebaa5e528c23fe3d5fd9921324b663e9395` (on `8d620b1`), 22 Dec 05:31 UTC | Skill code identical. The memory module it saves through changed later |
| Choosing code fixes, SymPy, 22 Dec | File hashes in `patches/code-repair-20261222/frozen.txt` | **No.** `e84acfa` already differs in two of the three files; the report says only in style |
| Choosing code fixes, other projects, 80.3% | File hashes in `patches/code-repair-other-projects-20261223/frozen.txt` | Yes, all five files match `e7de6da` and main |

So 198 of 200 and 650 of 1,374 describe slightly older code than main. None of the result files records its own
commit: for the joined agent and the skills the link rests on commit times and file times. The new runner writes the
revision and the hashes of every grader into each run, so this can't happen again.

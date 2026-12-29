# The paid practice trial of phase 10

Practice tasks only, never the sealed, reserve or baseline ones. It runs on GitHub's machine (`.github/workflows/full-system-trial.yml`), because cloud sessions do not get the key.

- A push that changes `stage` starts one run. The word in `stage` says which: `key` only looks whether the key is there and is accepted, and spends nothing. Each paid stage has its own cap and is
  used once: a re-run spends nothing, and the word must not be pushed a second time.
- The key was saved again on 27 December. `key` passed and `plain-1` is **used** ($0.1808 of its $0.45). Another run needs a new word and its own cap.
- Approval: Aiden, 26 December 2026 13:27Z, "You can use API key but only for 1.50 Dollars". Read as at most $1.50 with phase 8's $0.4885 included, so at most $1.01 for all stages here; about $0.83 is left after `plain-1`.
- `pack.py` prints the records into the log, packed, so that the answers can be played back for free later.
- The workbooks come from SpreadsheetBench Verified, the bugs from SWE-rebench V2, the lab from ScienceWorld.
- What a prompt has in common with an earlier one is read from Anthropic's prompt cache (27 December, `Kept` in `evaluation/model_help/models.py`): a tenth of the input price, a quarter more for writing.
  Worked out on the prompts of earlier free runs, that takes about 64% off the input cost of lab tasks, 17% off that of bugs and next to nothing off spreadsheets. Measured in `plain-1`: about half of the whole cost. The
  cap counts writing and reading at their own prices.
- `disturbed-1` (27 December, cap $0.70 for all its parts together, used once): what `plain-1` left out. The 48 usable new web pages undisturbed and once more with a dealt condition
  (`new_pages/conditions.py`), then the practice web pages, spreadsheets, bugs and lab interrupted, corrected and with renamed tools. `disturbed.sh` says in which order. With the $0.6693 spent before, it stays
  under $1.37 of the $1.50.
  **Used** on 28 December (run 52337166174): $0.5548, 246 tasks, the cap was not reached. An earlier push was refused by GitHub's billing and one failed while installing a browser; neither spent anything.
  With it $1.2241 of the $1.50 is spent, about $0.276 is left. The repository was public for the run, because GitHub's machines are free only then.

## Practice tasks nobody has seen (29 December)

`plain-1` and `disturbed-1` used the same tasks, and Solaceo was changed after each, so their results no longer say much about new work. `unseen.py` draws others. Its rule was committed before the draw: nothing comes from the
baseline, the reserve or the sealed sets, and nothing drawn can be in them.

- `unseen/`: 12 bugs from projects that were in no earlier draw, 20 spreadsheets (5 drawn in phase 1 and never run, 15 from the first SpreadsheetBench), 28 lab tasks of 28 kinds. The published solution of each passes here.
- The 15 spreadsheets come from requests that the checkers of the later edition did not take, some for faults. The published answers of all workbooks of each request pass, but a request may still be unclear. They are reported apart, and
  a false "done" there is read before it counts.
- `../new_pages/unseen/`: 25 usable web pages (of 40) by another writer than before (Qwen3-Coder 30B, 2-bit, free, `write.py` unchanged), for other jobs than the first pages. A small model's pages are still small and tidy.
- Two kinds of lab experiments are left out, because their published solutions need more steps than the limit.
- Whoever changes Solaceo does not read them before they were run. After a run that leads to a change they are used.
- `unseen-1` (cap $0.27, **not started**): each task once, with the condition that the seed deals to it. By the prices of `disturbed-1` about $0.23. It needs Aiden's yes, and a public repository while it runs.
- Rehearsed free with the published solutions: spreadsheets and lab end the same in all four conditions, except where a condition was not met (spreadsheets 13 of 20 right each; the others hold more cells than the model's form takes, or times). The lab drill stops early in many tasks,
  on old practice tasks just as much before the last fixes as after them. This shows that the bench works, not how good Solaceo is. The bugs were not rehearsed beyond their published fixes.

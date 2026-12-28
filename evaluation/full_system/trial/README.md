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

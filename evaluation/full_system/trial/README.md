# The paid practice trial of phase 10

Practice tasks only, never the sealed, reserve or baseline ones. It runs on GitHub's machine (`.github/workflows/full-system-trial.yml`), because cloud sessions do not get the key.

- A push that changes `stage` starts one run. The word in `stage` says which: `key` only looks whether the key is there and spends nothing. Each paid stage has its own cap and is
  used once: a re-run spends nothing, and the word must not be pushed a second time.
- `stage` does not exist yet: Aiden has deleted the key from GitHub. Once it is there again, push `key` first, then `plain-1`.
- Approval: Aiden, 26 December 2026 13:27Z, "You can use API key but only for 1.50 Dollars". Read as at most $1.50 with phase 8's $0.4885 included, so at most $1.01 for all stages here.
- `pack.py` prints the records into the log, packed, so that the answers can be played back for free later.
- The workbooks come from SpreadsheetBench Verified, the bugs from SWE-rebench V2, the lab from ScienceWorld.

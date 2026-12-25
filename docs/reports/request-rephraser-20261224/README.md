# A free offline model that only rephrases requests (ten-phase plan, phase 2, rounds 3 and 4)

24 December 2026. $0, nothing on Aiden's Mac. Afterwards Aiden chose to have a pull request opened for the model part, switched off by default.

## Result

One new set of 120 request pairs (test-4), not opened while building. Two settings were named and frozen beforehand, and each was run once.
Both are reported and judged separately. They are not two tries at one result.

| Setting | Kept or asked | Broken | Handled in full, of 40: software, computer, research | Total | Verdict |
|---|---:|---:|---|---:|---|
| Main's reader with the fix, no model | 120 | 0 | 15, 6, 11 | 32 | **not passed** (computer has 6, 7 needed) |
| The same reader with the free offline model | 120 | 0 | 28, 22, 23 | 73 | **passed** |

"Handled in full" means that both requests of a pair were carried out as asked, or asked about where that was the only right thing. To pass, no pair
may be broken, and each track needs at least 7 of 40. The plan itself asks only for "preserve it or ask", which both settings met. The 7 is Claude's.

With the model, per kind of constraint, of 30: order 18, deadline 19, condition 18, forbidden action 18.

## All rounds

| Round | Version | Kept or asked | Broken | Software, computer, research | Total | Verdict |
|---|---|---:|---:|---|---:|---|
| 1 | rules only, 467e155 | 120 | 0 | 10, 3, 8 | 21 | not passed |
| 2 | rules only, e2696c0 | 120 | 0 | 4, 3, 4 | 11 | not passed |
| 3 | with the model, 6905f17 | 119 | 1 | 26, 22, 22 | 70 | not passed |
| 4a | rules only with the fix, 047a7c2 | 120 | 0 | 15, 6, 11 | 32 | not passed |
| 4b | with the fix and the model, 047a7c2 | 120 | 0 | 28, 22, 23 | 73 | passed |

Every round used its own new set. The sets differ, so small differences between rounds mean little.

## What the model did

- The reader sent it 147 of the 240 requests. 81 were then carried out as asked, 66 still ended in a question, none was broken.
- No request came out worse with the model. All 60 that the reader handled alone came out the same.
- Time in the model per request: 24 seconds in the middle, 39 at most, on 4 processor cores. The limit is 60.
- With the model the agent still asks about 99 of 240 requests. Without it, 180.

## How it works

1. The rule reader goes first. The model gets only what it could not work out, and only if the caller passes `rephrase=`. Without it nothing changes.
2. The model (Gemma 4 26B A4B, 10.5 GB, 4 processor cores) fills in a form. A grammar lets it write only the site's own work and checks and the times and
   numbers that stand in the request.
3. It fills in a second form, which starts by restating the request in plain words. Work and conditions must match. A limit in only one form is kept too.
4. Fixed checks without the model: no time, number, name or limiting word may be left over. Any doubt is a question to the person.
5. The agent then goes on as before: permissions, and a question before the first change. The model has no tools and can approve nothing.

Two forms by one model are not independent: a sentence it misreads the same way twice gets through. How to get and start it: `scripts/request_model`.

## Limits

- Claude wrote all four sets, the reader and the grader. The constraint wordings of sets 3 and 4 follow sentences by other people, some loosely.
- Nothing broken in 120 pairs does not mean that nothing can break. If the true rate were 2.5 in 100, a set of 120 would still show none about 1 time in 20.
- Simulated workspaces only. The model needs 10.5 GB on disk, about as much memory, and a server beside the agent.
- test-4 is now used. A later score on it is not evidence.

## Checks

- Frozen: commit 047a7c2 (main f3e14ec plus the model part), both agent links and the pinned model files, saved before the first run.
- test-4 matched its three published hashes. The first run's answers were not read before the second had finished.
- Repository tests on 047a7c2: 3,322 passed, 5 skipped. The 51 tests in `tests/test_web_records.py` need about 10 minutes here because they drive a browser.

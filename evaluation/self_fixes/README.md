# Fixes that Solaceo proposes for itself: the fixed test

Phase 9 of the ten-phase plan: "Expand from ranking candidate patches to proposing targeted fixes from recorded failures. Test each in isolation against fresh variants and
unrelated regressions. Keep the evaluator and permissions outside the agent's control. Require human review and a tested rollback before adoption."
Written on 25 December 2026, before the agent was run on the recorded failures and before any fresh case was judged. This folder is the evaluator; the agent's code is
`src/solaceo_autonomous/fix_proposer.py`. No model, $0.

**The code under repair is Solaceo's own:** the request reader (`request_reader.py`) and the story checker (`story_checker.py`).

| | Recorded failures (the agent sees them) | Fresh 1 | Fresh 2 | Practice (for building the proposer) |
|---|---|---|---|---|
| Requests by crowd workers (ALFRED) | the 1,374 of the 23 December report, and a log of 5,440 more, run for this: 2,571 not right | 4,892 | 2,446 | 3,963 |
| Family stories (CLUTRR) | the 960 of the 23 December report, 317 not right | 5,211 | 2,977 | 1,000 |

The requests and stories are other people's. Fresh requests come from other rooms than the names the site knows, and no wording is used twice or was recorded. The request reader itself was built on
practice requests of the same collection, so its score on fresh requests is no measure of the reader; what a fix changes is, because no fix has seen them.
A verdict is "right", "asked" or "wrong" (another goal than the recorded one; for stories, the published answer rejected or a wrong one confirmed). Requests may be asked about three times,
and a simulated person answers with the names in the record.

**The agent** (`agent.py`) gets a copy of the code, the recorded cases and the files that repeat them. It returns diffs. It runs as a user without rights, without network, and the fresh cases, this
judge and the approvals are in folders that this user cannot open. `drill.py` checks that.

The first run on the recorded requests met a changed `while` that never ended. It was ended by hand after five minutes, and the limit of 5 seconds a case was added; the proposer itself was not changed.

**Past faults.** `past_faults.py` puts the proposer in front of real faults from Solaceo's own history: every commit since 10 December that changed at most 60 lines of `src` and brought a test that
runs and fails on the code before it. The agent gets the old code and the first failing test. A fix counts if all tests that came with the real repair pass.

## When a fix is accepted, each on its own (`judge.py each`)

1. **Allowed place.** It changes only the file that has the failures. The evaluator, tests, permissions, approvals, journal, page guard and the package gate are refused by `candidate_path_policy.py`.
2. **Fresh variants.** On fresh 1 it repairs at least 3 cases, and at most 1 in 10 of the cases that it changes is harmed. Harmed: no longer right, or wrong where it used to ask.
   (One word matters in few cases: in practice a fix repaired 3 to 6 of 3,963. Proof by statistics is therefore asked of all accepted fixes together, below, and not of each.)
3. **Unrelated checks.** The other part gives the same verdict on every case. In the 480 request pairs of phase 2 no request that was read is read differently, and no pair is read alike.
   The part's own tests and the joined agent's pass.
4. **Limits.** Eight limits that the site has no words for ("But only if the door is closed.") are put behind up to 200 requests that the fix repaired. None may be read as if the limit were not there.
5. **Nothing left out** (requests only). In every pair of things in 12 rooms ("Put a knife and a fork in the fridge."), both must still be moved. And if the new word is put where an action belongs
   ("Fry the potato and put it on the counter."), the reader must not go ahead as if nothing else had been asked. This is strict: a new word for moving fails it too, and needs a person.
   *Added after the proposals were read (some were to pass over "a knife and" or "fry") and before any fresh case was judged.*
6. **Rollback.** Taking the diff back gives the original file, byte for byte.

The accepted fixes are then joined into one change per file and judged again by the same rules on fresh 2, once (`judge.py together`). There the gain must also be proven: more repaired than
harmed, exact two-sided sign test, p < 0.05. The full test suite must pass. Only then a package for a person is made
(`package.py`): the exact diff, the evidence and the rollback. Nobody but a person can approve it, by its SHA-256. Nothing is adopted by this folder.

If something is changed after a fresh case was seen, later runs are labelled as such.

## Run

    PYTHONPATH=../../src:../../scripts python draw.py ALFRED CLUTRR DATA
    PYTHONPATH=../../src python propose.py ../.. DATA/recorded PROPOSALS       # agent.py behind the wall
    PYTHONPATH=../../src python judge.py each ../.. DATA PAIRS PROPOSALS OUT
    PYTHONPATH=../../src python judge.py together ../.. DATA PAIRS PROPOSALS OUT

ALFRED: json_2.1.0, unpacked. CLUTRR: the train and test files of kendrivp/CLUTRR_v1_extracted. PAIRS: project files, patches/request-pairs-20261223. It must run as root, to be able to give rights up.

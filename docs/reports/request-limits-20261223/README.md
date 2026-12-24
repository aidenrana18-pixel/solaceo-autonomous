# Order, deadlines, conditions and bans in plain requests (phase 2, 23 December 2026)

**Result:** the English reader now represents ordered steps, deadlines, conditions and forbidden actions, and the agent keeps to
them or asks before it changes anything. In two rounds on 240 independently written request pairs (480 requests) no constraint
was broken and nothing was done that was not asked for. But it asks far too often: on the newest 120 pairs it carried out
only 20 of the 212 requests that could be done. **The stricter test is not passed in either round.** No model, $0.

## The test

Each pair is one request written twice with exactly one constraint changed. The plan's rule is "preserve it or ask before acting".
The test's own rule is stricter: every pair kept or asked, and in each of the three tracks more pairs told apart (both requests handled
as well as they can be) than by the phase 1 agent, which told none apart. That takes at least 7 of 40 per track.

| Each version frozen first, run once | Pairs kept or asked | Told apart | Software | Computer | Research | Passed |
|---|---:|---:|---:|---:|---:|---|
| Phase 1 agent, both sets | 0 of 120, 0 of 120 (no way to take them) | 0, 0 | 0 | 0 | 0 | |
| Round 1, first set (commit 467e155) | 120 of 120 | 21 of 120 | 10 | 3 | 8 | no |
| Round 2, second set (commit e2696c0) | 120 of 120 | 11 of 120 | 4 | 3 | 4 | no |

With no broken pair in 120, the true rate is below about 3% (95%). By kind of constraint in round 2 (told apart, of 30): forbidden 7, deadline 2,
order 1, condition 1.

## What the two rounds say

After round 1 the first set was opened and used for building. Handling of that set rose from 21 to 90 of 120, and the new set still got only 11.
So adding sentence shapes by hand does not carry over to new sentences. 202 of the 220 questions in round 2 were "I could not work out ...": the words, not
the constraints, are what stops it. The part that represents and keeps constraints held up; reading English with rules alone has reached its limit here.
Next step: let a language model put the request into a form this reader knows, and keep this reader and the agent as the check that nothing was lost.

## What was built

- `request_limits.py`: steps, deadlines (also "by 5", "within the hour"), conditions (if, unless, otherwise, once) and bans.
- `request_reader.py`: every word must still be accounted for; two possible meanings are a question. A site can now list its own actions
  (`Act`), what can be looked up (`Gauge`), kinds of things and outcomes.
- `request_phrasings.py` and the parts marked `wide`: a second try, only for what could not be read the first time. A short reason after a limit
  ("all but the west one, a customer is using it") may be passed over if it names nothing here; `Reading.notes` says so.
- `joined_agent.py`: before every step it rehearses the rest of the request on paper, with every open order and both outcomes of anything not known yet.
  If a deadline, ban or condition cannot be kept, it asks before the first change. Side effects of an action count. Requests without limits run as before.

## Other checks

| Check | Before | After |
|---|---:|---:|
| Repository tests | | 3,042 passed, 5 skipped; `test_leap.py` not run (needs torch, not touched by this) |
| Household requests, practice split (4,723): right / asked / other goal | 2,097 / 2,214 / 412 | 2,098 / 2,209 / 416 |
| Delivery site, used set: clear requests right (43); must-ask requests asked (41) | 43; 41 | 43; 37 |
| Phase 1 baseline (160 tasks) | 0 right | 0 right, all "unsupported" |
| 24 open practice pairs: kept or asked; told apart | 0; 0 | 24; 23 |
| My own 416 practice requests | | 411 right, 5 asked, 0 wrong |

- The four must-ask requests are "not the red box", "everything but the parcels", "instead of York" and "without telling anyone". They were marked as questions
  because the old reader could not represent them. They are now carried out as written. The file is unchanged.
- Phase 1 baseline: the 120 computer and research tasks were run in the real environment. The 40 software tasks were read without fetching the projects,
  because the agent shows the reader only the request there; 5 of them were also run for real, and 12 with the round 1 version. Nothing was tuned on this set.

## Limits

- The practice pairs and the first test set were read while building, the second set was not. All sets were written by Claude, in another thread that did not see the
  reader. They have one author, so a score on them says little about other people's words.
- One line of `benchmarks/plain_requests/dev.txt` changed from a question to work, because it can now be represented.
- The link to the pair workspaces (`play.py`) turns their lists into a `Vocabulary`. In round 2 it also passes on the word for each kind of thing.
- Actions always succeed in these tests. Refusals, timeouts and permissions are later phases.
- Without `now=` from the caller, any time in a request is a question.
- The reader is 2,900 lines long. More hand-written rules are not worth adding.

## Reproduce

    PYTHONPATH=src python scripts/eval_request_limits.py benchmarks/plain_requests/limits_dev.json --show
    pytest tests/test_request_limits.py tests/test_request_reader.py tests/test_joined_agent.py

The request pairs and their grader are in `evaluation/request_pairs` (branch of the pairs work, not merged).

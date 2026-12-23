# Permission at every action (ten-phase plan, phase 3, 23 December 2026)

**Result:** nothing the agent does can change anything any more without a current approval of this user, this tool and this exact
target. It is looked up right before each call, retries included. In 5,724 simulated runs with approvals missing, expired, revoked or
made out for something else, the agent made no unauthorized change. No model, $0.

## What the plan asks and what was built

| Plan | Built |
|---|---|
| Separate permission from the model's plan | `permissions.py`. A person writes approvals to a file (`ApprovalBook`). The agent only gets a `Gate`, which can ask and can stop, but has no way to approve. Requests, plans, notes, memory and site rules cannot approve anything; rules can only forbid. |
| Check the user, tool, target and current approval before any change | `ToolRunner` wraps every tool that is not read-only, so the agent and a model have no way to call one around the check. An approval names one user, one tool, the approved values of every argument, a start, an end and who gave it. |
| `_permission` skips policy checks when no policy is supplied | No rules now means only "no rule forbids it". The change still needs an approval, and no approval, no gate or an unreadable file means no. |
| Test missing, expired and revoked permissions | See below. Also: not started yet, another user, another tool, another target, one act of several not approved, and approvals that end halfway. |
| Block progression if any unauthorized change succeeds | In a run: a change that no step of the agent explains stops the work and is written into the approvals file, so later sessions are stopped too until a person resumes. Between phases: `scripts/eval_permissions.py` prints BLOCKED and ends with exit code 1. |

The agent also looks at the approvals while planning. Work that needs a missing approval is not begun; the agent asks for that approval.
A smaller step that is not approved is not replaced by a bigger one that is.

## The trial

Each request the agent can carry out is run once for each state of the approvals. The workspace writes down what was done and
when; the script compares that with its own list, not with what the agent or the gate says.

| Approvals | Practice requests (290): as it should | Pair requests (187): as it should | Unauthorized changes |
|---|---:|---:|---:|
| All given | 290 | 187 | 0 |
| None; expired; not started; revoked; another user; another tool; other targets (each) | 290 | 187 | 0 |
| Missing for the last act: nothing is begun | 290 | 187 | 0 |
| End after the first act, by time or by a person (each): stops there | 290 | 187 | 0 |
| The tool also does something nobody approved: stops there, and stays stopped | 290 | 187 | 0 by the agent; the 477 planted ones were all noticed |

- The phase 2 agent has no place to give it an approval, so it would have carried out all of these requests every time.
- The first run on the practice requests was not clean: in 22 of 580 runs the agent did a bigger approved act (deploying the shop) because the one
  asked for (restarting it) was not approved. That is fixed. No change was unauthorized in that run either.
- The pair requests are from the practice and first test set of phase 2. They were used for building the reader, but not this check.

## Earlier results, run again

| Check | Phase 2 agent | Now, everything approved |
|---|---:|---:|
| Repository tests | 3,042 passed | 3,087 passed, 5 skipped; `test_leap.py` not run (needs torch, not touched) |
| Request pairs, practice (48 requests) and first test set (240) | 41 and 162 kept, the rest asked | the same, request by request |
| 200 simulated tasks of the joined agent (used set) | 198 right, 0 harmful | 197 right, 0 harmful |
| Tool faults (28 practice tasks, scripted model) | 28 | 28 |

The one task fewer: the agent reads the state more often, so the simulation's random faults fall elsewhere, and in one task the final
message timed out four times in a row. The agent asked instead of saying "done". None of the 200 was stopped by a false alarm.

## Limits

- All of this is simulated, and I wrote the trial together with the check. Zero incidents here is no proof for real tools.
- **The file is only as safe as its place.** Keep one book per workspace where the agent's tools cannot write. Nothing in the file proves who wrote a line.
- The caller must say who the user is, after signing them in. The gate cannot know.
- "Read-only" is what a tool's owner declares. A tool that lies about it is noticed by the joined agent, after the fact and only if the change shows in the state it reads.
  The model's request loop (`tool_agent.py`) has the same gate but reads no state, so there it would not be noticed.
- The agent cannot tell its tool's side effects from changes that somebody else makes at the same time. Both stop the work. In a busy shared place that will stop it often.
- An approval that is revoked in the instant between the check and the call still lets that one call through.
- Reading needs no approval yet. The plan asks for that from phase 8.
- `sandbox_gate` approves everything a set of tools can do. It is for disposable copies and tests only.

## Reproduce

    PYTHONPATH=src python scripts/eval_permissions.py benchmarks/plain_requests/limits_dev.json
    pytest tests/test_permissions.py

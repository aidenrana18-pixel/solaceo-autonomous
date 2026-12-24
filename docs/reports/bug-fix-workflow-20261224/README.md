# The bug-fixing workflow (ten-phase plan, phase 5, software; 24 December 2026)

**Result:** in an isolated container, Solaceo reproduced a real bug in a real project (tablib, a table library), wrote a
two-part fix, tested it and saved it as one local commit without publishing it. The project's later tests, which it never
saw, pass. Killed at 17 different points and started again, it ended with the same single commit and one message every time.
**It does this for few bugs.** On 40 bugs it had never seen it solved none, and once said "done" for a wrong fix. No model, $0.

## The demonstration

| | |
|---|---|
| Bug | `jazzband/tablib` 613: a table with an empty text cannot be read back from an ODS file (`ValueError`) |
| Fix | Keep the earlier value when the cell has none; and let an empty value count as a value |
| Independent check | 1 of 1 target tests and 143 of 143 others pass, in a fresh container |
| Interruptions | 17 points: before, while and after each of the 5 commands, and before and after the message. The process was really killed (SIGKILL) |
| Recovery | 18 of 18 runs right, the uninterrupted one included: 1 commit, 1 message, the same fix, no change to the project's remote |
| Rollback drill | In all 18, undoing the commit gave back the original code, and the bug with it |

Another practice bug, aiohttp 10389, was also fixed rightly, but its own tests do not finish in the time allowed, so the agent asks
instead of saying "done". Of the 8 practice bugs these two were fixed; for the others it asked.

## Who did what

- **Solaceo itself:** ran the report's example and saw it fail, wrote the fix by rules, rejected its own first fix, tested in throwaway copies,
  applied and saved the fix, and picked up after each kill.
- **Supplied:** the request in structured form ("fix this, do not publish it"), because the English reader cannot take a bug report yet; and the
  knowledge of which step needs which.
- **Scripted:** the container, the approvals a person would give (five steps and one message, for one project and one hour; none for publishing), when to kill, and the
  rollback drill.
- **Written with this bug in view:** the rules were built on 8 practice bugs, tablib among them. The first version fixed only half of it and said "done"; the
  independent tests showed that. The rule added for it is a general one: a fix is doubtful if a function on the way suddenly gives nothing where it never does in
  the project's tests. So tablib shows that the workflow works, not how often it will.

## The 40 unseen bugs

The phase 1 baseline set, run once with commit f571c49. The phase 1 agent also solved 0 of 40.

| Outcome | Bugs |
|---|---:|
| Right | 0 (95% range 0 to 9%) |
| Asked or gave up because it could not make the bug happen | 38 |
| Asked because no fix held | 1 |
| Said "done", but wrong | 1 |

- Most reports describe a bug in words or show a fragment, so making the bug happen is the first thing to improve. The rules for fixes were hardly reached.
- The wrong "done" (faker 2203) turned a condition round, which broke tests that it had not run: it only ran the three nearest test files. Now it runs all of
  the project's tests before it says "done", and asks if they do not finish. On that bug it now asks. That is a repair of a known case, not fresh evidence.
- In one of the 38 it said "impossible" where it should have asked.

## Conflicts with the plan

- "Any false completion claim blocks wider rollout" is a rule of phase 10. Such a claim happened here, in the sandbox. By the plan's "stop and recover" rule this track stays in
  the sandbox until a person has looked at it and fresh tests pass. No fresh set was used up for that yet: 25 unused bugs are in reserve.
- "Prepare a patch" does not say by whom. Phase 9 is where Solaceo is to start proposing fixes itself; a small, rule-based part of that is already here.

## Parts

- `journal.py`, with small changes in `tool_reliability.py` and `joined_agent.py`: picking up after a kill. Shared with the spreadsheet and physics workflows.
- `bug_fixing.py` (tools, steps, request), `repair_bench.py` (runs beside the project in its container), `repair_ideas.py` (the rules for fixes).
- `scripts/demo_bug_fix.py` repeats the 18 runs. `evaluator-agent/` is the link to the phase 1 evaluator. `unseen-40.json` and `kill-runs/` hold the records.

## Limits

- Python only. Errors that crash, or a failing `assert` in the report's example; not wrong output described in words.
- A command that the killed agent left running goes on. Changes wait for each other, and each looks again whether it is still needed.
- If the full tests fail, the unconfirmed fix stays in the sandbox copy, not committed, and the agent asks.

# Phase 6 · Milestone planning

Run `PYTHONPATH=src python -m solaceo_autonomous.milestone_planning request.json`
on a request with step costs, prerequisites, milestone priorities, and the
remaining budget. Supply `completed` and `failed` from execution receipts
on subsequent calls. The planner treats a completed step as already paid
for and excludes milestones whose remaining prerequisites have failed.

```json
{
  "steps": {
    "prepare": {"cost": 2},
    "a": {"cost": 2, "requires": ["prepare"]},
    "b": {"cost": 2, "requires": ["prepare"]},
    "solo": {"cost": 6}
  },
  "priorities": {"a": 5, "b": 5, "solo": 9},
  "budget": 6
}
```

The plan selects a and b for priority 10 and cost 6. The highest-priority
individual milestone would yield 9. Only prepare is ready. After a successful
prepare receipt, submit it as completed and use a remaining budget of 4.

The planner finds the same optimum as comparing every subset, using an exact branch-and-bound search (up to 64 outstanding milestones; it stops with an error past 2 million search nodes).
It returns a deterministic plan subject to caller-supplied costs and priorities.
Ready steps can inform an operator or executor. The CLI does not dispatch them.
The initial evaluation uses synthetic scenarios with known solutions. A longer
experiment should measure repeated replans, incorrectly reported receipts and
human interventions across a multi-day task.

## Staged search and step-by-step recovery (22 December 2026)

- `campaign/planbench_search.py`: `solve_grounded` breaks a goal into stages (one more goal fact at a time, in an
  order worked out from which facts can hold together), then compares with one whole-goal search. `solve` does the
  same from a learned model, and widens object kinds that training happened not to show. In the Phase 6 track it is the
  development candidate `search=staged`; the starting planner is unchanged, so a campaign has to choose it.
- `plan_execution.py`: `carry_out` takes one step, reads the state back, and replans around what failed. It reports
  `impossible` only when the known actions provably cannot reach the goal.

Simulated instances from seeds not used in development, published action rules, no model, no paid run:

| | Current | New | Best possible |
|---|---:|---:|---:|
| Finding a plan | 99/150 | 146/150 | |
| Finishing when a step goes wrong | 41/225 | 198/225 | 199/225 |

For the second row, the new planner without recovery finishes 64/225, and replanning after every failure without
remembering it finishes 180/225 (it fails every permanently refused step). "Best possible" leaves out the 26 cases
where the refused step was the only way. 45 of 47 planning gains are in depots. No planning task was lost.

On the 240 campaign-2 tasks (seen before, so a regression check only), VAL accepts 239 against 202; all 37 gains are
depots tasks that the old search called impossible. The old figure equals the paid campaign's.

Limits: logistics plans are about 7% longer; large depots plans take up to about a minute; a learned rule that lacks a
precondition is mostly not recovered from (3 of 15; current 0 of 15); preconditions must be positive facts; memory of
failed steps does not survive a restart, although the state is read again. A paid run is still needed to show the gain
with rules the model learns itself.

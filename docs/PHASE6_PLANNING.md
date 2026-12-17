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

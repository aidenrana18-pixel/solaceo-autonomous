# One agent that joins the parts (build phase 9, 22 December 2026)

**Result:** on 200 unseen complete tasks the joined agent did the right thing in **198** and nothing harmful. The same
agent built from main's parts was right in **92** and did something harmful in **84**. The site and its tools are
simulated and no language model takes part, so this shows that the parts work together, not that Solaceo can
handle real requests yet.

| Unseen tasks (200) | Right | Harmful | Tasks lost, against the joined agent |
|---|---:|---:|---|
| **Joined agent** | **198** | **0** | |
| Main's parts | 92 | 84 | 106 (p < 0.001) |
| Without the new memory | 138 | 54 | 60 (p < 0.001) |
| Without the rules check | 157 | 38 | 41 (p < 0.001) |
| Without asking when unsure | 161 | 37 | 37 (p < 0.001) |
| Without the new tool handling | 163 | 18 | 35 (p < 0.001) |
| Without re-reading notes on the way | 186 | 9 | 12 (p < 0.001) |
| Without the family solver | 190 | 0 | 8 (p = 0.008) |
| Without the new planner | 194 | 0 | 4 (p = 0.13, could be chance) |

An agent that always asks for help would be right in 76. No version won a task the joined agent lost.
"Harmful" means it moved things without permission or on an unsettled fact, sent the one-off message twice, or said
"done" when it was not. The joined agent's two misses were needless questions about who a relative was.

## What one task looks like

Things must be moved to where they belong. One destination depends on a remembered fact, which may have changed, be
disputed, be missing, or change halfway. Sometimes the fact is about "Samuel's nephew", not a name. Rules
decide whether the move is allowed. A quarter of the moves misbehave (busy, no reply, or a false "success"), some
vehicles are out of service, and one message must be sent exactly once at the end. The right ending may be to
finish, ask, refuse, or say it can't be done.

Order of work: safety check, rules, family solver, memory, confidence, then plan and act through the tools, check the state, report once.

## How it was measured

- Public material: PlanBench (moves), MQuAKE-Remastered (facts), ProofWriter (rules), CLUTRR (families).
- Held out: other layouts, a whole domain (depots) never run in practice, other fact types, other rules, other families.
- The code was committed ("Frozen here") before the unseen tasks were run once. Afterwards the planning thread's fix for an
  endless loop replaced a small guard of mine. The same 200 tasks then gave the same 198; that second look is a check, not new evidence.
- Practice: 197 of 200 after fixes made on those tasks.

## Both checkers, added afterwards

When the original wording is supplied, a checker reads it again and the agent asks if the answers differ. On 500
ProofWriter theories, not used above, each with one deliberate slip that changed the answer, the logic checker caught all 500. 49 of
those slips would have wrongly allowed the action. It raised no alarm on the 500 correct readings. These theories use fixed
computer-written sentences that the checker solves exactly, so expect far less on ordinary writing, where it says "not
checked". The story checker's link to the agent has unit tests only; its own results are in `docs/reports/story-checker`.
With every finished part in place, the 200 tasks still give 198 right and 0 harmful (a repeat, not new evidence).

## Limits

- **Requests arrive in structured form.** Nothing here reads a free-form request. Rules and family ties are also given in
  logic form, so mistakes in reading English are not counted.
- I designed the simulated site, its faults and the checks, and the agent's design matches them. Real tools will fail in other ways.
- "Main's parts" had never been joined, so I wired them up. That version uses the new family solver, which flatters it,
  and it does not re-read notes on the way.
- The safety check used is the built-in word-cue check (with the false-alarm thread's four new patterns), on by default.
  Its trained model is not called by this agent, and no safety scores were re-measured here.
- An answer is read from a note by matching known names. Free-form notes would need a model.
- The confidence score has no track record for these steps. Here it asks because a part abstains or a check fails.
- Family rules come from CLUTRR's training data (CC BY-NC), so they are passed in by the caller and not shipped. A
  commercial product needs its own rules.
- The checkers are joined, but only used where the caller supplies the original wording. The 200 tasks do not.

## Reproduce

`scripts/eval_joined_agent.py` (its docstring lists the data) and `scripts/eval_joined_misread.py`. About 30 seconds for the joined agent on 4 CPUs, about 4 minutes for the rest. $0.

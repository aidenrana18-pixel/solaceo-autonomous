# Learning an unfamiliar world's rules by trying things (22 December 2026)

**Result.** On 23 worlds kept aside, Solaceo explored without being told the rules, then planned for 184 new problems.
It solved **70** on average over three runs (72, 77, 60). Trying random actions gave 28 (26, 32, 27), and a planner told
the published rules solved 138. All 209 plans it produced were valid. No model calls, $0.

It did better than random trying in 9 worlds, worse in 1 and the same in 13 (sign test over worlds, p = 0.02). It
used 577 attempts on average; random always used 1,000. In 7 worlds it solved as many as the planner told the rules.

**This is a prototype and is not connected to the agent.** It reaches about half of what is possible with known rules.

## What it does

`src/solaceo_autonomous/world_learner.py` sees objects, their kinds, the facts true now, and each action's name and
argument kinds. It works out what each action needs and changes. It looks for controlled experiments: situations that
differ from a known success in one condition. The learned rules then drive a planner. `pursue` does both at once and
keeps learning while it acts. Until now, every planner here was given its rules or had a model read them from text.

## How it was measured

- Worlds: public planning-competition problems (AI-Planning/classical-domains 4bd0b42) with plain rules. They were
  drawn into 12 practice and 24 kept-aside worlds before any code was run. Two were dropped when their files were read,
  before any result, because the test harness cannot read them.
- It explored the two smallest problems of a world (1,000 attempts at most), its rules were frozen, and it planned for
  the next eight, with 3 seconds each. VAL, an outside checker, judged every plan on the published files.
- Code was frozen at local commit 1ef9b10, then the kept-aside worlds were run once. Nothing was tuned afterwards.
- Practice worlds, one run, 2 seconds each, before one last change to when exploring stops: 39 of 83, random 25,
  told the rules 63.

Solved out of 8, one number per run:

| World | Argument kinds stated | Told the rules | This learner | Random trying |
|---|---|---:|---:|---:|
| blocks | no | 8 | 8, 8, 8 | 8, 8, 8 |
| blocks-3op | no | 8 | 1, 1, 1 | 1, 1, 1 |
| data-network | yes | 7 | 0, 0, 0 | 0, 0, 0 |
| depot | no | 2 | 0, 0, 0 | 0, 0, 0 |
| driverlog | no | 8 | 0, 8, 0 | 0, 0, 0 |
| elevators | yes | 8 | 8, 8, 0 | 0, 0, 0 |
| floortile | yes | 0 | 1, 1, 1 | 0, 0, 0 |
| ged | no | 8 | 1, 1, 1 | 1, 1, 1 |
| gripper | no | 8 | 8, 8, 8 | 0, 0, 0 |
| hiking | yes | 5 | 2, 0, 0 | 0, 6, 0 |
| logistics | no | 8 | 8, 8, 8 | 0, 0, 0 |
| movie | no | 8 | 8, 8, 8 | 0, 0, 0 |
| no-mystery | no | 5 | 0, 0, 0 | 0, 0, 0 |
| nomystery | yes | 5 | 5, 5, 5 | 0, 0, 0 |
| parking | yes | 0 | 0, 0, 0 | 0, 0, 0 |
| rovers | yes | 8 | 1, 1, 0 | 0, 0, 1 |
| satellite | no | 8 | 0, 0, 0 | 0, 0, 0 |
| scanalyzer | yes | 5 | 5, 4, 4 | 0, 0, 0 |
| storage | yes | 8 | 8, 8, 8 | 8, 8, 8 |
| tetris | yes | 2 | 0, 0, 0 | 0, 0, 0 |
| thoughtful | yes | 3 | 0, 0, 0 | 0, 0, 0 |
| visitall | yes | 8 | 8, 8, 8 | 8, 8, 8 |
| zenotravel | no | 8 | 0, 0, 0 | 0, 0, 0 |

## Limits

- **The main failure is an action that never works even once.** Without one success there is nothing to learn from. This
  happened in 12 of the 23 worlds in at least one run, mostly for actions with many arguments or a rare precondition.
- Results vary by run: driverlog went 0, 8, 0 and elevators 8, 8, 0.
- Random trying picks arguments of the right kinds but nothing smarter, so it is a weak comparison. The learner has not
  been compared with OLAM, the published method it follows, nor with a language model.
- The state must be fully visible, actions must behave the same every time, and effects must involve only the action's
  own arguments. Real tools often break these. Actions seen to break them are reported and left out of plans.
- "impossible" from the planner is only as true as the learned rules. Do not report it to a person as a fact.
- These are public worlds. The code uses no world names, but its author (Claude) knows many of them.
- `pursue` was tried on five practice worlds only: 25 of 40 starting from explored rules, 18 of 40 starting cold.

## Next

1. Get a first success sooner: carry over what an argument probably is from actions already understood, or let a model
   suggest first tries from action names. The second needs a model.
2. Compare with OLAM on the same worlds. Choose fresh worlds for the next test, as these are now used.
3. ARC-AGI-3, the public test of this ability. Not tried here. Its games come from its own site, which
   is not on this workspace's allowed list, and its screens would first have to be turned into facts.

Reproduce: see the top of `scripts/eval_world_learner.py`; add `--split held-out --arms given active random --seeds 3
--seconds 3`. Per-problem results are in `heldout.json`.

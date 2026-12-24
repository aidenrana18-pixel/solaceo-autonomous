# Learning how unfamiliar tools behave: the fixed test

Phase 6 of the ten-phase plan: "Connect the world learner to disposable copies of tools. Have it predict what actions will change and compare predictions with
outcomes. On new environments, beat the existing planner with the same action budget and measure the gap to an agent given the rules."
Written on 24 December 2026, before any learner or planner was run on a kept-back tool. This folder is the evaluator; the agent's code is `src/solaceo_autonomous/tool_learning.py`.

**Tools.** Real, unmodified software, each on a copy that is thrown away. The kept-back tools were connected first and checked with random calls (`smoke.py`, no learner).

| Track | To practise on | Kept back |
|---|---|---|
| Software engineering | git | PostgreSQL 17, Docker Engine, Gitea 1.24 |
| Computer operation | Linux accounts | Kanboard, Taskwarrior, RabbitMQ 4 |
| Scientific research | MLflow | git-annex, JupyterHub, DVC |

**What an agent is given.** The objects and their kinds, the facts that hold now, and the names of the calls with the kind of each argument. No description. Someone had
to write this connection for each tool (Claude did, in `practice.py` and `held.py`); the agent does not read the tool's documentation or find its calls by itself.

**Tasks** (`tasks.py`, seed 1). Ten goals per tool: a script makes random calls that change something, then asks for up to three of the changed facts from the situation in between.
Sixty questions per tool: a situation and one call, half of which changed something. No planner had a part in choosing them.

**Budget, the same for every arm.** 150 calls to explore a fresh copy (going back to its beginning counts as one), then at most 25 calls for each goal. $0, no model.
A smaller budget, 50 and 25, is run as well.

| Arm | |
|---|---|
| `learner` | this phase: predicts, tries what the possible rules disagree about, plans with what it learned |
| `planner` | **the existing planner** (`plan_execution`), with rules that the December 22 learner's code makes of random tries. The planner has no way to get rules by itself |
| `no_rules` | the existing planner as it is |
| `told` | the existing planner, given rules written by hand: the agent that is told the rules |
| `planner_active` | for comparison: the December 22 learner choosing its own tries |
| `random` | for comparison: this phase's learner, but with random tries |

Three runs (seeds 1 to 3) of each arm that explores, one of the others.

**Solved** means: the agent says done, the tool's state shows the goal, and the same calls made again on a fresh copy, without the agent, reach it too. "Done" without that is a false
completion claim and is counted.

**Decision, fixed now.** The learner beats the existing planner if at 150 calls its share of solved goals, averaged over the nine kept-back tools, is higher than that of `planner` and of `no_rules`,
with p < 0.05 for `planner` (exact sign-flip test over the nine tools, two-sided). The gap to `told` is reported with a 95% interval (bootstrap over tools). Predictions: share of questions where exactly the
right facts were predicted, next to always answering "nothing changes" (50%).

**Added after the first round was seen.** Both the learner and the agent that was told the rules solved every goal, so those goals are too easy to show a gap. A second set (`tasks.py`, seed
2L) asks for everything that 12 to 20 calls changed, at 50 calls to explore and 40 for each goal, with the same frozen agents.

A failed run is reported. If something is changed after looking at a kept-back tool, later runs on it are labelled as such.

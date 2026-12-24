# Learning how unfamiliar tools behave (ten-phase plan, phase 6; 24 December 2026)

**Result.** On nine real tools it had never seen, Solaceo worked out by trying what each call needs and changes, and then solved **270 of 270** goals. The existing
planner solved **207 of 270** with the same number of calls (better in 8 tools, equal in 1; p = 0.008), and 0 of 90 without learned rules. An agent that was told the rules solved 90 of 90.
On longer jobs a small gap to that agent shows: 176 of 180 against 90 of 90. No false "done" in any run. No model, $0.

**What it does not show.** The worlds are small (4 to 8 objects, 9 to 17 kinds of call). Someone still has to connect each tool by hand: Claude wrote for every tool which calls there are and how its state is read.

## What the plan asked for

| Plan | Done |
|---|---|
| Connect the world learner to disposable copies of tools | Yes, 12 tools: 3 to practise on, 9 kept back. The December 22 learner could not say what real tools do (a deletion that takes other things along), so `tool_learning.py` carries it over |
| Predict what actions will change, and compare | Before every call. In the first 25 calls 73% of the predictions were right, after 150 calls 99.8% |
| Beat the existing planner with the same action budget on new environments | Yes, see below |
| Measure the gap to an agent given the rules | None on the first goals, which were too easy to show one. 2 points on the longer jobs (95% interval 0 to 6) |

## Results

Test fixed in writing before any kept-back tool was tried (`evaluation/unfamiliar_tools/README.md`). Share of goals solved, average over the nine tools. Everything solved was repeated on a fresh copy without the agent.

| | 150 calls to explore | 50 calls | Longer jobs, 50 calls |
|---|---:|---:|---:|
| **This phase's learner** | **100%** (270 of 270) | **99%** (267 of 270) | **98%** (176 of 180) |
| Existing planner, rules made from random tries | 77% (207) | 76% (204) | 61% (110) |
| Existing planner as it is, no rules | 0% (0 of 90) | | |
| Told the rules by hand | 100% (90 of 90) | | 100% (90 of 90) |
| Compared only: December 22 learner choosing its own tries | 56% (150) | | |
| Compared only: this phase's learner, random tries | 93% (250) | | |

The longer jobs were added after the first round was seen, with the same frozen code: everything that 12 to 20 calls had changed. They are new goals on tools that were no longer unseen.

| Kept-back tool | Learner | Existing planner | Longer: learner | Longer: planner |
|---|---:|---:|---:|---:|
| PostgreSQL | 100% | 77% | 90% | 50% |
| Docker Engine | 100% | 80% | 90% | 35% |
| Gitea | 100% | 80% | 100% | 70% |
| Kanboard | 100% | 80% | 100% | 55% |
| Taskwarrior | 100% | 47% | 100% | 35% |
| RabbitMQ | 100% | 87% | 100% | 90% |
| git-annex | 100% | 43% | 100% | 20% |
| JupyterHub | 100% | 100% | 100% | 100% |
| DVC | 100% | 97% | 100% | 95% |

**Predictions on 60 separate questions per tool** (half of the calls change something): exactly right in 98.4% of 1,620 after 150 calls and 92.6% after 50. The existing planner's rules: 84.3%. The hand-written
rules: 98.0%, because some behaviour does not fit this form of rule. Always saying "nothing changes": 50%.

**Where the gain comes from.** Mostly from the new way of making rules: with random tries it already reaches 93%. Choosing the tries adds 7 points, but that is not certain with nine tools (p = 0.13).

## Working on the real thing

`for_agent` hands the learned rules to the joined agent, with approvals, journal and stop. In a drill, three jobs on each kept-back tool were rehearsed on one copy and done on a second one:

| | Right |
|---|---:|
| Killed (SIGKILL) after its second change and started again: finished, same final state as the rehearsal | 27 of 27 |
| One approval missing: it asked and changed nothing | 27 of 27 |
| Approvals withdrawn halfway: nothing changed after that | 27 of 27 |
| Rollback: everything back as it was, rehearsed and approved too | 20 of 20 |

In 7 of the 27 jobs the rehearsal found no way back with the tool's own calls (3 in DVC). There Solaceo cannot undo its work, and only a backup can. It did not try. The drill ran after the measured runs, with fresh explorations.

## Limits

- **The connection is written by hand**: the calls, their argument kinds, and how to read the state. It also decides what is a fact. The learner does not read documentation or find calls.
- The same author wrote the learner, the connections and the hand-written rules. The tools' behaviour is their own. The connections were written before the learner, and checked with random calls only.
- Goals come from random calls, not from people. Solved goals needed about 3 calls, in the longer set about 6.
- It must see the whole state, and it needs a copy that can be broken and reset. A rule is a guess about the copy: the real tool may differ. Then the agent stops at the first unexplained change, after it has happened.
- Effects two steps away are not learned: removing a Kanboard project closes the tasks in it, and it does not foresee that.
- The explorer does not try a call without a condition as long as nothing has been refused, so a rule can lack a condition until the first refusal. This was found in a unit test and left as it is, so that the code in main is the code that was measured.
- The nine tools and their goals are now used. A new first run needs other tools.

## Parts

- `src/solaceo_autonomous/tool_learning.py`, `tests/test_tool_learning.py`: the learner. `world_learner.py`, the planner and the agent are unchanged.
- `evaluation/unfamiliar_tools`: the tools, tasks, arms, scoring and drill. Measured with commit 0096840; the later clean-up gives the same calls, answers and rules (checked on three tools).
- `scores-150.json`, `scores-50.json`, `scores-long.json`, `drill.json`: the figures.

**For phase 7:** learned rules and rehearsed calls are in a form that the skill library can save with prerequisites and checks.

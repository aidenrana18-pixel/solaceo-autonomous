# Transferring a skill to another track: the fixed test

Phase 7 of the ten-phase plan: "Connect the existing skill library to the planner. Save procedures with prerequisites, checks and failure conditions. Freeze each skill before
testing it on another track. Compare identical fresh tasks with the skill enabled and disabled under equal budgets. Test all six directions between the three tracks. Report wins,
losses and uncertainty separately. Require repeatable gains beyond the source track before claiming transfer."
Written on 24 December 2026, before the agent was run on any kept-back task. This folder is the evaluator; the agent's code is `src/solaceo_autonomous/cause_finding.py`.

**The work** is the plan's own example. Something worked, many things were changed at once, and now it fails. Find the changes that have to be put back, and leave the copy with only
those put back. The agent sees the names of the changes and may try any selection of them; a trial answers only "works" or "fails". Error messages are not used: the agent cannot read them.

| Track | A change is | "Works" means | Practice | Round 1 | Round 2 |
|---|---|---|---|---|---|
| Software engineering (`software.py`) | an edit between two published versions of a library | a test of the old version passes | 6 libraries | other libraries | other libraries |
| Computer operation (`computer.py`) | an edited row of a sheet, or a changed setting | the import is accepted, or a job gives the old result | SQLite, PostgreSQL | Redis, hledger, zsh, Beancount | MariaDB, Ledger, Radicale, bash |
| Scientific research (`research.py`) | a changed parameter of a simulation | the result is within a tolerance of the old one | Cantera H2/O2, WNTR Net3 | COBRA, pandapower case 30, REBOUND, MuJoCo cheetah | pandapower case 57, Cantera GRI 3.0, WNTR Net2, MuJoCo humanoid |

The programs are real and unmodified, and they decide what breaks. The libraries' edits and tests are their authors'. The edits of sheets, settings and parameters are drawn at random by a
script of Claude's, which also chose the environments. A task is kept if it works with everything put back and fails with nothing put back, whatever the cause is. Nobody wrote down a cause.
Libraries for which no such task was found in the latest versions are left out. No environment of a round was used in practice or in the other round, but four simulators return with another model.

**The skill.** `learn.py`, per track, on its own practice tasks only: half of them are solved one change at a time, without a limit; on these all short programs of the skill language are rehearsed
on paper; the five best are tried for real on the other half; the best is saved with its prerequisites, checks and stop conditions, if it needed fewer trials than one at a time.
(A first version rehearsed only on the solved tasks as they were and learned accidents of place, such as "all but the first two"; before any kept-back task was run, rehearsing with the
cause in other places was added and all three skills were learned again.) Then the files in `skills/` are frozen; the trial records their SHA-256.

**The arms**, on identical tasks, each with the same agent, tools, checks and budget:

| Arm | Library |
|---|---|
| `off` | empty: the planner's own way, one change at a time |
| `software`, `computer`, `research` | the one skill learned in that track |
| `untrained` (compared only) | a program drawn at random from the same list that the learners choose from |
| `textbook` (compared only) | the first half of the suspects, written by hand |

**Budget.** The median number of trials that one change at a time needed on all practice tasks of the three tracks together: **16 trials** (55 tasks). Each trial counts: the two that check the
prerequisites, those that check the result, and the one that leaves the copy repaired. Runs go on up to 60 to show what a larger budget would give. $0, no model.

**Solved** means: the agent says done within the budget, and `judge.py`, in a new process and on a new copy, without Solaceo's code or trials, finds that it works with the named changes put back,
fails as soon as any one of them is not, and that exactly these are put back in the agent's copy. "Done" without that is a false completion claim and is counted.
There can be several right answers; any of them counts.

**Decision, fixed now, for each of the six directions.** Transfer is claimed only if all of this holds:

1. in round 1 and in round 2, each alone, the skill solves more tasks than `off`, with p < 0.05 (exact sign test on the tasks where the two differ, two-sided);
2. over both rounds p < 0.05 after Holm's correction for six directions;
3. over the environments, because tasks in one environment are alike, p < 0.05 (exact sign-flip test on the mean gain per environment).

Wins, losses and a 95% interval (bootstrap over environments) are reported for every direction, whatever the outcome. If two tracks learn the same program, this is said, because their directions are
then one test. A gain that `untrained` gives too is not a gain of learning; this is reported next to the result and does not change the decision.

**Drills** (`drill.py`), as the plan asks for phases 5 to 7: a real kill in the middle, a missing and a withdrawn approval, and a rollback.

If something is changed after a kept-back task was seen, later runs are labelled as such.

## Run

    python3 -m venv SIM && SIM/bin/pip install cantera wntr six pandapower mujoco rebound cobra
    python3 -m venv APPS && APPS/bin/pip install beancount radicale
    apt-get install hledger ledger redis-server mariadb-server postgresql zsh sqlite3      # and dm_control 1.0.54, unpacked, for the MuJoCo scenes
    export SKILL_SIM=SIM/bin/python SKILL_APPS=APPS SKILL_SCENES=.../dm_control/suite SKILL_WORK=/tmp/skill-transfer PYTHONPATH=../../src
    python software.py round-1 arrow; python computer.py round-1 zsh_options; $SKILL_SIM research.py round-1 cobra_textbook   # draws tasks, already in tasks/
    python learn.py skills software computer research
    python trial.py skills OUT round-1; python trial.py skills OUT round-2; python score.py OUT BUDGET
    python drill.py skills OUT

## Seen after the test

`round-2.computer.bash_options.0` prints the folder it runs in, so it cannot be solved in another place than where it was drawn: every arm asked. The result that has to come back in
`round-1.computer.zsh_options.0` is empty. Both tasks stay in all counts. All tasks of both rounds are now used.

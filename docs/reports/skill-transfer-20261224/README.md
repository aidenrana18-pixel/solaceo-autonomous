# Transferring skills between the three tracks (ten-phase plan, phase 7; 24 December 2026)

**Result.** A skill that Solaceo learned in one track helped in another in **four of the six directions**. Into computer operation and into scientific research the gain was there in both rounds, and it
passed the bar that was fixed beforehand. Into software engineering it was not shown: more tasks were solved, but too few to rule out chance. No skill cost a task in any of the six directions
at the fixed budget, and there was no false "done" in 738 runs. No model, $0.

**What it does not show.** It is one kind of problem: find out which of many changes broke something. The three tracks learned nearly the same idea, "test about half of the suspects at once",
so the six directions are not six separate discoveries. That idea is textbook knowledge; new is that Solaceo found it itself, from its own solved tasks, and could use it elsewhere.

## The six directions

Tasks solved within 16 trials, checked independently. The same tasks, agent and budget; only the skill is switched on or off. `+` tasks won by the skill, `-` tasks lost.

| Skill from → used in | Round 1, off → on | Round 2, off → on | Both: + / - | Gain, 95% interval | p (corrected for six) | Transfer |
|---|---|---|---|---|---|---|
| Software → computer | 7 → 15 of 20 | 4 → 12 of 20 | +16 / -0 | 40 points (23 to 58) | 0.0001 | **yes** |
| Research → computer | 7 → 14 of 20 | 4 → 11 of 20 | +14 / -0 | 35 points (20 to 53) | 0.0004 | **yes** |
| Software → research | 7 → 18 of 20 | 8 → 16 of 20 | +19 / -0 | 48 points (25 to 73) | 0.00002 | **yes** |
| Computer → research | 7 → 18 of 20 | 8 → 16 of 20 | +19 / -0 | 48 points (28 to 73) | 0.00002 | **yes** |
| Computer → software | 5 → 7 of 23 | 0 → 4 of 20 | +6 / -0 | 14 points (5 to 28) | 0.06 | not shown |
| Research → software | 5 → 7 of 23 | 0 → 3 of 20 | +5 / -0 | 12 points (4 to 25) | 0.06 | not shown |

The bar: more tasks solved with p < 0.05 in each round alone, p < 0.05 over both after correction, and p < 0.05 over the environments. The intervals come from drawing environments, of which there are
only 8 in computer operation, 8 in research and 19 in software.

**What a skill costs.** Where the cause is found quickly anyway, a skill needs a few trials more: in 1 to 7 of the 40 or 43 tasks per direction. In a typical task it saved 8 to 20 trials.

## The skills

| Learned in | Program | In words | Own practice, trials per task |
|---|---|---|---:|
| Software | `zip_with(max, x, reverse(x))` | the later half of the suspects | 69 → 17 |
| Computer | `filter_position(not even, x)` | every second suspect | 43 → 15 |
| Research | `filter_position(not even, reverse(x))` | every second suspect, counted from the end | 18 → 8 |

Each was found among 116 short programs, by rehearsing on 8 to 10 tasks that had been solved one change at a time, and then tried for real on 7 to 10 others. It is stored in the existing skill
library with what has to hold before it is used, what is checked, and when to stop. The planner chooses it when that holds and goes on by itself if it fails. The files were frozen before the test;
their fingerprints were the same afterwards.

## Compared with other ways to choose

Solved within 16 trials, both rounds:

| Used in | One at a time | Untrained program | Skill from software | from computer | from research | Textbook half |
|---|---:|---:|---:|---:|---:|---:|
| Software (43) | 5 | 7 | *19* | 11 | 10 | 14 |
| Computer (40) | 11 | 17 | 27 | *25* | 25 | 25 |
| Research (40) | 15 | 24 | 34 | 34 | *31* | 34 |

(*Italic*: the track's own skill, no transfer.)

- **Part of the gain is not learning.** A program drawn at random from the same list also beat one change at a time in computer operation and research, because it too tests several suspects
  at once. The learned skills beat it there as well (p 0.002 to 0.008), so learning adds to that.
- **A skill from elsewhere was as good as the own one in computer operation and research**, and as good as the textbook way.
- **In software the own skill was clearly better** (19 against 11 and 10). Edits that belong together lie side by side; the later half keeps them together, every second suspect tears them apart. That is
  the likely reason why transfer into software fell short. It was seen afterwards and not tested.
- With more trials the skills help in software too: at 60 trials 34 and 30 of 43, against 16. This was not the fixed budget, so it counts as a hint only.

## How the test was made

- **Tasks:** 123 kept-back tasks in 35 environments with real programs: 19 Python libraries between two published versions, with their own tests; imports and settings in Redis, hledger, zsh, Beancount,
  MariaDB, Ledger, Radicale and bash; simulations with COBRA, pandapower, REBOUND, MuJoCo, Cantera and WNTR. What breaks is decided by these programs. Everything is described in
  `evaluation/skill_transfer/README.md`, which was written, with the bar, before the agent saw a kept-back task.
- **Budget:** 16 trials, the median that one change at a time needed in practice. Runs went on to 60 trials.
- **Check:** `judge.py` tries every claim again on a new copy, without Solaceo's code or trials.
- **Drills** on nine round-2 tasks, each with a skill from another track: killed (SIGKILL) in the middle and started again, 9 of 9 finished right and tried nothing twice;
  without an approval nothing was tried, 9 of 9; after a withdrawn approval nothing more was tried, 9 of 9; everything put back as it was before the repair, 9 of 9.

## Faults and limits

- **Claude made most of it:** the environments, the random edits of sheets, settings and parameters, the way a trial's answer is used, and the wording of the conditions of a skill. Solaceo found the
  program that chooses the next trial. Without a skill the agent uses the same way of reasoning, one change at a time.
- **The learner was changed once** before the test. The first version learned accidents of place from its few tasks ("all but the first two"). Now it also rehearses with the cause elsewhere.
- **Tasks in one environment are alike.** Several libraries gave tests that break for the same reason (itsdangerous, Jinja2, lark). The environments are therefore tested separately as well.
- **Two tasks were badly drawn.** `bash_options.0` compares the name of a folder and cannot be solved outside of the place where it was drawn; every arm asked, rightly. In `zsh_options.0` the "result" that has
  to come back is empty. Both were kept and count the same for every arm.
- Four of the eight research environments use a simulator that was seen in practice or in the other round, with another model.
- The agent sees only "works" or "fails". A person would often read the cause in an error message.
- At most 64 changes; a trial must give the same answer twice; every trial needs a copy that may be broken.
- The 123 tasks are now used. A later version needs new ones.

## Files

`src/solaceo_autonomous/cause_finding.py`, `tests/test_cause_finding.py`, `evaluation/skill_transfer` (evaluator, tasks, frozen skills). `scores.json` has all counts, `drill.json` the drills.
The result of every single run is in the project files under `patches/skill-transfer-20261224`.

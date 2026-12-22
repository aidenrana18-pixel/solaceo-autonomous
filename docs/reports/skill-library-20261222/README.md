# Reusable program skills, 22 December 2026

**Result: the main test was not passed.** On 100 unseen problems, Solaceo solved 57 with its learned
skills and 56 without (1 gained, 0 lost, p = 1.0). Saved skills did keep working, and combining them
helped on problems built from learned rules.

## What was built

Earlier skills were text tips, and past trials found no gain from them. These skills are small programs in
a safe language (`skill_language.py`). `skill_library.py` finds a program from 8 examples and accepts it only
if it also fits 8 other examples. It saves the program as a solution, with numbers that can be changed, and
saves parts shared by several solutions as building blocks. Skills are stored through `grounded_memory` in
their own file and are re-checked on every load. No model is involved. Nothing calls this code yet.

## How it was tested

- Problems: the 250 number-list rules of BIG-bench `list_functions` (Apache-2.0), split at random:
  120 to learn from, 30 for practice, 100 unseen. Each has about 32 examples; 16 are shown, the rest score the answer.
- The design was tuned on practice problems and 40 of the learning problems. There it scored 47 of 70 against 43 of 70.
- The unseen set was scored once, at 60,000 tries per problem, after the code was committed. A first attempt
  crashed while learning, before any unseen problem was scored; the fix refuses programs over 70 steps.

## Results

| Unseen problems (100) | Right | Wrong | No answer |
|---|---|---|---|
| No skills | 56 | 3 | 41 |
| Learned skills | 57 | 3 | 40 |
| Building blocks only | 56 | 3 | 41 |
| Random blocks (control) | 56 | 3 | 41 |
| No skills, 5 times the work | 65 | 3 | 32 |

- With less work the result is the same: 48 against 49 at 6,000 tries, and 51 against 52 at 18,000.
- Saved solutions answered 21 of the 57 directly, but plain search could already solve 20 of those.
- Five times the search work helped more than skills did.

| Learned rules applied one after another | No skills | Learned skills | Paired test |
|---|---|---|---|
| Two rules (60 problems) | 39 | 58 | 19 gained, 0 lost, p = 0.000004 |
| Three rules (40 problems) | 9 | 17 | 8 gained, 0 lost, p = 0.008 |

These chains were written by us from rules the system had already learned, in the skills' own language, and
the code tries pairs of saved solutions directly. They show that combining works, not that it helps on outside problems.

**Old skills.** After each of four learning batches, every earlier solved problem was tried again: 72 of 72 were
still right at the end, and 71 of 72 when saved solutions were switched off.

## Limits and next step

- Only number-list problems were tested. The unseen set has now been read once, so it can't judge a next version.
- Building blocks added nothing on unseen problems. Most unsolved practice problems need an "if" rule or a step
  the language lacks. An attempt at solving by cases gained nothing on practice problems and was removed.
- Next: use saved solutions where the same or chained tasks recur, and test on a new outside set where problems share parts.

Re-run with `scripts/eval_skill_library.py`; full numbers are in `held-out.json`.

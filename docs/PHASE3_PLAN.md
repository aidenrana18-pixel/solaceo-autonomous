# Phase 3 plan: world model, first slice (test-impact prediction)

Written 17 Dec 2026, before any ground truth was collected.

**Question.** Can the system predict the consequences of an action on its own code, and get
better at it by learning from its prediction errors?

**Entities and action.**
- Entities (from `ast`, no model calls): source modules, functions, the import graph, a name-based
  call graph, and test files with the modules and names they use.
- Action: make one function raise on entry, as a synthetic mutation.
- Consequence: the set of test files with a failing test.

**Ground truth.** The real test suite runs on the mutated tree in a Modal CPU container
(`scripts/modal/world_model_runner.py`). One baseline run is made on the unmutated tree, and test
files already failing there are excluded. The system does not write the answer.

**Predictors** (`src/solaceo_autonomous/repo_world_model.py`):

| Predictor | What it does |
|---|---|
| `static` | Fixed probabilities by the strongest relation between the test file and the mutated function. The numbers below were chosen before any run. |
| `learned` | Failure rate per exact feature pattern, measured on training mutants only, smoothed toward the static prior (k = 4). |
| `base_rate` | The training failure rate for every pair. |
| `predict_all` | Probability 1 for every pair. |

Static prior, by strongest relation:

| Relation | Probability |
|---|---|
| Names the function | 0.80 |
| Reaches it through calls (up to depth 3) | 0.50 |
| Imports its module | 0.25 |
| Imports it transitively | 0.08 |
| None | 0.01 |

**Set.**
- 80 functions sampled with seed 0 from 738 eligible functions in `src/solaceo_autonomous`.
- They are split 40 train / 40 held out by a hash of the function id, so the split does not
  depend on results.
- Units of measurement are (held-out mutant, test file) pairs: about 40 × 84.
- The pre-registration file (`docs/reports/phase3/*.prereg.json`) records the mutants, the split
  and the static predictions with a SHA-256. It is written before the Modal runs start.

**Measures** on held-out pairs: Brier score (primary), log loss, AUC, and precision and recall at
0.5.

**Success.** `learned` has a lower Brier score than `static` and than `base_rate`, and its AUC is
not lower than `static`'s.

**Stop.** If two iterations of features or learning fail to beat `static` on held-out mutants, I
record the negative result in `docs/LEARNINGS.md` and move on. A second iteration must use a new
seed for its held-out mutants, because the first held-out set is then exposed.

**Cost.** 81 suite runs of about 1 minute each on 2-CPU containers, at most 20 at once. No GPU
and no paid model calls.

**Why this counts toward Phase 3.**
- It is a world model in the plan's sense: entities, actions and their consequences, with
  uncertainty. It makes predictions, compares them with outcomes and learns from the errors.
- It plugs into Phase 1: a self-repair candidate's predicted blast radius can be checked before
  paying for validation.

## Iteration 2 (pre-registered 17 Dec 2026, before its runs)

**What changes from iteration 1:**
- **New mutants.** 120 mutants with seed 1, drawn only from functions not used in iteration 1.
- **Four mutation kinds,** rotating: raise on entry, `return None` on entry, flip the first
  comparison, shift the first int or bool constant. These are harder: many mutants will break
  nothing at all.
- **New observed feature.** Before the mutant runs, one unmutated baseline run records per-test
  coverage contexts. The feature is whether each test file executed the function's body.
- **Import-time breakage is now counted.** pytest runs with `--continue-on-collection-errors`, so
  a mutant that breaks imports counts as failures of the affected files instead of being
  dropped.
- **The learned model also uses the mutation kind.** Its estimate is smoothed toward the
  kind-free pattern rate, which is in turn smoothed toward the static prior.

**Compared on held-out mutants (about 60 × 86 pairs):**

| Predictor | What it is |
|---|---|
| `static` | Iteration 1's hand-set prior |
| `learned_v1` | Iteration 1's 4 static features, refit on the new training half |
| `learned` | All 5 features plus the mutation kind |
| `coverage_rule` | Hand-set: 0.9 if the test file executed the function's body, else 0.01 |
| `base_rate` | The training failure rate for every pair |
| `predict_all` | Probability 1 for every pair |

**Success.** `learned` has a lower Brier score than both `static` and `learned_v1`, and its AUC is
not lower than `static`'s. I'll also report a 95% bootstrap interval over mutants and a
breakdown by mutation kind.

**Stop.** If `learned` does not beat `learned_v1`, the observed-coverage world model adds nothing
and I record that. Either way, this is the last tuning iteration on this slice; the next step is
putting the model to use in Phase 1.

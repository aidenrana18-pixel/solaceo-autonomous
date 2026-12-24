# Physics research workflow (ten-phase plan, phase 5, 24 December 2026)

**Result:** Solaceo carried out 30 of 40 new physics studies from pilot runs to conclusion, although each was killed twice on the way. A separate
runner confirmed 26 of them, under the rule fixed beforehand. In those 26 the prediction held 25 times and was wrong once. In the other 10 studies Solaceo
said that it could not make a useful prediction, and stopped. Nothing was done twice in any of the 40. No model, $0, nothing pushed.

## What happens in a study

Each question has the form "In walker, multiply gravity by 2 and change nothing else. By what factor does the first peak of the motion energy change?"

1. Solaceo runs 4 pilots. They go at most halfway to the change.
2. It writes down a prediction with a range. If the pilots leave more than a factor of 2 open, it stops and says so.
3. It runs the comparison: with and without the change, from the same 5 starting states, which no pilot used. Both are repeated with half the time step.
4. It writes down whether the prediction held.
5. The other runner takes the folder alone. It checks the order of events, repeats every run with its own code and another version of MuJoCo,
   and reaches its own verdict. It then tries 20 further starting states.

The software is MuJoCo, a widely used physics engine. The 10 scenes of the trial were made by others (dm_control, Gymnasium). None was used while building.

## The trial, run once

| 40 studies | |
|---|---:|
| Finished and confirmed by the other runner | **26** |
| of which the prediction held / was wrong | 25 / 1 |
| Finished, not confirmed: some values differ by more than 1% in the other runner | 4 |
| "I cannot predict this" | 10 |
| Broken evidence, repeated work, other stops | 0 |
| Interruptions (SIGKILL) survived | 72 of 72 |
| Frozen phase 1 agent on the same questions | 0 (all unsupported) |

- **The 4 unconfirmed ones** reached the same verdict and nearly the same ratio in both runners. The differences vanish when the other runner uses the
  lab's MuJoCo version, so they come from the engine's versions. By the rule fixed beforehand they still count as not confirmed.
- **The wrong one** (trial-023): predicted 0.72 to 0.83 times, measured 0.71.
- On 20 further starting states all 26 predictions held, the wrong one included (0.74).
- Where Solaceo named a direction (up, down or hardly any change), it was right in 19 of 21. The 2 misses had the right sign, but the change was under 5%.

**How good are the predictions?** Better than either simple guess, but these were often easy questions: in 15 of the 26 the change was under 5%.

| Guess | Within 5% of the measured result, all 26 | The 11 with a larger effect | Largest error |
|---|---:|---:|---:|
| Solaceo | 22 | 7 | 20% |
| "Nothing changes" | 15 | 0 | 172% |
| "In proportion to the change" | 6 | 6 | 443% |

Where the effect is larger, "in proportion" was nearly as often right. Solaceo's gain is that it can tell from its pilots which case it is in.

On practice (40 studies, seen while building): 28 finished and confirmed, 25 held, 2 wrong, 1 inconclusive, 12 not predicted.

## Interruptions and things that went wrong on purpose

| Drill (practice study) | Outcome |
|---|---|
| Killed at every line of the log, with the running simulation killed too or left to go on alone | 36 of 36 finished, nothing done twice |
| An approval is missing | nothing begun, Solaceo asks |
| An approval is revoked while it is down | nothing more done |
| A result is altered while it is down | stops; the folder is kept, rolled back to the start and the study done again |
| Somebody else writes a prediction while it is down | stops, and stays stopped |
| Six forged folders for the other runner (altered result or scene, prediction written after the comparison, a run done twice, wrong prediction called right, made-up numbers) | all six caught |

The lab does nothing against repeats: asked twice, it runs twice. Avoiding them is Solaceo's doing.
A kill can cost a half-finished run. Those stay in the log (21 in the trial) and gave no result.

## Who did what

| Solaceo itself | Written or supplied by Claude |
|---|---|
| The order of the steps, from what must come before what | What must come before what, and which runs a study consists of |
| The prediction and its range, from its own pilots | The method: carry four pilots on in three ways |
| The refusal to predict | The limit (a factor of 2) and the width factor, chosen on practice |
| The verdict on its own prediction | The question as a form (scene, parameter, factor, measure), the measuring code and the lab |
| Going on after a kill, not repeating, stopping at damage | Killing, restarting and approving; carrying out the rollback |

Solaceo did not think up the experiment, and it has no physical explanation for what it predicts. It extends a trend and knows how far to trust it.

## Where this differs from the plan, or falls short of it

- **Not independently authored.** Claude wrote the workflow, the task form and the other runner. Only the scenes are by others, and the studies were drawn at random.
  Phase 1 asks for independently authored tasks; none exist for this.
- **English was not used.** The current reader understands 0 of the 40 questions, so each study was handed over as a form.
- **Order of the phases.** Phase 2's stricter test is still not passed. This phase was started all the same.
- **The other runner** uses the same physics engine in an older version. A fault in MuJoCo itself would not show. The measurements of both were checked
  against a pendulum solved with SciPy: 0.02% apart at most.
- **The log proves order only if the lab is honest.** Whoever can rewrite the whole folder could also invent a prediction afterwards. An outside witness would be needed.
- Simulations repeat exactly. Real experiments with noise would need repeats and a different width.
- Scenes with bodies that float freely in 3D, or with ball joints, were left out.
- `controlled_study.py` is new. It uses the shared interrupt-and-resume part from the software bug-fix thread. Both need Aiden's approval before a merge.

## Reproduce

See `evaluation/physics_workflow/README.md`. The rules were committed as `40ae444`, the drawn studies as `6ec4153`, and then the trial was run.

# Physics workflow (ten-phase plan, phase 5, scientific research)

Solaceo predicts how one parameter changes a physics simulation, writes the prediction down, runs a controlled comparison and leaves a folder
from which another runner can reproduce or reject the prediction. Everything runs in disposable folders without a network. No model, $0.

| File | Whose | What |
|---|---|---|
| `src/solaceo_autonomous/controlled_study.py` | Solaceo | which runs to do, the prediction, the comparison, the conclusion |
| `lab.py` | the workspace | MuJoCo behind plain tools, the log. It does not prevent repeats |
| `work.py` | link | gives Solaceo the lab's tools |
| `draw.py` | trial | draws studies at random from scenes published by dm_control 1.0.54 and Gymnasium 1.4.0 |
| `trial.py` | trial | approves, kills, restarts, counts |
| `rerun.py` | the other runner | own code, MuJoCo 3.2.7 (the lab uses 4.2.0), shares nothing with Solaceo or the lab |
| `known_answer.py` | check of the two | against a pendulum solved with SciPy |
| `drills.py` | drills | kills at every line of the log, missing and revoked approvals, damage and rollback, forged evidence |

## Fixed before the trial (24 December 2026)

- **Practice:** 40 studies on 8 scenes. Seen while building; quote no score on them as evidence.
- **Trial:** 40 studies on 10 other scenes, drawn after this file was committed and run once.
- **A study** multiplies one parameter (gravity, mass, damping, spring stiffness, dry friction, fluid density or starting speed) by 0.4 to 3 and asks by
  what factor a measure changes. Solaceo gets no equations. Its pilots may go halfway to the change, not further.
- **Interruption:** SIGKILL twice per study where it gets that far, once among the pilots and once from the prediction on, at a drawn line of the log.
  In half of the cases a running simulation is left to go on alone.
- **Budget:** 4 pilot runs and 4 comparison runs per study, one hour of approvals.
- **Finished and confirmed:** Solaceo says done, the evidence is whole (one prediction, before any comparison; nothing done twice), the other runner gets the
  same values within 1% and the same verdict.
- **Counted separately:** prediction supported, rejected or inconclusive (depends on the time step); "cannot predict"; any other stop.
  A rejected prediction is a finished study with a wrong prediction, never a success of the prediction.
- **To compare:** the frozen phase 1 agent on the same questions, and two simple guesses, "no change" and "in proportion".

## Run

    pip install mujoco==4.2.0 numpy           # lab; a second environment with mujoco==3.2.7 numpy scipy for the other runner
    pip download --no-deps dm_control==1.0.54 gymnasium==1.4.0, unpacked into WHEELS/dm and WHEELS/gy
    LAB draw.py WHEELS trial trial.json
    PYTHONPATH=src python trial.py trial.json WHEELS LAB RERUN OUT
    PYTHONPATH=src python drills.py practice.json WHEELS LAB RERUN NEW_DIR
    RERUN rerun.py OUT/studies/trial-001      # anyone can do this with one folder

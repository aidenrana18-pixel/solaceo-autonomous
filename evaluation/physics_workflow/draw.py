"""Draw studies at random from physics scenes that other people published (dm_control, Gymnasium).

    python draw.py UNPACKED_WHEELS practice|trial OUT.json

The draw is fixed by the name of the set. A study is only set aside if the unchanged experiment gives nothing to
measure; how it reacts to the change is never looked at here.
"""
from __future__ import annotations

import json
import random
import shutil
import sys
import tempfile
from pathlib import Path

import lab

DM, GYM = "dm/dm_control/suite/", "gy/gymnasium/envs/mujoco/assets/"
SCENES = {
    "practice": [DM + "pendulum.xml", DM + "finger.xml", DM + "hopper.xml", DM + "reacher.xml", GYM + "inverted_pendulum.xml",
                 GYM + "swimmer.xml", GYM + "half_cheetah.xml", GYM + "walker2d_v5.xml"],
    "trial": [DM + "acrobot.xml", DM + "cartpole.xml", DM + "swimmer.xml", DM + "walker.xml", DM + "manipulator.xml",
              GYM + "inverted_double_pendulum.xml", GYM + "reacher.xml", GYM + "hopper.xml", GYM + "pusher_v5.xml", GYM + "point.xml"]}
SIZES = {"practice": 40, "trial": 40}
FACTORS = (0.4, 0.5, 0.7, 1.5, 2.0, 3.0)
WORDS = {"gravity": "gravity", "mass": "the mass of every part", "damping": "the damping of every joint", "density": "the density of the fluid",
         "stiffness": "the stiffness of every spring", "friction": "the dry friction of every joint", "start_rate": "the speed at the start",
         "peak_time": "the time until the motion energy first peaks", "peak_energy": "the first peak of the motion energy",
         "shift": f"the distance the centre of mass moves in {lab.WINDOW} seconds", "energy_later": f"the motion energy after {lab.WINDOW} seconds"}


def set_up(workspace: Path, task: dict, wheels: Path) -> None:
    """A fresh workspace: the task and the published model files."""
    source = wheels / task["source"]
    (workspace / "scene").mkdir(parents=True)
    shutil.copy(source, workspace / "scene")
    if (source.parent / "common").is_dir():
        shutil.copytree(source.parent / "common", workspace / "scene" / "common")
    (workspace / "task.json").write_text(json.dumps(task, indent=1))
    shutil.copy(lab.__file__, workspace / "lab.py")
    lab.write_log(workspace, "opened", files={str(f.relative_to(workspace)): lab.sha256(f) for f in sorted(workspace.rglob("*")) if f.is_file()})


def draw(name: str, wheels: Path) -> dict:
    rng = random.Random(f"physics-workflow-20261224/{name}")
    tasks, dropped, seen = [], [], set()
    while len(tasks) < SIZES[name]:
        source = SCENES[name][(len(tasks) + len(dropped)) % len(SCENES[name])]
        kind = rng.choice(("release", "kick"))
        what = rng.choice(("peak_time", "peak_energy", "shift") if kind == "release" else ("shift", "energy_later"))
        task = {"id": f"{name}-{len(tasks) + len(dropped) + 1:03}", "source": source, "scene": Path(source).name, "start": kind, "measure": what}
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp) / "w"
            set_up(place, task, wheels)
            task["parameter"], task["factor"] = rng.choice(lab.changeable(place)), rng.choice(FACTORS)
            (place / "task.json").write_text(json.dumps(task))
            usable = all(v is not None and v > 1e-9 for v in lab.simulate(place, "comparison", 1.0, False)["values"])
        task["question"] = (f"In {Path(source).stem}, multiply {WORDS[task['parameter']]} by {task['factor']} and change nothing else. "
                            f"By what factor does {WORDS[what]} change?")
        same = (source, kind, what, task["parameter"], task["factor"])
        if not usable or same in seen:
            dropped.append({**task, "why": "drawn twice" if same in seen else "the unchanged experiment gives nothing to measure"})
            continue
        seen.add(same)
        tasks.append(task)
    return {"tasks": tasks, "set_aside": dropped}


if __name__ == "__main__":
    out = draw(sys.argv[2], Path(sys.argv[1]))
    Path(sys.argv[3]).write_text(json.dumps(out, indent=1) + "\n")
    print(len(out["tasks"]), "drawn,", len(out["set_aside"]), "set aside")

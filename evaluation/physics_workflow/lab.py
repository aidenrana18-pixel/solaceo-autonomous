"""The physics lab: MuJoCo behind a few plain tools. It belongs to the workspace, not to Solaceo.

    python lab.py WORKSPACE '{"starts": "pilot", "factor": 1.0, "fine": false}'    # work.py calls this, with the lab locked

A workspace holds task.json, scene/ (the model files as their authors published them), log.jsonl and runs/.
The log is only ever added to. Each line carries the hash of the line before it, so that the order can be checked.
On purpose the lab does not protect anyone from repeating a run or a record: it does it again and logs it again.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

STEP = 0.001
WINDOW = 0.5  # seconds, for measures at a fixed time
LONGEST = 4.0  # seconds, for measures at an event
STARTS = {"pilot": 3, "comparison": 5}

# ------------------------------------------------------------------------------------- the log
def sha256(file: Path) -> str:
    return hashlib.sha256(file.read_bytes()).hexdigest()


def read_log(workspace: Path) -> list[dict[str, Any]]:
    """Every line, after checking the chain and that each result is still what was logged."""
    path = workspace / "log.jsonl"
    rows, last = [], ""
    for line in path.read_text().splitlines() if path.exists() else []:
        row = json.loads(line)
        if row["before"] != last:
            raise ValueError(f"line {len(rows) + 1} of the log does not follow the one before")
        last = hashlib.sha256(line.encode()).hexdigest()
        if row["event"] == "finished" and sha256(workspace / row["file"]) != row["sha256"]:
            raise ValueError(f"{row['file']} is not the result that was logged")
        rows.append(row)
    return rows


def write_log(workspace: Path, event: str, **what: Any) -> None:
    path = workspace / "log.jsonl"
    lines = path.read_text().splitlines() if path.exists() else []
    row = {"event": event, "at": datetime.now(UTC).isoformat(), **what,
           "before": hashlib.sha256(lines[-1].encode()).hexdigest() if lines else ""}
    with open(path, "a") as stream:
        stream.write(json.dumps(row, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


class Busy(Exception):
    pass


class locked:
    """Held while something changes the workspace. A simulation inherits it, so it also holds if whoever started it is gone."""

    def __init__(self, workspace: Path) -> None:
        self.path = workspace / ".lock"

    def __enter__(self) -> int:
        self.stream = open(self.path, "w")
        try:
            fcntl.flock(self.stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.stream.close()
            raise Busy("the lab is busy, try again") from None
        return self.stream.fileno()

    def __exit__(self, *_: object) -> None:
        self.stream.close()


# ------------------------------------------------------------------------------------- the physics
def load(workspace: Path, parameter: str = "", factor: float = 1.0) -> Any:
    import mujoco
    task = json.loads((workspace / "task.json").read_text())
    m = mujoco.MjModel.from_xml_path(str(workspace / "scene" / task["scene"]))
    m.opt.disableflags |= mujoco.mjtDisableBit.mjDSBL_ACTUATION  # motors stay off
    fields = {"gravity": [m.opt.gravity], "mass": [m.body_mass, m.body_inertia, m.dof_armature], "damping": [m.dof_damping, m.tendon_damping],
              "stiffness": [m.jnt_stiffness, m.tendon_stiffness], "friction": [m.dof_frictionloss, m.tendon_frictionloss]}
    if parameter == "density":
        m.opt.density *= factor
    for field in fields.get(parameter, []):
        field[...] *= factor
    mujoco.mj_setConst(m, mujoco.MjData(m))
    return m


def changeable(workspace: Path) -> list[str]:
    """The parameters that this scene has: those that are not zero."""
    m, task = load(workspace), json.loads((workspace / "task.json").read_text())
    there = {"mass": True, "gravity": any(m.opt.gravity), "damping": any(m.dof_damping.flat) or any(m.tendon_damping.flat),
             "stiffness": any(m.jnt_stiffness.flat) or any(m.tendon_stiffness.flat),
             "friction": any(m.dof_frictionloss) or any(m.tendon_frictionloss), "density": m.opt.density > 0,
             "start_rate": task["start"] == "kick"}
    return sorted(name for name, yes in there.items() if yes)


def start(m: Any, kind: str, seed: str) -> tuple[Any, Any]:
    """A starting state drawn from ``seed``: hinges turned at random, and with ``kick`` also turning."""
    import mujoco
    import numpy as np
    rng = np.random.default_rng(int(hashlib.sha256(seed.encode()).hexdigest()[:16], 16))
    q, v = m.qpos0.copy(), np.zeros(m.nv)
    for j in range(m.njnt):
        turn, rate, sign = rng.uniform(-0.5, 0.5), rng.uniform(1, 3), rng.choice([-1, 1])
        if m.jnt_type[j] != mujoco.mjtJoint.mjJNT_HINGE:
            continue
        at = m.jnt_qposadr[j]
        q[at] += turn
        if m.jnt_limited[j]:
            q[at] = np.clip(q[at], *m.jnt_range[j])
        if kind == "kick":
            v[m.jnt_dofadr[j]] = rate * sign
    return q, v


def measure(m: Any, q: Any, v: Any, what: str, step: float) -> tuple[float | None, list[float]]:
    """The value, and the kinetic energy every 10 ms as raw data."""
    import mujoco
    import numpy as np
    m.opt.timestep = step
    d = mujoco.MjData(m)
    d.qpos[:], d.qvel[:] = q, v
    mujoco.mj_forward(m, d)
    com = d.subtree_com[0].copy()

    def energy() -> float:
        mujoco.mj_energyVel(m, d)
        return float(d.energy[1])

    fixed = what in ("shift", "energy_later")
    seen, every = [energy()], round(0.01 / step)
    for _ in range(round((WINDOW if fixed else LONGEST) / step)):
        mujoco.mj_step(m, d)
        seen.append(energy())
        a, b, c = seen[-3:] if len(seen) > 2 else (0.0, 0.0, 0.0)
        if not fixed and b > 1e-9 and a < b >= c:  # the first peak, between the steps
            part = (a - c) / (2 * (a - 2 * b + c))
            value = (len(seen) - 2 + part) * step if what == "peak_time" else b - (a - c) * part / 4
            return value, seen[::every]
    if not np.isfinite(d.qpos).all() or not fixed:
        return None, seen[::every]
    mujoco.mj_forward(m, d)
    return float(np.linalg.norm(d.subtree_com[0] - com)) if what == "shift" else seen[-1], seen[::every]


def simulate(workspace: Path, starts: str, factor: float, fine: bool) -> dict[str, Any]:
    import mujoco
    task = json.loads((workspace / "task.json").read_text())
    m = load(workspace, task["parameter"], factor)
    values, energies, begun = [], [], []
    for n in range(STARTS[starts]):
        q, v = start(m, task["start"], f"{task['id']}/{starts}/{n}")
        v = v * factor if task["parameter"] == "start_rate" else v
        begun.append([q.tolist(), v.tolist()])
        value, energy = measure(m, q, v, task["measure"], STEP / 2 if fine else STEP)
        values.append(value)
        energies.append(energy)
    return {"starts": starts, "factor": factor, "fine": fine, "values": values, "begun_from": begun, "kinetic_energy_every_10ms": energies,
            "software": {"mujoco": mujoco.__version__, "python": sys.version.split()[0]}}


def run(workspace: Path, job: dict[str, Any]) -> dict[str, Any]:
    write_log(workspace, "started", job=job)
    out = simulate(workspace, **job)
    folder = workspace / "runs"
    folder.mkdir(exist_ok=True)
    file = folder / f"{len(list(folder.glob('*.json'))) + 1:03}.json"
    file.write_text(json.dumps(out))
    write_log(workspace, "finished", job=job, file=f"runs/{file.name}", sha256=sha256(file))
    return {"values": out["values"]}


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1]), json.loads(sys.argv[2]))))

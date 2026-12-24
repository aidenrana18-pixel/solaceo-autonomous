"""The other runner: checks a finished study from its folder alone. Shares no code with Solaceo or the lab.

    python rerun.py WORKSPACE [WORKSPACE ...]      needs only: pip install mujoco==3.2.7

It checks that the evidence is whole and in order, repeats every run with its own code and another MuJoCo version
from the recorded starting states, and reaches its own verdict. It then tries starting states nobody has used.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path
from statistics import median
from typing import Any

import mujoco
import numpy as np

PEAK_LIMIT, LATER = 4.0, 0.5  # seconds, as the task words them
CLOSE = 0.01  # a repeated value this close is the same
STEP_MATTERS = 0.02
FRESH = 20


class Broken(Exception):
    """The evidence cannot be used."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def need(ok: Any, what: str) -> None:
    if not ok:
        raise Broken(what)


def evidence(place: Path) -> dict[str, Any]:
    """The log and the runs, if they are whole, in order and fair."""
    rows, last = [], ""
    for line in (place / "log.jsonl").read_text().splitlines():
        rows.append(json.loads(line))
        need(rows[-1]["before"] == last, f"log line {len(rows)} does not follow the one before")
        last = digest(line.encode())
    need(rows and rows[0]["event"] == "opened", "the log does not start with the opening")
    need(sum(r["event"] == "opened" for r in rows) == 1, "opened more than once")
    for name, sha in rows[0]["files"].items():
        need(digest((place / name).read_bytes()) == sha, f"{name} was changed")
    task = json.loads((place / "task.json").read_text())
    runs: dict[tuple, dict[str, Any]] = {}
    records: dict[str, Any] = {}
    for n, r in enumerate(rows):
        if r["event"] == "finished":
            data = (place / r["file"]).read_bytes()
            need(digest(data) == r["sha256"], f"{r['file']} was changed")
            run = json.loads(data)
            key = (run["starts"], run["factor"], run["fine"])
            need(key == tuple(r["job"][k] for k in ("starts", "factor", "fine")), f"{r['file']} is not the run it was logged as")
            need(key not in runs, f"done twice: {key}")
            runs[key] = run
        elif r["event"] == "record":
            need(r["kind"] not in records, f"written twice: {r['kind']}")
            records[r["kind"]] = r["content"]
            need(r["kind"] != "conclusion" or n == len(rows) - 1, "something was done after the conclusion")
        elif r["event"] == "started" and r["job"]["starts"] == "comparison":
            need("prediction" in records, "a comparison was started before the prediction was written down")
        elif r["event"] == "started":
            need("prediction" not in records, "a pilot was started after the prediction")
    size = math.log(task["factor"])
    pilots = [k for k in runs if k[0] == "pilot"]
    need(all(math.log(k[1]) / size <= 0.5 + 1e-4 for k in pilots), "a pilot came nearer than halfway to the change")
    return {"task": task, "runs": runs, "records": records, "interrupted_runs": sum(r["event"] == "started" for r in rows) - len(runs)}


def scene(place: Path, task: dict[str, Any], factor: float) -> mujoco.MjModel:
    m = mujoco.MjModel.from_xml_path(str(place / "scene" / task["scene"]))
    m.opt.disableflags = int(m.opt.disableflags) | int(mujoco.mjtDisableBit.mjDSBL_ACTUATION)
    p = task["parameter"]
    if p == "gravity":
        m.opt.gravity = m.opt.gravity * factor
    elif p == "density":
        m.opt.density = m.opt.density * factor
    elif p == "mass":
        m.body_mass[:], m.body_inertia[:], m.dof_armature[:] = m.body_mass * factor, m.body_inertia * factor, m.dof_armature * factor
    elif p == "damping":
        m.dof_damping[:], m.tendon_damping[:] = m.dof_damping * factor, m.tendon_damping * factor
    elif p == "stiffness":
        m.jnt_stiffness[:], m.tendon_stiffness[:] = m.jnt_stiffness * factor, m.tendon_stiffness * factor
    elif p == "friction":
        m.dof_frictionloss[:], m.tendon_frictionloss[:] = m.dof_frictionloss * factor, m.tendon_frictionloss * factor
    else:
        need(p == "start_rate", f"unknown parameter {p}")
    mujoco.mj_setConst(m, mujoco.MjData(m))
    return m


def value(m: mujoco.MjModel, q: list[float], v: list[float], what: str, step: float) -> float | None:
    """Motion energy from the mass matrix, centre of mass from the parts: not the lab's way of getting them."""
    m.opt.timestep = step
    d = mujoco.MjData(m)
    d.qpos[:], d.qvel[:] = q, v
    full = np.zeros((m.nv, m.nv))

    def energy() -> float:
        mujoco.mj_forward(m, d)
        mujoco.mj_fullM(m, full, d.qM)
        return 0.5 * float(d.qvel @ full @ d.qvel)

    def centre() -> np.ndarray:
        mujoco.mj_forward(m, d)
        return (m.body_mass[:, None] * d.xipos).sum(axis=0) / m.body_mass.sum()

    if what in ("shift", "energy_later"):
        before = centre()
        mujoco.mj_step(m, d, nstep=round(LATER / step))
        out = float(np.linalg.norm(centre() - before)) if what == "shift" else energy()
        return out if math.isfinite(out) else None
    past = [energy()]
    while d.time < PEAK_LIMIT:
        mujoco.mj_step(m, d)
        past.append(energy())
        if len(past) > 2 and past[-2] > 1e-9 and past[-3] < past[-2] >= past[-1]:
            curve = np.polyfit([-1.0, 0.0, 1.0], past[-3:], 2)  # the parabola through the three highest points
            top = -curve[1] / (2 * curve[0])
            return float((len(past) - 2 + top) * step) if what == "peak_time" else float(np.polyval(curve, top))
    return None


def middle(control: list[float | None], changed: list[float | None]) -> float | None:
    if any(x is None or x <= 0 for x in [*control, *changed]):
        return None
    return median(b / a for a, b in zip(control, changed))


def fresh_starts(m: mujoco.MjModel, kind: str) -> list[tuple[np.ndarray, np.ndarray]]:
    rng, out = np.random.default_rng(20261224), []
    for _ in range(FRESH):
        q, v = m.qpos0.copy(), np.zeros(m.nv)
        for j in np.flatnonzero(m.jnt_type == mujoco.mjtJoint.mjJNT_HINGE):
            at = m.jnt_qposadr[j]
            q[at] += rng.uniform(-0.5, 0.5)
            if m.jnt_limited[j]:
                q[at] = min(max(q[at], m.jnt_range[j][0]), m.jnt_range[j][1])
            v[m.jnt_dofadr[j]] = rng.uniform(1, 3) * rng.choice([-1, 1]) if kind == "kick" else 0
        out.append((q, v))
    return out


def check(place: Path) -> dict[str, Any]:
    try:
        found = evidence(place)
        task, runs, records = found["task"], found["runs"], found["records"]
        out: dict[str, Any] = {"id": task["id"], "evidence": "whole", "interrupted_runs": found["interrupted_runs"]}
        if "prediction" not in records:
            need("conclusion" not in records, "a conclusion without a prediction")
            return {**out, "verdict": "no prediction"}
        prediction, change = records["prediction"], float(task["factor"])
        arms = {(f, fine): runs.get(("comparison", f, fine)) for f in (1.0, change) for fine in (False, True)}
        need(all(arms.values()), "the comparison is not complete")
        starts = arms[1.0, False]["begun_from"]
        rate = change if task["parameter"] == "start_rate" else 1.0
        for (f, _), run in arms.items():
            want = [[q, [x * (rate if f == change else 1.0) for x in v]] for q, v in starts]
            need(np.allclose(np.concatenate([np.ravel(np.concatenate(s)) for s in want]),
                             np.concatenate([np.ravel(np.concatenate(s)) for s in run["begun_from"]]), rtol=1e-12, atol=1e-12),
                 "the arms do not start from the same states")
        used = [s for k, r in runs.items() if k[0] == "pilot" for s in r["begun_from"]]
        need(not any(s in used for s in starts), "a pilot used a starting state of the comparison")
        # From here on with this runner's own code
        mine, off = {}, []
        for key, run in runs.items():
            m = scene(place, task, key[1])
            mine[key] = [value(m, q, v, task["measure"], 0.0005 if key[2] else 0.001) for q, v in run["begun_from"]]
            off += [abs(a - b) / max(abs(b), 1e-12) if a is not None and b is not None else (0.0 if a is b else math.inf)
                    for a, b in zip(mine[key], run["values"], strict=True)]
        ratio = middle(mine["comparison", 1.0, False], mine["comparison", change, False])
        fine = middle(mine["comparison", 1.0, True], mine["comparison", change, True])
        if ratio is None or fine is None or abs(math.log(fine / ratio)) > STEP_MATTERS:
            verdict = "inconclusive"
        else:
            verdict = "supported" if prediction["low"] <= ratio <= prediction["high"] else "rejected"
        plain, moved = scene(place, task, 1.0), scene(place, task, change)
        fresh = fresh_starts(plain, task["start"])
        wider = middle([value(plain, q, v, task["measure"], 0.0005) for q, v in fresh],
                       [value(moved, q, v * rate, task["measure"], 0.0005) for q, v in fresh])
        return {**out, "verdict": verdict, "ratio": ratio, "ratio_fine": fine, "prediction": [prediction["low"], prediction["high"]],
                "same_values": sum(x <= CLOSE for x in off), "values": len(off), "reproduced": max(off) <= CLOSE,
                "study_said": records.get("conclusion", {}).get("verdict", "nothing"),
                "agrees": records.get("conclusion", {}).get("verdict") == verdict,
                "ratio_on_fresh_starts": wider, "holds_on_fresh_starts": wider is not None and prediction["low"] <= wider <= prediction["high"],
                "mujoco": mujoco.__version__}
    except (Broken, OSError, ValueError, KeyError) as exc:
        return {"id": place.name, "evidence": "broken", "verdict": "cannot be used", "why": f"{type(exc).__name__}: {exc}"}


if __name__ == "__main__":
    for path in sys.argv[1:]:
        print(json.dumps(check(Path(path))), flush=True)

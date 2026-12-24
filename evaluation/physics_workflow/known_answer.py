"""Does the lab, and the other runner, agree with textbook physics? dm_control's pendulum, solved with SciPy instead of MuJoCo.

    python known_answer.py UNPACKED_WHEELS      needs mujoco and scipy

A 1 kg ball of radius 5 cm on a 0.5 m massless rod, damping 0.1: (m l^2 + 2/5 m r^2) a = m g l sin(angle) - 0.1 w, angle from upright.
"""
import math
import sys
import tempfile
from pathlib import Path

import draw
import lab
import rerun
from scipy.integrate import solve_ivp

INERTIA, LENGTH, DAMPING = 0.5 ** 2 + 0.4 * 0.05 ** 2, 0.5, 0.1

if __name__ == "__main__":
    worst = 0.0
    with tempfile.TemporaryDirectory() as tmp:
        for factor in (0.5, 1.0, 2.0):
            task = {"id": f"known-{factor}", "source": draw.DM + "pendulum.xml", "scene": "pendulum.xml", "start": "release",
                    "measure": "peak_energy", "parameter": "gravity", "factor": factor}
            place = Path(tmp) / task["id"]
            draw.set_up(place, task, Path(sys.argv[1]))
            for what in ("peak_time", "peak_energy"):
                q, v = lab.start(lab.load(place), "release", "known")
                g = 9.81 * factor

                def speed_up(t: float, y: list[float], g: float = g) -> list[float]:
                    return [y[1], (g * LENGTH * math.sin(y[0]) - DAMPING * y[1]) / INERTIA]

                def slows(t: float, y: list[float], side: float = math.copysign(1, q[0])) -> float:
                    return speed_up(t, y)[1] * side
                slows.direction, slows.terminal = -1, True  # type: ignore[attr-defined]
                path = solve_ivp(speed_up, (0, 4), [q[0], 0.0], events=slows, rtol=1e-10, atol=1e-12)
                true = path.t_events[0][0] if what == "peak_time" else 0.5 * INERTIA * path.y_events[0][0][1] ** 2
                got = [lab.measure(lab.load(place, "gravity", factor), q, v, what, lab.STEP)[0], rerun.value(rerun.scene(place, task, factor), q, v, what, 0.001)]
                worst = max(worst, *(abs(x / true - 1) for x in got))
                print(f"gravity x{factor} {what}: textbook {true:.5f}, lab {got[0]:.5f}, other runner {got[1]:.5f}")
    print(f"largest difference {100 * worst:.3f}%")
    sys.exit(worst > 0.005)

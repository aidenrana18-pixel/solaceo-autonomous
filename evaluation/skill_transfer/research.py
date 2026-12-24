"""Scientific research: many parameters of a simulation were changed at once and its result moved. Which changes moved it?

The models come with the simulators (chemistry, metabolism, power grid, water supply, bodies) or, for the planets, from published orbits. A change multiplies one parameter
(or sets one limit) by a random factor. "It works" means that the result is within a tolerance of the old one; the tolerance is a random part of how far it moved.
Runs in a Python with the simulators; the trial talks to it line by line."""
from __future__ import annotations

import glob
import json
import math
import os
import random
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

WORK = Path(os.environ.get("SKILL_WORK", "/tmp/skill-transfer"))
SIM = os.environ.get("SKILL_SIM", "/tmp/p7/sim/bin/python")
SCENES = os.environ.get("SKILL_SCENES", "/tmp/p7/wh/dm/dm_control/suite")
ENVS = {"practice": ["cantera_h2o2", "wntr_Net3"], "round-1": ["cobra_textbook", "pandapower_case30", "rebound_planets", "mujoco_cheetah"],
        "round-2": ["pandapower_case57", "cantera_gri30", "wntr_Net2", "mujoco_humanoid"]}

Model = tuple[int, Callable[[dict[int, float], int], float]]  # how many parameters; (factor of each changed one, which measure) -> result


def cantera(name: str) -> Model:
    import cantera as ct
    gas = ct.Solution(f"{name}.yaml")
    fuel = "CH4:1,O2:2,N2:7.5" if name == "gri30" else "H2:2,O2:1,AR:7"

    def run(factors: dict[int, float], measure: int) -> float:
        gas.set_multiplier(1.0)
        for i, f in factors.items():
            gas.set_multiplier(f, i)
        gas.TPX = (1500 if name == "gri30" else 1050) + 40 * (measure % 5), ct.one_atm * (1 + measure % 3), fuel
        r = ct.IdealGasConstPressureReactor(gas, clone=False) if "clone" in (ct.IdealGasConstPressureReactor.__init__.__doc__ or "") else ct.IdealGasConstPressureReactor(gas)
        net, start = ct.ReactorNet([r]), gas.T
        while r.T < start + 400 and net.time < 10:
            net.step()
        return net.time  # how long until it ignites
    return gas.n_reactions, run


def wntr_net(name: str) -> Model:
    import wntr
    path = next(p for p in glob.glob(f"{os.path.dirname(wntr.__file__)}/library/networks/{name}.inp"))
    first = wntr.network.WaterNetworkModel(path)
    pipes, places = first.pipe_name_list, first.junction_name_list

    def run(factors: dict[int, float], measure: int) -> float:
        net = wntr.network.WaterNetworkModel(path)
        net.options.time.duration = 0
        for i, f in factors.items():
            pipe = net.get_link(pipes[i])
            pipe.diameter *= f ** 0.5
        got = wntr.sim.WNTRSimulator(net).run_sim()
        return float(got.node["pressure"][places[measure * 7919 % len(places)]].iloc[0])
    return len(pipes), run


def cobra_model(name: str) -> Model:
    import cobra
    model = cobra.io.read_sbml_model(f"{os.path.dirname(cobra.__file__)}/data/{name}.xml.gz")
    usual = model.optimize().fluxes
    active = [r.id for r in model.reactions if abs(usual[r.id]) > 1e-6]

    def run(factors: dict[int, float], measure: int) -> float:
        with model:
            for i, f in factors.items():  # the most that this reaction can do, next to what it usually does
                r, x = model.reactions.get_by_id(active[i]), usual[active[i]]
                r.bounds = (min(r.lower_bound, 0), x * f * 1.4) if x > 0 else (x * f * 1.4, max(r.upper_bound, 0))
            return model.slim_optimize(error_value=0.0)
    return len(active), run


def pandapower_case(name: str) -> Model:
    import pandapower as pp
    import pandapower.networks as nets
    n = getattr(nets, name)()

    def run(factors: dict[int, float], measure: int) -> float:
        net = getattr(nets, name)()
        for i, f in factors.items():
            if i < len(n.load):
                net.load.loc[net.load.index[i], ["p_mw", "q_mvar"]] *= f
            else:
                net.line.loc[net.line.index[i - len(n.load)], "x_ohm_per_km"] *= f
        try:
            pp.runpp(net, numba=False)
        except pp.LoadflowNotConverged:
            return math.nan
        return float(net.res_line.loading_percent.iloc[measure * 7919 % len(net.line)])
    return len(n.load) + len(n.line), run


# mass (Sun = 1), semi-major axis, eccentricity, inclination, longitude of the node, of the perihelion, mean longitude (degrees), J2000, JPL's approximate elements
PLANETS = [(1.66e-7, .38710, .20563, 7.005, 48.331, 77.458, 252.250), (2.448e-6, .72333, .00678, 3.395, 76.680, 131.602, 181.979), (3.04e-6, 1.0, .01671, .0, .0, 102.938, 100.464),
           (3.227e-7, 1.52371, .09339, 1.850, 49.560, -23.944, -4.553), (9.548e-4, 5.20289, .04839, 1.304, 100.474, 14.728, 34.396), (2.859e-4, 9.53668, .05386, 2.486, 113.662, 92.599, 49.954),
           (4.366e-5, 19.18916, .04726, .773, 74.017, 170.954, 313.238), (5.151e-5, 30.06992, .00859, 1.770, 131.784, 44.965, -55.120)]


def rebound_planets(_: str) -> Model:
    import rebound

    def run(factors: dict[int, float], measure: int) -> float:
        sim = rebound.Simulation()
        sim.add(m=1)
        for k, p in enumerate(PLANETS):
            m, a, e, inc, node, peri, mean = (x * (1 + (factors.get(7 * k + j, 1) - 1) * (0.02 if j in (1, 6) else 1)) for j, x in enumerate(p))
            d = math.pi / 180
            sim.add(m=m, a=a, e=min(e, .9), inc=inc * d, Omega=node * d, pomega=peri * d, l=mean * d)
        sim.integrate(2 * math.pi * 3)
        a, b = sim.particles[1 + measure % 8], sim.particles[1 + (measure + 1 + measure // 8) % 8]
        return math.dist(a.xyz, b.xyz)  # how far two planets are apart after three years
    return 7 * len(PLANETS), run


def mujoco_scene(name: str) -> Model:
    import mujoco
    assets = {f"./common/{os.path.basename(p)}": Path(p).read_bytes() for p in glob.glob(f"{SCENES}/common/*.xml")}
    model = mujoco.MjModel.from_xml_string(Path(f"{SCENES}/{name}.xml").read_text(), assets)
    usual = {k: getattr(model, k).copy() for k in ("body_mass", "dof_damping", "jnt_stiffness", "geom_friction", "actuator_gear")}
    where = [(k, i) for k, v in usual.items() for i in range(len(v)) if abs(v[i]).max() > 0]

    def run(factors: dict[int, float], measure: int) -> float:
        for k, v in usual.items():
            getattr(model, k)[:] = v
        for i, f in factors.items():
            getattr(model, where[i][0])[where[i][1]] *= f
        mujoco.mj_setConst(model, mujoco.MjData(model))
        data = mujoco.MjData(model)
        data.ctrl[:] = [math.sin(j + measure) for j in range(model.nu)]
        while data.time < 0.4 + 0.1 * (measure % 4):
            mujoco.mj_step(model, data)
        return float(1 + data.qpos[(measure * 7919) % model.nq])
    return len(where), run


KINDS = {"cantera": cantera, "wntr": wntr_net, "cobra": cobra_model, "pandapower": pandapower_case, "rebound": rebound_planets, "mujoco": mujoco_scene}


def model(name: str) -> Model:
    kind, rest = name.split("_", 1)
    return KINDS[kind](rest)


def same(result: float, before: float, tolerance: float) -> bool:
    return abs(result / before - 1) <= tolerance


def draw(name: str, rng: random.Random, tasks: int, tries: int = 400) -> list[dict]:
    size, run = model(name)
    out: list[dict] = []
    for _ in range(tries):
        if len(out) == tasks:
            break
        measure = rng.randrange(1000)
        which = sorted(rng.sample(range(size), rng.randint(12, min(60, size))))
        factors = [round(math.exp(rng.gauss(0, 0.35)), 4) for _ in which]
        before, now = run({}, measure), run(dict(zip(which, factors)), measure)
        if not before or math.isnan(now) or run({}, measure) != before:
            continue
        moved = abs(now / before - 1)
        if moved < 0.01:
            continue
        out.append({"track": "research", "env": name, "which": which, "factors": factors, "measure": measure, "before": before, "tolerance": moved * rng.uniform(0.3, 0.8)})
    return out


class Task:
    """Used by the trial: one worker process with the simulator, asked line by line."""

    def __init__(self, spec: dict, place: Path) -> None:
        self.names = [f"parameter {i} times {f}" for i, f in zip(spec["which"], spec["factors"], strict=True)]
        self.p = subprocess.Popen([SIM, __file__, "serve", json.dumps(spec)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

    def works(self, undone: set[int]) -> bool:
        assert self.p.stdin and self.p.stdout
        self.p.stdin.write(json.dumps(sorted(undone)) + "\n")
        self.p.stdin.flush()
        while not (line := self.p.stdout.readline()).startswith("answer "):
            if not line:
                raise RuntimeError("the simulator stopped")
        return line.split()[1] == "yes"

    def close(self) -> None:
        self.p.kill()
        self.p.wait()


def serve(spec: dict) -> None:
    _, run = model(spec["env"])
    for line in sys.stdin:
        undone = set(json.loads(line))
        got = run({i: f for k, (i, f) in enumerate(zip(spec["which"], spec["factors"], strict=True)) if k not in undone}, spec["measure"])
        print("answer", "yes" if same(got, spec["before"], spec["tolerance"]) else "no", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        serve(json.loads(sys.argv[2]))
    else:
        group, name = sys.argv[1:]
        got = draw(name, random.Random(f"research/{group}/{name}"), 5 if group != "practice" else 10)
        (WORK / "tasks").mkdir(parents=True, exist_ok=True)
        (WORK / "tasks" / f"{group}.research.{name}.json").write_text(json.dumps(got, indent=1))
        print(name, len(got), [len(t["which"]) for t in got], [round(t["tolerance"], 3) for t in got])

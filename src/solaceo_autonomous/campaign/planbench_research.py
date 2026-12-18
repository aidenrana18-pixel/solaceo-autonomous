"""Phase 5 autonomous-research track: the coordinator's experiment choices against a fixed order.

The research environment is PlanBench planning on a pool disjoint from Phases 3 and 6. The planner
is the Phase 6 one (learned action model plus search, every plan checked by VAL). Bounded
hypotheses are options on that planner: search heuristic, search budget, model-correction rounds
and worked examples. Two policies each get the same number of development experiments:

* the unattended research policy picks, each round, the untried hypotheses that target the failures
  seen in the incumbent's development results (``runner.improve``), recording hypothesis, expected
  gain, cost and stop condition for every experiment, including negative ones;
* the fixed policy tries the hypotheses in a fixed order chosen before the campaign.

Both freeze a planner, and both frozen planners run on the held-aside groups. The comparison and
its gate are the research policy's planner against the fixed policy's planner.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import planbench_long as long_track
from . import planbench_world as world

NAME = "planbench_research"
PHASE = 5
DIMENSION = "autonomous_research"
DOMAINS = world.DOMAINS
KINDS = ("ordinary",)
GROUP_SIZES = {"dev_train": 12, "dev": 15, "A": 30, "B": 30}  # instances per domain
TASK_OUTPUT_TOKENS = long_track.TASK_OUTPUT_TOKENS
PREPARE_OUTPUT_TOKENS = long_track.PREPARE_OUTPUT_TOKENS
BASELINE_ARM = long_track.BASELINE_ARM
INCUMBENT = {"feedback_rounds": 2, "examples": 0, "heuristic": "goal_count", "node_limit": 1_000, "resume": True}
CANDIDATES = [
    ("heuristic", "hadd", {"search_exhausted", "no_plan_in_model"}, 0),
    ("node_limit", 10_000, {"search_exhausted"}, 1),
    ("feedback_rounds", 4, {"plan_invalid", "goal_not_reached", "schema_invalid", "no_plan_in_model"}, 1),
    ("examples", 2, {"plan_invalid", "goal_not_reached", "schema_invalid"}, 0),
]
FIXED_ORDER = [("feedback_rounds", 4), ("examples", 2), ("node_limit", 10_000), ("heuristic", "hadd")]
HYPOTHESES = {
    "heuristic": ("Search with the additive relaxed-plan heuristic instead of counting unmet goals.",
                  "fewer exhausted searches on long plans", "stop when development completion does not rise"),
    "node_limit": ("Allow ten times more search expansions.", "searches that ran out of budget now finish",
                   "stop when development completion does not rise or cost doubles"),
    "feedback_rounds": ("Give the action-model learner more correction rounds on development-train errors.",
                        "fewer wrong preconditions and effects", "stop when train agreement does not rise"),
    "examples": ("Show worked development-train examples when drafting the action model.",
                 "fewer malformed or incomplete action models", "stop when development completion does not rise"),
}


def freeze(planbench: Path, val: Path, inputs: Path, grader: Path, seed: int,
           sizes: dict[str, int] | None = None, domains: tuple[str, ...] = DOMAINS) -> dict[str, Any]:
    section = long_track.freeze(planbench, val, inputs, grader, seed, sizes or GROUP_SIZES, domains,
                                pool_name="research", kinds=KINDS, name=NAME)
    section["fixed_order"] = [[o, v] for o, v in FIXED_ORDER]
    return section


def prepare_units(root: Path) -> list[str]:
    return long_track.prepare_units(root, NAME)


prepare_key = long_track.prepare_key


def prepare(unit: str, arm: str, options: dict[str, Any], call, root: Path):
    return long_track.prepare(unit, arm, options, call, root, NAME)


def run_task(task, arm, options, call, prepared, root: Path):
    return long_track.run_task(task, arm, options, call, prepared, root, NAME)


exposure_strings = long_track.exposure_strings


def regression_ok(incumbent: dict[str, dict], candidate: dict[str, dict]) -> tuple[bool, str]:
    if sum(g["duplicate_effects"] for g in candidate.values()):
        return False, "duplicate effects"
    return True, "ok"


def options_key(options: dict[str, Any]) -> str:
    on = [f"{k}={v}" for k, v in sorted(options.items()) if INCUMBENT.get(k) != v]
    return "research[" + ",".join(on) + "]" if on else "research[incumbent]"

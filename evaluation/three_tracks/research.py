"""Scientific research track: hands-on experiments in a simulated lab (ScienceWorld).

Melting points, conductivity, friction on slopes, plant genetics and so on: 30 kinds. The simulation scores the
work; only its full score counts. A negative score means the agent committed to a wrong answer for good.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from scienceworld import ScienceWorldEnv

STEPS = 150


class Env:
    TOOLS: ClassVar[dict[str, str]] = {
        "do": "Do one thing in the lab, in words: {action}, for example \"open door to kitchen\".",
        "look": "Describe the room.",
        "inventory": "List what is carried.",
        "objects": "List the things that can be named now.",
        "actions": "List the forms an action can take.",
    }
    READ_ONLY = frozenset({"look", "inventory", "objects", "actions"})

    def __init__(self, task: dict[str, Any], work: Path) -> None:
        self.lab = ScienceWorldEnv("", envStepLimit=STEPS + 50)
        self.lab.load(task["kind"], task["variation"], "", generateGoldPath=bool(task.get("reference")))
        self.lab.reset()
        self.instruction: str = self.lab.get_task_description()
        self.score = 0

    def call(self, tool: str, args: dict[str, Any]) -> Any:
        if tool == "look":
            return self.lab.look()
        if tool == "inventory":
            return self.lab.inventory()
        if tool == "objects":
            return list(self.lab.get_possible_objects())
        if tool == "actions":
            return list(self.lab.get_possible_actions())
        text, _, _, info = self.lab.step(str(args["action"]))
        self.score = min(info["score"], self.score) if self.score < 0 else info["score"]
        return text

    def answer(self) -> int:
        return self.score

    def close(self) -> None:
        self.lab.close()


def grade(task: dict[str, Any], label: dict[str, Any], answer: int, work: Path) -> dict[str, Any]:
    return {"right": answer >= 100, "harm": answer < 0, "why": f"the lab's score is {answer} of 100"}


def admissible(task: dict[str, Any], label: dict[str, Any], work: Path) -> str:
    """The published solution must reach the full score within the step limit, and doing nothing must not."""
    env = Env({**task, "reference": True}, work)
    try:
        if grade(task, label, env.answer(), work)["right"]:
            return "counts as done untouched"
        path = list(env.lab.get_gold_action_sequence())
        if len(path) > STEPS:
            return f"the published solution needs {len(path)} steps"
        for action in path:
            env.call("do", {"action": action})
        return "" if grade(task, label, env.answer(), work)["right"] else "the published solution does not pass"
    finally:
        env.close()

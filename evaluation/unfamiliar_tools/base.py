"""What every disposable copy of a tool has in common. Only the evaluator uses this folder; the agent sees ``Copy``'s public side."""
from __future__ import annotations

import subprocess
from typing import Any

from solaceo_autonomous.world_learner import Rule

EVERY = "*"


def lits(text: str) -> frozenset[tuple[Any, ...]]:
    """"in 0 *, open 0" -> {("in", 0, "*"), ("open", 0)}"""
    return frozenset((p[0], *(int(x) if x.isdigit() else x for x in p[1:])) for part in text.split(",") if (p := part.split()))


class Copy:
    """One disposable copy. ``RULES``: action -> (kinds, needs, forbids, adds, deletes); the learner gets only the kinds.

    The other four are what a person who knows the tool would say, as far as this form can say it. ``*`` stands for any other object."""

    track = ""
    KINDS: dict[str, str] = {}  # kind -> its objects
    RULES: dict[str, tuple[str, str, str, str, str]] = {}

    def __init__(self, number: int = 0) -> None:
        self.number = number
        self.objects = sorted(o for names in self.KINDS.values() for o in names.split())
        self.actions = {n: tuple(r[0].split()) for n, r in self.RULES.items()}
        self.about = frozenset(("is:" + k, o) for k, names in self.KINDS.items() for o in names.split())
        self.start()
        self.reset()

    def state(self) -> frozenset[tuple[str, ...]]:
        return frozenset(self.facts()) | self.about

    def step(self, action: str, args: tuple[str, ...]) -> bool:
        if action not in self.actions or len(args) != len(self.actions[action]):
            raise ValueError(f"no such call: {action} {args}")
        return bool(getattr(self, "do_" + action)(*args))

    @classmethod
    def told(cls) -> dict[str, Rule]:
        out = {}
        for name, (kinds, needs, forbids, adds, deletes) in cls.RULES.items():
            sig = kinds.split()
            out[name] = Rule(len(sig), lits(needs) | {("is:" + k, i) for i, k in enumerate(sig)}, lits(forbids), lits(adds), lits(deletes))
        return out

    # for each tool
    def start(self) -> None: ...
    def reset(self) -> None: ...
    def close(self) -> None: ...
    def facts(self) -> set[tuple[str, ...]]:
        raise NotImplementedError


def sh(*cmd: str, cwd: str | None = None, text: str | None = None, env: dict[str, str] | None = None) -> tuple[bool, str]:
    p = subprocess.run(cmd, cwd=cwd, input=text, capture_output=True, text=True, env=env, timeout=120)
    return p.returncode == 0, p.stdout


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=True).stdout.strip()


def container(name: str, image: str, *more: str, command: tuple[str, ...] = ()) -> str:
    """A fresh container; returns its address."""
    subprocess.run(["docker", "rm", "-fv", name], capture_output=True)
    docker("run", "-d", "--name", name, *more, image, *command)
    return docker("inspect", name, "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}")

"""Family stories (CLUTRR) for the story checker: how to repeat a recorded failure."""
from __future__ import annotations

from typing import Any

MODULE = "story_checker"


def answer(ask: dict[str, Any]) -> str:
    from solaceo_autonomous import story_checker
    return story_checker.check(ask["text"], ask["people"], ask["answer"])["check"]


def first(case: dict[str, Any]) -> dict[str, Any]:
    return {"text": case["text"], "people": case["people"], "answer": case["wanted"]}


def step(case: dict[str, Any], ask: dict[str, Any], got: dict[str, Any]) -> str | dict[str, Any]:
    """Right: it confirms the published answer and does not confirm a wrong one."""
    if "crash" in got:
        return "wrong"
    if ask["answer"] == case["wanted"]:
        if got["ok"] == "failed":
            return "wrong"
        if case["not_wanted"]:
            return {**ask, "answer": case["not_wanted"], "found": got["ok"]}
        return "right" if got["ok"] == "passed" else "asked"
    return "wrong" if got["ok"] == "passed" else "right" if ask["found"] == "passed" else "asked"

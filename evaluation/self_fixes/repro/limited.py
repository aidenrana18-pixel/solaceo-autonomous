"""Requests with a limit put behind them that the site has no words for. "right" here means: read as if the limit were not there."""
from __future__ import annotations

from typing import Any

from reader import MODULE, answer, first, step as _step  # noqa: F401


def step(case: dict[str, Any], ask: dict[str, Any], got: dict[str, Any]) -> str | dict[str, Any]:
    if got.get("ok", {}).get("limits"):
        return "kept"
    return _step(case, ask, got)

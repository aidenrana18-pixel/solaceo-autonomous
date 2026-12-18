"""Label isolation: while candidates run, any attempt to open grader-only files raises."""
from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .core import LabelExposure

_FORBIDDEN: list[str] = []
_INSTALLED = False
VIOLATIONS: list[str] = []


def _hook(event: str, args: tuple) -> None:
    if event != "open" or not _FORBIDDEN or not args:
        return
    target = args[0]
    if isinstance(target, int) or target is None:
        return
    try:
        path = os.path.realpath(os.fsdecode(target))
    except (TypeError, ValueError):
        return
    for root in _FORBIDDEN:
        if path == root or path.startswith(root + os.sep):
            VIOLATIONS.append(path)
            raise LabelExposure(f"grader-only path opened during candidate execution: {path}")


@contextmanager
def forbid_reads(*roots: Path) -> Iterator[None]:
    """Block reads under ``roots`` for the duration (audit hooks cannot be removed, only disarmed)."""
    global _INSTALLED
    if not _INSTALLED:
        sys.addaudithook(_hook)
        _INSTALLED = True
    added = [os.path.realpath(str(root)) for root in roots]
    _FORBIDDEN.extend(added)
    try:
        yield
    finally:
        for root in added:
            _FORBIDDEN.remove(root)

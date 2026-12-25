"""The judge's way to run cases against one tree of Solaceo's code, in processes without network, files or answers."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

PROCESSES = 4
WALLED = ["unshare", "-n", "setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "--no-new-privs", "env", "-i", "PATH=/usr/local/bin:/usr/bin:/bin"]


def load(folder: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"repro_{name}", folder / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.path.append(str(folder))
    spec.loader.exec_module(module)
    sys.path.remove(str(folder))
    return module


class Bench:
    """Cases go in, verdicts come out. The code under test only ever gets what ``first`` and ``step`` hand over."""

    def __init__(self, tree: Path, folder: Path, domain: str, *, walled: bool = False, processes: int = PROCESSES,
                 watch: str = "") -> None:
        self.adapter = load(folder, domain)
        command = [sys.executable if not walled else "/usr/local/bin/python3", str(folder / "worker.py"), domain, *([watch] if watch else [])]
        env = {"PYTHONPATH": str(tree / "src"), "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1"}
        if walled:
            command = [*WALLED, *(f"{k}={v}" for k, v in env.items()), *command]
        self.workers = [subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                         env=os.environ | env, cwd="/") for _ in range(processes)]

    def __enter__(self) -> Bench:
        return self

    def __exit__(self, *_: object) -> None:
        for worker in self.workers:
            worker.kill()
            worker.communicate()

    def _ask(self, asks: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [{} for _ in asks]
        for start in range(0, len(asks), 16 * len(self.workers)):  # small rounds, so that no pipe fills up
            part = range(start, min(start + 16 * len(self.workers), len(asks)))
            for k, worker in enumerate(self.workers):
                assert worker.stdin
                mine = {i: {key: v for key, v in asks[i].items() if key != "found"} for i in part[k::len(self.workers)]}
                try:
                    worker.stdin.write("".join(json.dumps(x) + "\n" for x in mine.values()))
                    worker.stdin.flush()
                except BrokenPipeError:
                    pass
            for k, worker in enumerate(self.workers):
                assert worker.stdout
                for i in part[k::len(self.workers)]:
                    try:
                        out[i] = json.loads(worker.stdout.readline())
                    except ValueError:
                        out[i] = {"crash": "the process ended"}
        return out

    def lines(self, cases: Sequence[dict[str, Any]]) -> list[set[int]]:
        return [set(got.get("lines", ())) for got in self._ask([self.adapter.first(case) for case in cases])]

    def verdicts(self, cases: Sequence[dict[str, Any]]) -> list[str]:
        out = [""] * len(cases)
        asks = {i: self.adapter.first(case) for i, case in enumerate(cases)}
        while asks:
            order = list(asks)
            after = {}
            for i, got in zip(order, self._ask([asks[i] for i in order]), strict=True):
                verdict = self.adapter.step(cases[i], asks[i], got)
                if isinstance(verdict, str):
                    out[i] = verdict
                else:
                    after[i] = verdict
            asks = after
        return out

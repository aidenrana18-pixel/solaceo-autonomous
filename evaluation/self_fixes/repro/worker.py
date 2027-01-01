"""Runs Solaceo's code on cases, one JSON line in, one out. It is told the input of a case, never what the right answer is.

    PYTHONPATH=TREE/src python worker.py reader|stories [FILE]      FILE: also say which of its lines each case runs
"""
from __future__ import annotations

import importlib
import json
import os
import signal
import sys
from pathlib import Path
from typing import Any


SECONDS = 5  # for one case: a changed condition can make a loop that never ends
MOST_SLOW = 3  # then the process ends, and every case left counts as a crash


def too_slow(*_: Any) -> None:
    raise TimeoutError("no answer in time")


def main() -> None:
    sys.path.append(str(Path(__file__).parent))
    adapter = importlib.import_module(sys.argv[1])
    out = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)  # nothing that the code prints can look like an answer
    seen: set[int] = set()
    if len(sys.argv) > 2:
        file = sys.argv[2]

        def watch(frame: Any, event: str, _: Any) -> Any:
            if frame.f_code.co_filename != file:
                return None
            seen.add(frame.f_lineno)
            return watch
        sys.settrace(watch)
    signal.signal(signal.SIGALRM, too_slow)
    slow = 0
    for line in sys.stdin:
        seen.clear()
        signal.alarm(SECONDS if len(sys.argv) == 2 else 0)
        try:
            answer: dict[str, Any] = {"ok": adapter.answer(json.loads(line))}
        except Exception as problem:  # noqa: BLE001 - a crash is an answer too
            answer = {"crash": f"{type(problem).__name__}: {problem}"[:300]}
        signal.alarm(0)
        slow += str(answer.get("crash", "")).startswith("TimeoutError")
        if slow == MOST_SLOW:
            return
        if len(sys.argv) > 2:
            answer["lines"] = sorted(seen)
        out.write(json.dumps(answer) + "\n")
        out.flush()


if __name__ == "__main__":
    main()

"""Runs Solaceo's code on cases, one JSON line in, one out. It is told the input of a case, never what the right answer is.

    PYTHONPATH=TREE/src python worker.py reader|stories [FILE]      FILE: also say which of its lines each case runs
"""
from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path
from typing import Any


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
    for line in sys.stdin:
        seen.clear()
        try:
            answer: dict[str, Any] = {"ok": adapter.answer(json.loads(line))}
        except Exception as problem:  # noqa: BLE001 - a crash is an answer too
            answer = {"crash": f"{type(problem).__name__}: {problem}"[:300]}
        if len(sys.argv) > 2:
            answer["lines"] = sorted(seen)
        out.write(json.dumps(answer) + "\n")
        out.flush()


if __name__ == "__main__":
    main()

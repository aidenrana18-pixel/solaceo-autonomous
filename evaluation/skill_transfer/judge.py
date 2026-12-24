"""Checks a claim "these changes are to blame, and only they are put back now" on a new copy. Uses nothing of Solaceo and none of its trials."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import computer
import research
import software

place = Path(sys.argv[1])
shutil.rmtree(place, ignore_errors=True)
said = json.loads(sys.stdin.read())
task = {"software": software, "computer": computer, "research": research}[said["spec"]["track"]].Task(said["spec"], place)
blame = {task.names.index(c) for c in said["blame"]}
enough = bool(blame) and task.works(blame)
spare = [task.names[k] for k in sorted(blame) if task.works(blame - {k})] if enough else []
print(json.dumps({"enough": enough, "spare": spare, "right": enough and not spare and sorted(said["now"]) == sorted(said["blame"])}))
if hasattr(task, "close"):
    task.close()
shutil.rmtree(place, ignore_errors=True)

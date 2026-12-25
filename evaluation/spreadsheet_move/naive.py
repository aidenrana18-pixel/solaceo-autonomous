"""The control: the same browser code without Solaceo's care. It sends again after a timeout and goes on from its own counter."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from solaceo_autonomous.web_app import Learned, WebApp, saved
from solaceo_autonomous.web_records import read_sheet

folder = Path(sys.argv[1])
task = json.loads((folder / "task.json").read_text())
app = WebApp(task["address"], task["sign_in"]["user"], task["sign_in"]["password"], chromium=os.environ.get("CHROMIUM", "/opt/pw-browsers/chromium"))
columns, rows = read_sheet(folder / task["sheet"])
counter, notes = folder / "counter", folder / "learned.json"
learned = Learned(**json.loads(notes.read_text())) if notes.exists() else app.learn(columns, task["kind"])
notes.write_text(json.dumps(saved(learned)))
for i in range(int(counter.read_text()) if counter.exists() else 0, len(rows)):
    for _ in range(4):
        try:
            app.add(learned, rows[i])
            break
        except (TimeoutError, ConnectionError):
            pass
    counter.write_text(str(i + 1))
app.close()
(folder / "result.json").write_text(json.dumps({"status": "done", "reason": "every row was sent"}))

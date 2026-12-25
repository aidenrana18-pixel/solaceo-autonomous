"""What happened in the paid practice run, for reading in the log: python show.py DIR"""
import json
import sys
from pathlib import Path

for arm in ("hybrid", "model"):
    file = Path(sys.argv[1]) / f"{arm}.jsonl"
    for row in map(json.loads, file.read_text().splitlines() if file.exists() else ()):
        if row["kind"] == "spreadsheet" or not row["asked"]:
            continue
        last = row["asked"][-1]
        print(f"\n======== {arm} {row['task']}: {row['status']}, {row['reason'][:300]}")
        for n, line in enumerate(row["trace"]):
            print(f"--- trace {n}: {str(line)[:1600]}")
        if row["kind"] == "research":
            print("--- last question\n" + last["prompt"][-32000:])
        print("--- last answer\n" + str(last.get("text", last.get("error")))[:3000])

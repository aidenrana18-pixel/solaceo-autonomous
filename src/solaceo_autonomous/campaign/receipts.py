"""Append-only task receipts. Each line is one finished (or finally failed) task attempt."""
from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

RECEIPT_SCHEMA = "solaceo-campaign-receipt-v1"
FINAL_STATES = {"completed", "infra_failed", "budget_stopped", "blocked"}


def receipt_key(row: dict[str, Any]) -> tuple[str, str, str, str]:
    return (row["stage"], row["group"], row["arm"], row["task"])


class ReceiptStore:
    """JSONL store keyed by (stage, group, arm, task). A torn final line from a crash is ignored."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._rows: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        self.torn_lines = 0
        if self.path.exists():
            text = self.path.read_text(encoding="utf-8", errors="replace")
            if text and not text.endswith("\n"):
                with self.path.open("a", encoding="utf-8") as stream:  # end a torn line, or the next row joins it
                    stream.write("\n")
            for line in text.splitlines():
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    self.torn_lines += 1
                    continue
                if row.get("schema") == RECEIPT_SCHEMA and row.get("state") in FINAL_STATES:
                    self._rows[receipt_key(row)] = row

    def get(self, stage: str, group: str, arm: str, task: str) -> dict[str, Any] | None:
        return self._rows.get((stage, group, arm, task))

    def append(self, row: dict[str, Any]) -> dict[str, Any]:
        row = {"schema": RECEIPT_SCHEMA, **row}
        if row["state"] not in FINAL_STATES:
            raise ValueError("receipt state must be final")
        line = json.dumps(row, sort_keys=True, ensure_ascii=False)
        with self._lock:
            if receipt_key(row) in self._rows:
                raise ValueError(f"duplicate receipt {receipt_key(row)}")
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            self._rows[receipt_key(row)] = row
        return row

    def rows(self, stage: str | None = None) -> Iterator[dict[str, Any]]:
        for key in sorted(self._rows):
            if stage is None or key[0] == stage:
                yield self._rows[key]

"""Inspect and maintain local research memories by exact ID.

    python -m solaceo_autonomous.memory_controls inspect --query rollout
    python -m solaceo_autonomous.memory_controls correct <id> --claim "..." --provenance "..."
    python -m solaceo_autonomous.memory_controls forget <id>

Corrections preserve history. Forget removes one local record, including its claim
and source, without restoring earlier versions or deleting upstream evidence.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import grounded_memory as gm

_MANAGED = ("skill/", "package/", "benchmark/", "downstream/", "brain-cycle/")


def _find(entries: list[dict[str, Any]], memory_id: str, scope: str) -> dict[str, Any]:
    if scope not in gm.ALLOWED_SCOPES or not re.fullmatch(r"mem-[0-9a-f]{16}", memory_id):
        raise gm.GroundedMemoryError("Use an exact memory ID and a single research scope.")
    matches = [entry for entry in entries if entry.get("memory_id") == memory_id]
    if len(matches) != 1 or matches[0].get("scope") != scope:
        raise gm.GroundedMemoryError("No unique memory with that ID in the selected scope.")
    return matches[0]


def _editable(entry: dict[str, Any]) -> None:
    if entry["kind"] == "skill" or entry["topic_key"].startswith(_MANAGED):
        raise gm.GroundedMemoryError("Managed evidence and skills are read-only here. Review the source instead.")


def correct(
    memory_id: str, *, claim: str, provenance: str, scope: str = "research_public",
    memory_path: Path = gm.DEFAULT_MEMORY_PATH, now: datetime | None = None,
) -> dict[str, Any]:
    """Supersede an exact record while retaining scope, place, expiry, confidence, kind and observation date.

    The correction counts from now on. What was a guess becomes a report by whoever corrects it.
    """
    entry = _find(gm._load_entries(memory_path), memory_id, scope)
    _editable(entry)
    expiry = entry.get("expires_utc")
    if (entry["status"] not in {"active", "conflicted"}
            or (expiry and gm._parse_iso(expiry) <= (now or datetime.now(timezone.utc)))):
        raise gm.GroundedMemoryError("An expired or superseded record cannot be corrected.")
    # record_memory rechecks the current ID under its writer lock.
    updated = gm.record_memory(
        kind=entry["kind"], topic_key=entry["topic_key"], claim=claim, provenance=provenance,
        scope=scope, confidence=entry["confidence"], expires_utc=expiry,
        observed_utc=entry.get("observed_utc"), supersedes=memory_id, memory_path=memory_path,
        basis="reported" if entry.get("basis") == "guess" else entry.get("basis", "unstated"),
        applies_to=entry.get("applies_to", ""), now=now,
    )
    return {"memory_id": updated["memory_id"], "scope": scope, "status": updated["status"],
            "changed": updated["memory_id"] != memory_id}


def forget(
    memory_id: str, *, scope: str = "research_public", memory_path: Path = gm.DEFAULT_MEMORY_PATH,
) -> dict[str, Any]:
    """Erase one record without reviving superseded memories."""
    with gm._memory_lock(memory_path):
        entries = gm._load_entries(memory_path)
        target = _find(entries, memory_id, scope)
        _editable(target)
        entries.remove(target)
        for peer in entries:
            if peer.get("scope") != scope or peer.get("topic_key") != target["topic_key"]:
                continue
            conflicts = peer.get("conflicts_with", [])
            if memory_id in conflicts:
                peer["conflicts_with"] = [mid for mid in conflicts if mid != memory_id]
                if not peer["conflicts_with"] and peer["status"] == "conflicted":
                    peer["status"] = "active"
        gm._write_entries(memory_path, entries)
    return {"memory_id": memory_id, "scope": scope, "status": "forgotten"}


def main(argv: list[str] | None = None, *, memory_path: Path = gm.DEFAULT_MEMORY_PATH) -> int:
    parser = argparse.ArgumentParser(description="Maintain the local research memory store.")
    sub = parser.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect", help="Read one ID or search within one scope")
    inspect.add_argument("memory_id", nargs="?")
    inspect.add_argument("--query", default="")
    inspect.add_argument("--limit", default=20, type=int)
    inspect.add_argument("--include-stale", action="store_true")
    change = sub.add_parser("correct", help="Append a correction and retain the original")
    change.add_argument("memory_id")
    change.add_argument("--claim", required=True)
    change.add_argument("--provenance", required=True)
    delete = sub.add_parser("forget", help="Erase one exact local record")
    delete.add_argument("memory_id")
    for command in (inspect, change, delete):
        command.add_argument("--scope", choices=sorted(gm.ALLOWED_SCOPES), default="research_public")
    args = parser.parse_args(argv)
    try:
        if args.command == "correct":
            result = correct(args.memory_id, scope=args.scope, claim=args.claim,
                             provenance=args.provenance, memory_path=memory_path)
        elif args.command == "forget":
            result = forget(args.memory_id, scope=args.scope, memory_path=memory_path)
        elif args.memory_id:
            if args.query:
                parser.error("Choose an exact ID or a search query.")
            result = _find(gm._load_entries(memory_path), args.memory_id, args.scope)
        else:
            if not 1 <= args.limit <= 100:
                parser.error("--limit must be between 1 and 100.")
            matches = gm.retrieve_memories(
                args.query, allowed_scopes={args.scope}, include_stale=args.include_stale,
                limit=args.limit, memory_path=memory_path,
            )
            result = {"count": matches["count"], "scope": args.scope, "entries": matches["entries"]}
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        return 0
    except gm.GroundedMemoryError as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        print("Could not safely read or update research memory.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

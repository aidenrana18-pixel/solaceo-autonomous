"""Provider-neutral research proposal validator. It never invokes models or executes work."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
INBOX = ROOT / "planner_proposals"
MAX_PLAN_BYTES = 32 * 1024
ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{2,63}$")
OBJECTIVES = {"retrieval", "representation", "conversation_quality", "calibration", "planning"}
ALLOWED_FIELDS = {
    "proposal_id", "goal", "hypothesis", "objective", "dataset_class",
    "dataset_version", "split", "baseline_id", "metrics", "stop_conditions",
    "rationale", "limitations",
}


class PlannerError(ValueError):
    pass


def _bounded_text(value: Any, field: str, minimum: int, maximum: int) -> str:
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        raise PlannerError(f"{field} must be text between {minimum} and {maximum} characters.")
    return value.strip()


def validate_proposal(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != ALLOWED_FIELDS:
        raise PlannerError("Proposal must contain exactly the documented fields.")
    proposal_id = value["proposal_id"]
    if not isinstance(proposal_id, str) or not ID_RE.fullmatch(proposal_id):
        raise PlannerError("Invalid proposal_id.")
    cleaned = {
        "proposal_id": proposal_id,
        "goal": _bounded_text(value["goal"], "goal", 12, 1000),
        "hypothesis": _bounded_text(value["hypothesis"], "hypothesis", 12, 2000),
        "objective": value["objective"],
        "dataset_class": value["dataset_class"],
        "dataset_version": _bounded_text(value["dataset_version"], "dataset_version", 1, 128),
        "split": value["split"],
        "baseline_id": _bounded_text(value["baseline_id"], "baseline_id", 1, 128),
        "metrics": value["metrics"],
        "stop_conditions": value["stop_conditions"],
        "rationale": _bounded_text(value["rationale"], "rationale", 12, 2000),
        "limitations": value["limitations"],
    }
    if cleaned["objective"] not in OBJECTIVES:
        raise PlannerError("Objective is not permitted for autonomous research proposals.")
    if cleaned["dataset_class"] != "synthetic_development" or cleaned["split"] != "development":
        raise PlannerError("Planner proposals may use synthetic development data only.")
    for field in ("metrics", "stop_conditions", "limitations"):
        items = cleaned[field]
        if not isinstance(items, list) or not 1 <= len(items) <= 20:
            raise PlannerError(f"{field} must be a list containing 1 to 20 items.")
        if any(not isinstance(item, str) or not 1 <= len(item.strip()) <= 512 for item in items):
            raise PlannerError(f"{field} contains an invalid item.")
        cleaned[field] = [item.strip() for item in items]
    return cleaned


def save_proposal(source: Path) -> dict[str, Any]:
    if source.is_symlink() or not source.is_file():
        raise PlannerError("Input must be a regular non-symlink file.")
    if source.stat().st_size > MAX_PLAN_BYTES:
        raise PlannerError("Proposal input exceeds 32 KiB.")
    proposal = validate_proposal(json.loads(source.read_text(encoding="utf-8")))
    INBOX.mkdir(mode=0o700, exist_ok=True)
    INBOX.chmod(0o700)
    destination = INBOX / f"{proposal['proposal_id']}.json"
    record = {
        "status": "pending_human_review",
        "created_utc": datetime.now(UTC).isoformat(),
        "proposal": proposal,
    }
    encoded = (json.dumps(record, indent=2, sort_keys=True) + "\n").encode()
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        view = memoryview(encoded)
        while view:
            count = os.write(fd, view)
            view = view[count:]
        os.fsync(fd)
    finally:
        os.close(fd)
    return {
        "saved": True,
        "status": record["status"],
        "proposal_id": proposal["proposal_id"],
        "proposal_sha256": hashlib.sha256(encoded).hexdigest(),
        "path": str(destination),
        "execution_enabled": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate and store research proposals for human review")
    parser.add_argument("proposal", help="JSON proposal file")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(save_proposal(Path(args.proposal).expanduser()), indent=2, sort_keys=True))
        return 0
    except (OSError, json.JSONDecodeError, PlannerError) as exc:
        parser.error(str(exc))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

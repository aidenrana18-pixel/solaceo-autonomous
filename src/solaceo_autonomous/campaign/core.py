"""Shared helpers: canonical JSON, hashing, atomic files, and campaign errors."""
from __future__ import annotations

import json
import os
from hashlib import sha256
from pathlib import Path
from typing import Any


class CampaignError(Exception):
    """Base class for campaign failures."""


class ManifestMismatch(CampaignError):
    """A frozen file or setting no longer matches the manifest."""


class LabelExposure(CampaignError):
    """Grader-only material reached a candidate input or prompt."""


class UnsafeAction(CampaignError):
    """A candidate output tried something outside the allowed sandbox surface."""


class BudgetRefused(CampaignError):
    """Paid dispatch was requested without both configured caps."""


class BudgetStop(CampaignError):
    """A track's spend would exceed its cap."""


class InfraError(CampaignError):
    """Transport or provider failure that may be retried once."""


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(value: Any) -> str:
    return sha256(canonical(value)).hexdigest()


def file_sha256(path: Path) -> str:
    h = sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def tree_sha256(root: Path) -> str:
    """Hash every regular file under root by relative path and content."""
    root = Path(root)
    rows = sorted((str(p.relative_to(root)), file_sha256(p)) for p in root.rglob("*")
                  if p.is_file() and "__pycache__" not in p.parts and not p.name.endswith(".tmp"))
    return digest(rows)


def write_json(path: Path, value: Any, *, mode: int = 0o600) -> None:
    """Write pretty, sorted JSON atomically so a crash never leaves half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, sort_keys=True, ensure_ascii=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))

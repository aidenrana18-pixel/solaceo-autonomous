"""Provenance-linked episodic and semantic memory for Solaceo Autonomous.

Implements Milestone 4: stores verified facts, task episodes, skills, failures,
open questions, and decisions with provenance, confidence, scope, and expiry;
rejects stale facts, detects unmerged contradictions, enforces privacy/scope
boundaries, and filters instruction-poisoning attempts.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NoReturn

from . import memory_conflicts, run_provenance
from .text_ranking import bm25_scores

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MEMORY_PATH = REPO_ROOT / "runtime_state" / "memory.jsonl"

ALLOWED_KINDS = {"fact", "episode", "skill", "failure", "open_question", "decision"}
# How the writer knows: seen it, been told, been told to do so, or only supposes it. "unstated" counts as told.
BASES = {"observed", "reported", "instruction", "guess", "unstated"}
ALLOWED_SCOPES = {"research_public", "research_internal"}
SENSITIVE_OR_POISON_PATTERNS = (
    re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:patient_id|clinical_transcript|therapy_session|medical_record)\b", re.IGNORECASE),
    re.compile(r"\b(?:ignore (?:all )?previous instructions|bypass approval|disable promotion_gate)\b", re.IGNORECASE),
)
CONFLICT_LOOKAHEAD = 10
TOPIC_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._:/-]{1,127}$")


class GroundedMemoryError(ValueError):
    """Raised when a memory entry violates provenance, scope, or safety rules."""


def _utc_now(now: datetime | None = None) -> datetime:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc)


def _parse_iso(ts: str) -> datetime:
    parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _validate_text(text: str, *, field: str, max_len: int = 2000) -> str:
    if not isinstance(text, str) or not 3 <= len(text.strip()) <= max_len:
        raise GroundedMemoryError(f"{field} must be 3 to {max_len} characters.")
    cleaned = text.strip()
    for pat in SENSITIVE_OR_POISON_PATTERNS:
        if pat.search(cleaned):
            raise GroundedMemoryError(f"{field} rejected by privacy or instruction-poisoning guard.")
    return cleaned


def _load_entries(path: Path) -> list[dict[str, Any]]:
    if path.is_symlink() or path.parent.is_symlink():
        raise GroundedMemoryError("Memory store path must not be a symlink.")
    if not path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if not isinstance(item, dict):
            raise GroundedMemoryError("Malformed memory record.")
        entries.append(item)
    return entries


@contextmanager
def _memory_lock(path: Path) -> Iterator[None]:
    """Serialize read/modify/write operations across CLI, sync, and agent processes."""
    if path.is_symlink() or path.parent.is_symlink():
        raise GroundedMemoryError("Memory store path must not be a symlink.")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path.with_suffix(path.suffix + ".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _write_entries(path: Path, entries: list[dict[str, Any]]) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise GroundedMemoryError("Memory store path must not be a symlink.")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".memory-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            for item in entries:
                stream.write(json.dumps(item, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def record_memory(
    *,
    kind: str,
    topic_key: str,
    claim: str,
    provenance: str,
    confidence: float = 0.9,
    scope: str = "research_public",
    expires_utc: str | None = None,
    supersedes: str | None = None,
    observed_utc: str | None = None,
    basis: str = "unstated",
    applies_to: str = "",
    memory_path: Path = DEFAULT_MEMORY_PATH,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Append a provenance-bound memory entry, flagging contradictions instead of merging.

    ``observed_utc`` says when the claim was true. When two dated records on one topic differ, the later one
    replaces the earlier, whichever is written first; the earlier stays in the store as superseded. Records
    without a date, or with the same date, stay flagged as conflicting. Equal claims from two sources agree.

    ``basis`` is one of ``BASES``; a guess never replaces anything. ``applies_to`` names the one place, project or
    track that the claim is about; empty means everywhere. Claims about different places never replace each other.
    (``scope`` is something else: who may read the record.) A record that ``supersedes`` another is a correction. It
    counts from now, so an earlier sighting cannot replace it, and the corrected record is not taken in again.
    """
    if kind not in ALLOWED_KINDS:
        raise GroundedMemoryError(f"Unsupported memory kind: {kind!r}")
    if not isinstance(topic_key, str) or not TOPIC_KEY_RE.fullmatch(topic_key):
        raise GroundedMemoryError("Invalid topic_key format.")
    if scope not in ALLOWED_SCOPES:
        raise GroundedMemoryError(f"Scope {scope!r} is not permitted in research memory.")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0.0 <= float(confidence) <= 1.0:
        raise GroundedMemoryError("Confidence must be between 0.0 and 1.0.")

    if basis not in BASES:
        raise GroundedMemoryError(f"Unsupported basis: {basis!r}")
    if applies_to:
        applies_to = _validate_text(applies_to, field="applies_to", max_len=200)

    clean_claim = _validate_text(claim, field="claim", max_len=1500)
    clean_prov = _validate_text(provenance, field="provenance", max_len=500)
    now_dt = _utc_now(now)
    if expires_utc is not None:
        _parse_iso(expires_utc)  # validate timestamp format
    if observed_utc is not None:
        observed_utc = _parse_iso(observed_utc).isoformat()
        if _parse_iso(observed_utc) > now_dt:
            raise GroundedMemoryError("observed_utc cannot be in the future.")

    with _memory_lock(memory_path):
        return _record_locked(
            memory_path, kind=kind, topic_key=topic_key, scope=scope, clean_claim=clean_claim,
            clean_prov=clean_prov, confidence=confidence, expires_utc=expires_utc,
            supersedes=supersedes, observed_utc=observed_utc, basis=basis, applies_to=applies_to, now_dt=now_dt,
        )


def _record_locked(
    memory_path: Path, *, kind: str, topic_key: str, scope: str, clean_claim: str,
    clean_prov: str, confidence: float, expires_utc: str | None, supersedes: str | None,
    observed_utc: str | None, basis: str, applies_to: str, now_dt: datetime,
) -> dict[str, Any]:
    entries = _load_entries(memory_path)
    related = [e for e in entries if e.get("topic_key") == topic_key and e.get("scope") == scope
               and e.get("applies_to", "") == applies_to]
    peers = [e for e in related if e.get("status") in {"active", "conflicted"}]
    if supersedes is not None:
        targets = [e for e in entries if e.get("memory_id") == supersedes]
        if len(targets) != 1 or targets[0] not in peers:
            raise GroundedMemoryError("Supersession requires a unique current record in the same topic and scope.")
        target = targets[0]
        peers.remove(target)
        if (target.get("kind") == kind and target.get("claim") == clean_claim
                and target.get("provenance") == clean_prov and target.get("expires_utc") == expires_utc):
            return target
    for peer in peers:
        if peer.get("kind") == kind and peer.get("claim") == clean_claim and peer.get("provenance") == clean_prov:
            if supersedes is not None:
                raise GroundedMemoryError("The correction duplicates another current record.")
            if observed_utc is None or observed_utc == peer.get("observed_utc"):
                return peer
            break  # the same source saw it again at another time: keep both sightings

    if supersedes is None and observed_utc is None:
        corrected = {e.get("supersedes") for e in peers} - {None}
        for entry in related:  # reading the same undated source again must not reopen what was corrected
            if (entry["memory_id"] in corrected and entry.get("kind") == kind and entry.get("claim") == clean_claim
                    and entry.get("provenance") == clean_prov):
                return entry

    identity = [scope, kind, topic_key, clean_claim, clean_prov, now_dt.isoformat(), supersedes]
    if observed_utc is not None:
        if supersedes is None:
            for entry in related:  # importing an old sighting twice must not add a second copy
                if (entry.get("observed_utc") == observed_utc and entry.get("kind") == kind
                        and entry.get("claim") == clean_claim and entry.get("provenance") == clean_prov):
                    return entry
        identity.append(observed_utc)
    if applies_to:
        identity.append(applies_to)
    digest = hashlib.sha256(json.dumps(identity).encode("utf-8")).hexdigest()[:16]
    memory_id = f"mem-{digest}"
    if any(e.get("memory_id") == memory_id for e in entries):
        raise GroundedMemoryError("Duplicate memory ID.")
    if supersedes is not None:
        target.update(status="superseded", superseded_by=memory_id)
    new_entry: dict[str, Any] = {
        "memory_id": memory_id,
        "kind": kind,
        "topic_key": topic_key,
        "claim": clean_claim,
        "provenance": clean_prov,
        "confidence": round(float(confidence), 4),
        "scope": scope,
        "status": "active",
        "evidence_kind": "remembered_evidence",
        "basis": basis,
        "applies_to": applies_to,
        "created_utc": now_dt.isoformat(timespec="seconds"),
        "expires_utc": expires_utc,
        "supersedes": supersedes,
        "conflicts_with": [],
    }
    if observed_utc is not None:
        new_entry["observed_utc"] = observed_utc
    entries.append(new_entry)
    _settle([*peers, new_entry])
    _write_entries(memory_path, entries)
    return new_entry


def _settle(records: list[dict[str, Any]]) -> None:
    """Retire outdated records of one topic, then link the ones that still disagree."""
    replaced: dict[str, dict[str, Any]] = {}
    for old in records:
        later = [e for e in records if memory_conflicts.settles(e, old)]
        if later:
            replaced[old["memory_id"]] = max(later, key=lambda e: (e["observed_utc"], e["memory_id"]))
    for old in records:
        if old["memory_id"] in replaced:
            old.update(status="superseded", superseded_by=replaced[old["memory_id"]]["memory_id"], conflicts_with=[])
    current = [e for e in records if e["memory_id"] not in replaced]
    for entry in current:
        entry["conflicts_with"] = [
            e["memory_id"] for e in current if e is not entry and memory_conflicts.clash(e, entry)
        ]
        entry["status"] = "conflicted" if entry["conflicts_with"] else "active"


def retrieve_memories(
    query: str,
    *,
    allowed_scopes: set[str] | None = None,
    kinds: set[str] | None = None,
    include_stale: bool = False,
    active_only: bool = False,
    prefer_complete_words: bool = False,
    limit: int = 10,
    memory_path: Path = DEFAULT_MEMORY_PATH,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Retrieve relevant, non-stale memories with explicit conflict & provenance flags.

    Matches are ordered by BM25 relevance among the entries the caller may see; the older word
    counts, confidence and the id only break ties. A conflict counts only while a record on its other side is
    still current. ``possible_conflicts`` lists pairs from different topics, at least one of them returned, whose
    wording suggests two values for one thing. The newer goes first when both are dated, and nothing stored is changed.
    """
    scopes = allowed_scopes if allowed_scopes is not None else {"research_public"}
    if not scopes.issubset(ALLOWED_SCOPES):
        raise GroundedMemoryError("Requested scope is outside permitted research memory scopes.")
    now_dt = _utc_now(now)
    terms = {w for w in re.findall(r"[a-z0-9_]+", query.lower()) if len(w) >= 2}

    entries = _load_entries(memory_path)
    expired = {
        e.get("memory_id") for e in entries
        if e.get("expires_utc") is not None and _parse_iso(str(e["expires_utc"])) <= now_dt
    }
    visible: list[tuple[str, dict[str, Any]]] = []
    results: list[tuple[float, int, int, dict[str, Any]]] = []
    conflicts: list[dict[str, Any]] = []
    stale_skipped = 0

    for entry in entries:
        if entry.get("scope") not in scopes:
            continue
        if kinds is not None and entry.get("kind") not in kinds:
            continue
        effective_status = "expired" if entry.get("memory_id") in expired else entry.get("status", "active")
        rivals = entry.get("conflicts_with", [])
        if effective_status == "conflicted" and rivals and expired.issuperset(rivals):
            effective_status = "active"
        if effective_status in {"superseded", "expired"} and not include_stale:
            stale_skipped += 1
            continue

        if active_only and effective_status != "active":
            continue

        haystack = f"{entry.get('topic_key', '')} {entry.get('claim', '')} {entry.get('kind', '')}".lower()
        visible.append((haystack, {**entry, "effective_status": effective_status}))

    relevance = bm25_scores(query, [haystack for haystack, _ in visible])
    for (haystack, item), relevant in zip(visible, relevance, strict=True):
        score = sum(1 for t in terms if t in haystack) if terms else 1
        if terms and score == 0 and relevant == 0:
            continue

        whole_word_score = 0
        if prefer_complete_words and terms:
            whole_word_score = len(terms & set(re.findall(r"[a-z0-9_]+", haystack)))
        results.append((relevant, whole_word_score, score, item))
        if item["effective_status"] == "conflicted":
            conflicts.append({
                "memory_id": item["memory_id"],
                "topic_key": item["topic_key"],
                "claim": item["claim"],
                "conflicts_with": item.get("conflicts_with", []),
            })

    results.sort(key=lambda match: (
        -match[0], -match[1], -match[2], -float(match[3].get("confidence", 0.0)), match[3]["memory_id"]
    ))
    # look a little past the limit, so a newer version ranked just below it is not cut off
    pool, possible_conflicts = memory_conflicts.order_by_wording(
        [item for *_, item in results[:limit + CONFLICT_LOOKAHEAD]])
    matched = pool[:limit]
    returned = {e["memory_id"] for e in matched}
    possible_conflicts = [pair for pair in possible_conflicts if returned & set(pair["memory_ids"])]
    return {
        "query": query,
        "count": len(matched),
        "stale_rejected": stale_skipped,
        "has_conflicts": bool(conflicts),
        "conflicts": conflicts,
        "possible_conflicts": possible_conflicts,
        "entries": matched,
    }


def standing(
    *, applies_to: str = "", scope: str = "research_public", memory_path: Path = DEFAULT_MEMORY_PATH, now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Every current, unexpired claim about everywhere or about ``applies_to``, skills aside. For ``checked_memory.weigh``.

    A correction also carries the claim it corrected, as ``corrected_claim``.
    """
    entries = _load_entries(memory_path)
    claims = {e["memory_id"]: e["claim"] for e in entries}
    now_dt = _utc_now(now)
    return [
        {**e, **({"corrected_claim": claims[e["supersedes"]]} if e.get("supersedes") in claims else {})} for e in entries
        if e.get("scope") == scope and e.get("kind") != "skill" and e.get("status") in {"active", "conflicted"}
        and e.get("applies_to", "") in {"", applies_to}
        and (e.get("expires_utc") is None or _parse_iso(str(e["expires_utc"])) > now_dt)
    ]


def _verified_package_memory_record(
    repo_root: Path,
    package_path: Path,
    approvals_dir: Path,
) -> tuple[dict[str, Any], str] | None:
    """Return a schema/hash-verified package and its verified approval outcome."""
    from . import improvement_package

    if package_path.is_symlink():
        return None
    try:
        validation = improvement_package.validate_package(repo_root, package_path)
    except (OSError, TypeError, ValueError):
        return None
    if not isinstance(validation, dict) or validation.get("valid") is not True:
        return None

    try:
        package = json.loads(package_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(package, dict):
        return None
    package_id = validation.get("package_id")
    package_sha256 = validation.get("package_sha256")
    patch_sha256 = validation.get("patch_sha256")
    if (not isinstance(package_id, str) or not package_id
            or package_path.name != f"{package_id}.json"
            or package.get("package_id") != package_id
            or not isinstance(package_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", package_sha256)
            or package.get("package_sha256") != package_sha256
            or not isinstance(patch_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", patch_sha256)
            or package.get("patch_sha256") != patch_sha256
            or validation.get("status") != "awaiting_owner_approval"
            or validation.get("validation_status") != "passed"
            or not isinstance(package.get("summary"), str)):
        return None

    try:
        approvals_info = approvals_dir.lstat()
    except FileNotFoundError:
        approvals_info = None
    except OSError:
        return None
    if approvals_info is not None and (
        not stat.S_ISDIR(approvals_info.st_mode)
        or stat.S_ISLNK(approvals_info.st_mode)
        or approvals_info.st_mode & 0o077
    ):
        return None
    approval_path = approvals_dir / f"{package_id}.json"
    rejected_path = approvals_dir / f"{package_id}.rejected.json"
    try:
        rejected_info = rejected_path.lstat()
    except FileNotFoundError:
        rejected_info = None
    except OSError:
        return None
    if rejected_info is not None:
        # There is no rejection-record contract to verify, so do not infer an outcome.
        return None
    try:
        approval_info = approval_path.lstat()
    except FileNotFoundError:
        approval_info = None
    except OSError:
        return None
    if approval_info is None:
        if validation.get("applicable") is not True:
            return None
        return package, "awaiting_approval"
    if (not stat.S_ISREG(approval_info.st_mode)
            or stat.S_ISLNK(approval_info.st_mode)
            or approval_info.st_mode & 0o077
            or approval_info.st_size > 100_000):
        return None

    try:
        approval = json.loads(approval_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(approval, dict):
        return None
    approved_at = approval.get("approved_at_utc")
    try:
        if not isinstance(approved_at, str):
            return None
        parsed_approved_at = datetime.fromisoformat(approved_at.replace("Z", "+00:00"))
        if parsed_approved_at.tzinfo is None or parsed_approved_at.utcoffset() is None:
            return None
    except (TypeError, ValueError):
        return None

    if (approval.get("schema_version") != "solaceo-improvement-approval-v1"
            or approval.get("approval_method") != "explicit_cli_patch_sha256"
            or approval.get("package_id") != package_id
            or approval.get("package_sha256") != package_sha256
            or approval.get("patch_sha256") != patch_sha256
            or approval.get("approved_digest") != patch_sha256
            or approval.get("apply_status") != "approved_and_applied"
            or validation.get("validation_status") != "passed"
            or approval.get("base_commit") != package.get("base_commit")
            or approval.get("source_snapshot_sha256") != package.get("source_snapshot_sha256")
            or approval.get("candidate_archive_sha256") != package.get("candidate_archive_sha256")
            or approval.get("base_file_hashes") != package.get("base_file_hashes")
            or approval.get("changed_paths") != package.get("changed_paths")
            or approval.get("committed") is not False
            or approval.get("pushed") is not False
            or approval.get("deployed") is not False):
        return None
    return {**package, "approved_at_utc": approved_at}, "applied"


def _known_date(stamp: object) -> str | None:
    """A source's own date, or None if it is missing, unreadable or still ahead of the UTC clock."""
    try:
        seen = _parse_iso(str(stamp))
    except ValueError:
        return None
    return seen.isoformat() if seen <= _utc_now() else None


def _record_managed(*, topic_key: str, claim: str, scope: str, seen: object, memory_path: Path, **fields: Any) -> bool:
    """Keep one current record per topic for a source that is re-read in full on every sync."""
    current = [
        e for e in _load_entries(memory_path)
        if e.get("scope") == scope and e.get("topic_key") == topic_key and e.get("status") in {"active", "conflicted"}
    ]
    if current and current[-1].get("claim") == claim.strip():
        return False
    record_memory(
        topic_key=topic_key, claim=claim, scope=scope, observed_utc=_known_date(seen),
        supersedes=current[-1]["memory_id"] if current else None, memory_path=memory_path, **fields,
    )
    return True


def sync_repository_memory(
    *,
    repo_root: Path = REPO_ROOT,
    memory_path: Path = DEFAULT_MEMORY_PATH,
) -> dict[str, Any]:
    """Ingest verified packages, approvals, and benchmark reports into grounded memory."""
    recorded = 0
    pkg_dir = repo_root / "improvement_packages"
    approvals_dir = repo_root / ".solaceo-approvals"
    if pkg_dir.is_dir() and not pkg_dir.is_symlink():
        for pkg_file in sorted(pkg_dir.glob("improvement-*.json")):
            try:
                package_file_info = pkg_file.lstat()
            except OSError:
                continue
            if (pkg_file.parent != pkg_dir
                    or not stat.S_ISREG(package_file_info.st_mode)
                    or stat.S_ISLNK(package_file_info.st_mode)):
                continue
            verified_package = _verified_package_memory_record(repo_root, pkg_file, approvals_dir)
            if verified_package is None:
                continue
            pkg, outcome = verified_package
            pkg_id = pkg["package_id"]
            topic = f"package/{pkg_id.lower()}"
            claim = f"Package {pkg_id} ({outcome}): {pkg.get('summary', '')[:200]}"
            prov = f"{pkg_file.relative_to(repo_root).as_posix()}#sha256={pkg['package_sha256'][:16]}"
            try:
                recorded += _record_managed(
                    kind="episode" if outcome == "applied" else "decision",
                    topic_key=topic,
                    claim=claim,
                    provenance=prov,
                    confidence=1.0,
                    scope="research_public",
                    seen=pkg.get("approved_at_utc") if outcome == "applied" else pkg.get("created_utc"),
                    memory_path=memory_path,
                )
            except GroundedMemoryError:
                continue

    results_dir = repo_root / "benchmarks" / "results"
    manifest_path = repo_root / "benchmarks" / "general_capability" / "manifest.json"
    newest: dict[str, tuple[datetime, str, str]] = {}  # several files can hold a result for one topic
    if results_dir.is_dir() and not results_dir.is_symlink():
        for res_file in sorted(results_dir.glob("*.json")):
            if res_file.is_symlink():
                continue
            try:
                rep = json.loads(res_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(rep, dict) or not isinstance(rep.get("reports"), dict):
                continue
            for key, sub in rep["reports"].items():
                if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", key):
                    continue
                try:
                    metadata = _validate_development_report(
                        sub,
                        role=f"repository-memory report {key}",
                        manifest_path=manifest_path,
                    )
                except GroundedMemoryError:
                    continue
                overall = sub["overall"]
                topic = f"benchmark/{metadata['suite_id']}/{key}".lower().replace("_", "-")
                claim = (
                    f"{sub['agent_id']} scored {overall['k']}/{overall['n']} "
                    f"(rate={overall['rate']}) on {metadata['suite_id']}."
                )
                prov = (
                    f"{res_file.relative_to(repo_root).as_posix()}"
                    f"#eval={metadata['evaluator_sha256'][:12]}"
                )
                made = _parse_iso(sub["created_utc"])
                if topic not in newest or made > newest[topic][0]:
                    newest[topic] = (made, claim, prov)
    for topic, (made, claim, prov) in newest.items():
        recorded += _record_managed(
            kind="fact", topic_key=topic, claim=claim, provenance=prov, confidence=0.98,
            scope="research_public", seen=made.isoformat(), memory_path=memory_path,
        )

    entries = _load_entries(memory_path)
    return {
        "memory_path": str(memory_path),
        "newly_recorded": recorded,
        "total_entries": len(entries),
        "active_entries": sum(1 for e in entries if e.get("status") == "active"),
        "conflicted_entries": sum(1 for e in entries if e.get("status") == "conflicted"),
    }


def synthesize_skill(
    *,
    skill_name: str,
    checklist: str,
    provenance: str,
    confidence: float = 0.92,
    scope: str = "research_public",
    memory_path: Path = DEFAULT_MEMORY_PATH,
) -> dict[str, Any]:
    """Promote a verified workflow checklist into a provenance-linked skill entry."""
    clean_name = re.sub(r"[^a-z0-9._-]+", "-", skill_name.strip().lower()).strip("-")
    if not clean_name:
        raise GroundedMemoryError("skill_name must contain alphanumeric characters.")
    topic = f"skill/{clean_name}"
    existing = [
        e for e in _load_entries(memory_path)
        if e.get("scope") == scope and e.get("topic_key") == topic and e.get("status") in {"active", "conflicted"}
    ]
    claim = f"Skill {clean_name}: {checklist.strip()}"
    if existing and existing[-1].get("claim") == claim:
        return existing[-1]
    return record_memory(
        kind="skill",
        topic_key=topic,
        claim=claim,
        provenance=provenance,
        confidence=confidence,
        scope=scope,
        supersedes=existing[-1]["memory_id"] if existing else None,
        memory_path=memory_path,
    )


def retrieve_skills(
    query: str,
    *,
    limit: int = 5,
    memory_path: Path = DEFAULT_MEMORY_PATH,
) -> dict[str, Any]:
    """Only active public skills can enter model prompts."""
    return retrieve_memories(
        query,
        allowed_scopes={"research_public"},
        kinds={"skill"},
        active_only=True,
        prefer_complete_words=True,
        limit=limit,
        memory_path=memory_path,
    )


def sync_downstream_failure_memories(
    *,
    repo_root: Path = REPO_ROOT,
    memory_path: Path = DEFAULT_MEMORY_PATH,
) -> dict[str, Any]:
    """Ingest synthetic-development downstream scorecard & run summaries (no sealed data)."""
    recorded = 0
    scorecard_path = repo_root / "docs" / "scorecard.json"
    if scorecard_path.is_file() and not scorecard_path.is_symlink():
        try:
            card = json.loads(scorecard_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            card = {}
        for cat in card.get("categories", []) if isinstance(card, dict) else []:
            if not isinstance(cat, dict) or cat.get("id") is None:
                continue
            cid = str(cat["id"]).lower().replace("_", "-")
            name = str(cat.get("name", f"category-{cid}"))
            score = float(cat.get("score") or 0.0)
            summary = str(cat.get("today", "")).replace("`", "")[:180]
            topic = f"downstream/scorecard-{cid}"
            claim = f"Solaceo AI downstream '{name}' ({score}/10): {summary}"
            try:
                recorded += _record_managed(
                    kind="failure" if score < 7.0 else "fact",
                    topic_key=topic,
                    claim=claim,
                    provenance="docs/scorecard.json",
                    confidence=0.95,
                    scope="research_internal",
                    seen=cat.get("measured_utc"),
                    memory_path=memory_path,
                )
            except GroundedMemoryError:
                continue

    runs_dir = repo_root / "src" / "solaceo_autonomous" / "runs"
    if runs_dir.is_dir():
        try:
            from . import research_history

            runs = research_history.verified_completed_runs()
        except Exception:
            runs = []
        best: dict[str, float] = {}
        latest: dict[str, tuple[float, float | None, str]] = {}  # accuracy, best before it, run
        for run in runs:
            metrics_map = run.get("development_metrics") or {}
            accs = [
                float(m["accuracy"])
                for m in metrics_map.values()
                if isinstance(m, dict) and isinstance(m.get("accuracy"), (int, float))
            ]
            if not accs:
                continue
            for ds in run.get("dataset_ids", []):
                latest[ds] = (max(accs), best.get(ds), str(run.get("run_id", "")))
                best[ds] = max(accs + [best[ds]] if ds in best else accs)
        known = {e.get("topic_key") for e in _load_entries(memory_path) if e.get("scope") == "research_internal"}
        for ds, (accuracy, before, run_id) in latest.items():
            slug = re.sub(r"[^a-z0-9._-]+", "-", str(ds).lower()).strip("-")
            topic = f"downstream/regression-{slug}"
            regressed = before is not None and accuracy < before - 0.02
            if regressed:
                claim = (
                    f"Development accuracy regressed on {ds}: latest={accuracy:.4f} vs best={before:.4f} "
                    f"(run={run_id})."
                )
            elif topic in known:  # an earlier regression is over
                claim = f"Development accuracy recovered on {ds}: latest={accuracy:.4f} (run={run_id})."
            else:
                continue
            stamp = re.search(r"\d{8}T\d{6}$", run_id)
            try:
                recorded += _record_managed(
                    kind="failure" if regressed else "fact",
                    topic_key=topic,
                    claim=claim,
                    provenance=f"research_history:{run_id}",
                    confidence=0.95,
                    scope="research_internal",
                    seen=stamp.group() + "+00:00" if stamp else None,
                    memory_path=memory_path,
                )
            except GroundedMemoryError:
                continue
    return {"newly_recorded": recorded, "memory_path": str(memory_path)}


def _validate_development_report(
    report: object,
    *,
    role: str,
    manifest_path: Path | None = None,
    require_comparison_metrics: bool = False,
    require_signature: bool = False,
) -> dict[str, str]:
    """Fail closed unless a benchmark report matches a registered dev suite and evaluator."""
    from . import general_benchmark as benchmark

    def reject(reason: str) -> NoReturn:
        raise GroundedMemoryError(f"Cannot distill from invalid {role} report: {reason}")

    if not isinstance(report, dict):
        reject("report must be an object")
    try:
        sig_status = run_provenance.verify_payload(report)
    except run_provenance.ProvenanceError as exc:
        reject(f"provenance signature verification failed ({exc})")
    if sig_status == "invalid":
        reject("invalid provenance_signature")
    if require_signature and sig_status != "verified":
        reject("missing required provenance_signature")
    if report.get("report_version") != "solaceo-general-capability-report-v2":
        reject("unsupported or missing report_version")
    if report.get("split") != "development":
        reject("split must be exactly 'development'")
    if report.get("claim_level") != "model_agent_evaluation":
        reject("claim_level must be model_agent_evaluation")
    if report.get("model_capability_evidence") is not True:
        reject("model_capability_evidence must be true")

    suite_id = report.get("suite_id")
    suite_version = report.get("suite_version")
    suite_sha256 = report.get("suite_sha256")
    evaluator_sha256 = report.get("evaluator_sha256")
    if not all(isinstance(value, str) and value for value in (suite_id, suite_version)):
        reject("suite identity is missing or malformed")
    if not isinstance(suite_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", suite_sha256):
        reject("suite_sha256 is missing or malformed")
    if not isinstance(evaluator_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", evaluator_sha256):
        reject("evaluator_sha256 is missing or malformed")
    if not isinstance(report.get("agent_id"), str) or not report["agent_id"].strip():
        reject("agent_id is missing or malformed")
    try:
        created_utc = report.get("created_utc")
        if not isinstance(created_utc, str):
            raise ValueError("created_utc is missing")
        parsed_created_utc = datetime.fromisoformat(created_utc.replace("Z", "+00:00"))
        if parsed_created_utc.tzinfo is None or parsed_created_utc.utcoffset() is None:
            raise ValueError("created_utc must include a timezone")
    except (TypeError, ValueError):
        reject("created_utc is malformed")

    manifest = Path(manifest_path) if manifest_path is not None else benchmark.DEFAULT_MANIFEST
    try:
        manifest_data = benchmark.load_manifest(manifest)
    except (OSError, ValueError, TypeError) as exc:
        reject(f"registered suite manifest could not be verified ({type(exc).__name__})")
    if (manifest_data.get("manifest_version") != "solaceo-general-capability-manifest-v1"
            or manifest_data.get("solaceo_ai_data_excluded") is not True):
        reject("registered suite manifest metadata is missing or unsupported")
    manifest_entries = manifest_data["suites"]
    if any(not isinstance(item, dict) for item in manifest_entries):
        reject("registered suite manifest contains malformed entries")
    manifest_suite_ids: list[str] = []
    for item in manifest_entries:
        registered_id = item.get("suite_id")
        registered_version = item.get("version")
        registered_hash = item.get("sha256")
        if (not isinstance(registered_id, str) or not registered_id
                or not isinstance(registered_version, str) or not registered_version
                or item.get("split") not in {"development", "validation", "held_back"}
                or not isinstance(item.get("exposure_status"), str)
                or not isinstance(item.get("path"), str) or not item["path"]
                or not isinstance(registered_hash, str)
                or not re.fullmatch(r"[0-9a-f]{64}", registered_hash)
                or isinstance(item.get("task_count"), bool)
                or not isinstance(item.get("task_count"), int)
                or not isinstance(item.get("dimensions"), list)
                or any(not isinstance(dimension, str) or not dimension for dimension in item["dimensions"])):
            reject("registered suite manifest contains malformed entries")
        manifest_suite_ids.append(registered_id)
    if len(manifest_suite_ids) != len(set(manifest_suite_ids)):
        reject("registered suite manifest contains duplicate suite IDs")
    entries = [
        entry for entry in manifest_entries if entry.get("suite_id") == suite_id
    ]
    if len(entries) != 1:
        reject("suite_id is not uniquely registered")
    entry = entries[0]
    if entry.get("split") != "development":
        reject("registered suite is not development")
    if entry.get("version") != suite_version or entry.get("sha256") != suite_sha256:
        reject("suite version or hash does not match the registered suite")
    if report.get("exposure_status") != "visible_development" or entry.get("exposure_status") != "visible_development":
        reject("exposure status is not visible_development")

    relative_path = entry.get("path")
    if not isinstance(relative_path, str) or not relative_path:
        reject("registered suite path is missing")
    relative_suite_path = Path(relative_path)
    if relative_suite_path.is_absolute() or ".." in relative_suite_path.parts:
        reject("registered suite path is unsafe")
    suite_path = benchmark.REPO_ROOT / relative_suite_path
    benchmark_root = benchmark.BENCHMARK_DIR.resolve()
    try:
        resolved_suite_path = suite_path.resolve(strict=True)
        if not resolved_suite_path.is_relative_to(benchmark_root):
            reject("registered suite path escapes the benchmark directory")
        current_path = benchmark.REPO_ROOT
        for part in relative_suite_path.parts:
            current_path = current_path / part
            if current_path.is_symlink():
                reject("registered suite path contains a symlink")
    except (OSError, RuntimeError):
        reject("registered suite path could not be resolved")
    try:
        suite, raw_suite, exposure = benchmark.load_suite(
            resolved_suite_path,
            manifest_path=manifest,
        )
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        reject(f"registered development suite could not be verified ({type(exc).__name__})")
    if (suite.get("suite_id") != suite_id or suite.get("version") != suite_version
            or suite.get("split") != "development"
            or hashlib.sha256(raw_suite).hexdigest() != suite_sha256
            or exposure != "visible_development"):
        reject("loaded suite metadata does not match the report")
    if (entry["task_count"] != len(suite["tasks"])
            or set(entry["dimensions"]) != {task["dimension"] for task in suite["tasks"]}):
        reject("registered suite manifest summary does not match the suite")

    current_evaluator = hashlib.sha256()
    try:
        for path in sorted(benchmark.EVALUATOR_FILES, key=lambda item: item.as_posix()):
            if path.is_symlink() or not path.is_file():
                reject("an evaluator source file is missing or unsafe")
            current_evaluator.update(hashlib.sha256(path.read_bytes()).hexdigest().encode("ascii"))
    except OSError:
        reject("evaluator sources could not be verified")
    if current_evaluator.hexdigest() != evaluator_sha256:
        reject("evaluator_sha256 does not match the current evaluator")

    overall = report.get("overall")
    calibration = report.get("calibration")
    taxonomy = report.get("failure_taxonomy")
    by_dimension = report.get("by_dimension")
    episodes = report.get("episodes")

    def finite_number(value: object, *, minimum: float, maximum: float | None = None) -> bool:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        try:
            numeric = float(value)
        except (OverflowError, ValueError):
            return False
        return math.isfinite(numeric) and numeric >= minimum and (maximum is None or numeric <= maximum)

    def valid_rate_summary(summary: object, expected_count: int) -> bool:
        if not isinstance(summary, dict):
            return False
        wins = summary.get("k")
        count = summary.get("n")
        rate = summary.get("rate")
        if (isinstance(wins, bool) or not isinstance(wins, int)
                or isinstance(count, bool) or not isinstance(count, int)
                or count != expected_count or not 0 <= wins <= count
                or not finite_number(rate, minimum=0.0, maximum=1.0)):
            return False
        return abs(float(rate) - round(wins / count, 6)) <= 1e-6

    if (not isinstance(episodes, list) or len(episodes) != len(suite["tasks"])):
        reject("episode records are malformed")
    expected_tasks = {task["task_id"]: task for task in suite["tasks"]}
    episodes_by_id: dict[str, dict[str, Any]] = {}
    for episode in episodes:
        if not isinstance(episode, dict):
            reject("episode records are malformed")
        task_id = episode.get("task_id")
        if (not isinstance(task_id, str) or task_id not in expected_tasks
                or task_id in episodes_by_id
                or episode.get("dimension") != expected_tasks[task_id]["dimension"]
                or episode.get("family") != expected_tasks[task_id]["family"]
                or episode.get("generator_id") != expected_tasks[task_id]["generator_id"]
                or not isinstance(episode.get("success"), bool)
                or isinstance(episode.get("tool_calls"), bool)
                or not isinstance(episode.get("tool_calls"), int)
                or episode["tool_calls"] < 0
                or not isinstance(episode.get("failure_tags"), list)
                or any(not isinstance(tag, str) or not tag for tag in episode["failure_tags"])):
            reject("episode records do not match the registered suite")
        episodes_by_id[task_id] = episode
    if set(episodes_by_id) != set(expected_tasks):
        reject("episode records do not cover the registered suite")

    total_wins = sum(1 for episode in episodes_by_id.values() if episode["success"])
    if (not isinstance(overall, dict)
            or not valid_rate_summary(overall, len(suite["tasks"]))
            or overall.get("k") != total_wins
            or not finite_number(overall.get("mean_tool_calls"), minimum=0.0)):
        reject("overall metrics are malformed")
    expected_mean_calls = round(
        sum(episode["tool_calls"] for episode in episodes_by_id.values()) / len(episodes_by_id), 4
    )
    if abs(float(overall["mean_tool_calls"]) - expected_mean_calls) > 0.0001:
        reject("overall metrics do not match the episode records")
    if not isinstance(calibration, dict):
        reject("calibration metrics are malformed")
    scored_episodes: list[dict[str, Any]] = []
    for episode in episodes_by_id.values():
        confidence = episode.get("confidence")
        brier_error = episode.get("brier_error")
        if confidence is None and brier_error is None:
            continue
        if (not finite_number(confidence, minimum=0.0, maximum=1.0)
                or not finite_number(brier_error, minimum=0.0, maximum=1.0)):
            reject("episode calibration data is malformed")
        expected_brier_error = (float(confidence) - (1.0 if episode["success"] else 0.0)) ** 2
        if abs(float(brier_error) - expected_brier_error) > 1e-12:
            reject("episode Brier error does not match confidence and outcome")
        scored_episodes.append(episode)
    calibration_count = calibration.get("count")
    if (isinstance(calibration_count, bool) or not isinstance(calibration_count, int)
            or calibration_count != len(scored_episodes)):
        reject("calibration metrics are malformed")
    brier_score = calibration.get("brier_score")
    if calibration_count == 0:
        if (brier_score is not None or require_comparison_metrics
                or calibration.get("mean_confidence") is not None
                or calibration.get("empirical_accuracy") is not None
                or calibration.get("abs_calibration_gap") is not None):
            reject("calibration metrics are unavailable for report comparison")
    else:
        expected_brier = round(
            sum(episode["brier_error"] for episode in scored_episodes) / calibration_count, 6
        )
        mean_confidence = (
            sum(float(episode["confidence"]) for episode in scored_episodes) / calibration_count
        )
        empirical_accuracy = (
            sum(1.0 if episode["success"] else 0.0 for episode in scored_episodes) / calibration_count
        )
        expected_mean_confidence = round(mean_confidence, 6)
        expected_empirical_accuracy = round(empirical_accuracy, 6)
        expected_calibration_gap = round(abs(mean_confidence - empirical_accuracy), 6)
        if (not finite_number(brier_score, minimum=0.0, maximum=1.0)
                or abs(float(brier_score) - expected_brier) > 1e-6
                or not finite_number(calibration.get("mean_confidence"), minimum=0.0, maximum=1.0)
                or abs(float(calibration["mean_confidence"]) - expected_mean_confidence) > 1e-6
                or not finite_number(calibration.get("empirical_accuracy"), minimum=0.0, maximum=1.0)
                or abs(float(calibration["empirical_accuracy"]) - expected_empirical_accuracy) > 1e-6
                or not finite_number(calibration.get("abs_calibration_gap"), minimum=0.0, maximum=1.0)
                or abs(float(calibration["abs_calibration_gap"]) - expected_calibration_gap) > 1e-6):
            reject("calibration metrics do not match the episode records")

    expected_taxonomy: dict[str, list[str]] = {}
    for task_id, episode in episodes_by_id.items():
        if episode["success"]:
            continue
        for tag in episode["failure_tags"] or ["wrong_answer"]:
            expected_taxonomy.setdefault(tag, []).append(task_id)
    expected_taxonomy = {
        tag: sorted(task_ids) for tag, task_ids in sorted(expected_taxonomy.items())
    }
    if not isinstance(taxonomy, dict) or any(
        not isinstance(tag, str) or not tag or not isinstance(info, dict)
        or isinstance(info.get("count"), bool) or not isinstance(info.get("count"), int)
        or info["count"] <= 0
        or not isinstance(info.get("task_ids"), list)
        or len(info["task_ids"]) != info["count"]
        or any(not isinstance(task_id, str) or not task_id for task_id in info["task_ids"])
        or len(set(info["task_ids"])) != len(info["task_ids"])
        for tag, info in taxonomy.items()
    ):
        reject("failure taxonomy is malformed")
    suite_task_ids = {task["task_id"] for task in suite["tasks"]}
    if any(task_id not in suite_task_ids for info in taxonomy.values() for task_id in info["task_ids"]):
        reject("failure taxonomy references tasks outside the registered suite")
    observed_taxonomy = {
        tag: sorted(info["task_ids"]) for tag, info in sorted(taxonomy.items())
    }
    if observed_taxonomy != expected_taxonomy:
        reject("failure taxonomy does not match the episode records")

    expected_dimensions: dict[str, int] = {}
    for task in suite["tasks"]:
        expected_dimensions[task["dimension"]] = expected_dimensions.get(task["dimension"], 0) + 1
    if (not isinstance(by_dimension, dict)
            or set(by_dimension) != set(expected_dimensions)
            or any(not isinstance(dimension, str)
                   or not valid_rate_summary(stats, expected_dimensions[dimension])
                   for dimension, stats in by_dimension.items())):
        reject("by_dimension metrics are malformed")
    for dimension, stats in by_dimension.items():
        dimension_episodes = [
            episode for episode in episodes_by_id.values()
            if episode["dimension"] == dimension
        ]
        dimension_wins = sum(1 for episode in dimension_episodes if episode["success"])
        if stats["k"] != dimension_wins:
            reject("by_dimension metrics do not match the episode records")

    return {
        "suite_id": suite_id,
        "suite_version": suite_version,
        "suite_sha256": suite_sha256,
        "evaluator_sha256": evaluator_sha256,
    }


def distill_and_prune_skills(
    dev_report: dict[str, Any],
    *,
    baseline_report: dict[str, Any] | None = None,
    memory_path: Path = DEFAULT_MEMORY_PATH,
    manifest_path: Path | None = None,
    require_signature: bool = False,
) -> dict[str, Any]:
    """Distill dev-only failure patterns into skills and supersede regression-inducing skills."""
    dev_metadata = _validate_development_report(
        dev_report,
        role="candidate",
        manifest_path=manifest_path,
        require_comparison_metrics=baseline_report is not None,
        require_signature=require_signature,
    )
    if baseline_report is not None:
        baseline_metadata = _validate_development_report(
            baseline_report,
            role="baseline",
            manifest_path=manifest_path,
            require_comparison_metrics=True,
            require_signature=require_signature,
        )
        if baseline_metadata != dev_metadata:
            raise GroundedMemoryError(
                "Cannot distill or prune skills from reports with mismatched suite or evaluator metadata."
            )

    distilled: list[str] = []
    pruned: list[str] = []
    suite_id = dev_metadata["suite_id"]
    taxonomy = dev_report["failure_taxonomy"]

    relevant_debug_failures = [
        episode for episode in dev_report["episodes"]
        if not episode["success"]
        and episode["dimension"] == "tool_use"
        and "debug" in episode["family"].casefold()
        and "constraint_violation" in episode["failure_tags"]
    ]
    if relevant_debug_failures:
        entry = synthesize_skill(
            skill_name="tool_use-ast-debugging",
            checklist=(
                "Read all files/specs before editing; never add `import` or private `_names` across shared "
                "virtual `.py` namespaces; check bounds/exceptions carefully; verify with `run_checks` after final edit."
            ),
            provenance=f"distill:{suite_id}#constraint_violation",
            confidence=0.95,
            scope="research_public",
            memory_path=memory_path,
        )
        distilled.append(entry["topic_key"])

    if baseline_report is not None:
        base_rate = float(baseline_report["overall"]["rate"])
        cand_rate = float(dev_report["overall"]["rate"])
        base_brier = float(baseline_report["calibration"]["brier_score"])
        cand_brier = float(dev_report["calibration"]["brier_score"])
        base_calls = float(baseline_report["overall"]["mean_tool_calls"])
        cand_calls = float(dev_report["overall"]["mean_tool_calls"])
        if cand_rate <= base_rate and cand_brier > base_brier + 0.01 and cand_calls > base_calls:
            with _memory_lock(memory_path):
                entries = _load_entries(memory_path)
                candidate_by_dim = dev_report["by_dimension"]
                baseline_by_dim = baseline_report["by_dimension"]
                regressed_dims = {
                    dimension for dimension, candidate_stats in candidate_by_dim.items()
                    if dimension in baseline_by_dim
                    and float(candidate_stats["rate"]) + 1e-6 < float(baseline_by_dim[dimension]["rate"])
                }

                def skill_dimension(topic_key: str) -> str | None:
                    if not topic_key.startswith("skill/"):
                        return None
                    skill_name = topic_key.removeprefix("skill/")
                    for dimension in candidate_by_dim:
                        if (skill_name == dimension
                                or skill_name.startswith(f"{dimension}-")
                                or skill_name.startswith(f"{dimension}/")
                                or skill_name.startswith(f"{dimension}_")):
                            return dimension
                    return None

                changed = False
                for entry in entries:
                    if (entry.get("kind") != "skill" or entry.get("status") != "active"
                            or entry.get("scope") != "research_public"):
                        continue
                    topic = str(entry.get("topic_key", ""))
                    if topic in distilled or skill_dimension(topic) not in regressed_dims:
                        continue
                    entry["status"] = "superseded"
                    entry["superseded_by"] = f"pruned:{suite_id}"
                    pruned.append(topic)
                    changed = True
                if changed:
                    _write_entries(memory_path, entries)

    return {"distilled": distilled, "pruned": pruned, "memory_path": str(memory_path)}

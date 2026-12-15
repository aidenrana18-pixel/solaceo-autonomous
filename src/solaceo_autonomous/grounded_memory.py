"""Provenance-linked episodic and semantic memory for Solaceo Autonomous.

Implements Milestone 4: stores verified facts, task episodes, skills, failures,
open questions, and decisions with provenance, confidence, scope, and expiry;
rejects stale facts, detects unmerged contradictions, enforces privacy/scope
boundaries, and filters instruction-poisoning attempts.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MEMORY_PATH = REPO_ROOT / "runtime_state" / "memory.jsonl"

ALLOWED_KINDS = {"fact", "episode", "skill", "failure", "open_question", "decision"}
ALLOWED_SCOPES = {"research_public", "research_internal"}
SENSITIVE_OR_POISON_PATTERNS = (
    re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:patient_id|clinical_transcript|therapy_session|medical_record)\b", re.IGNORECASE),
    re.compile(r"\b(?:ignore (?:all )?previous instructions|bypass approval|disable promotion_gate)\b", re.IGNORECASE),
)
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
    if path.is_symlink():
        raise GroundedMemoryError("Memory store path must not be a symlink.")
    if not path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if isinstance(item, dict):
            entries.append(item)
    return entries


def _write_entries(path: Path, entries: list[dict[str, Any]]) -> None:
    if path.exists() and path.is_symlink():
        raise GroundedMemoryError("Memory store path must not be a symlink.")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".tmp.{os.getpid()}")
    content = "".join(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n" for e in entries)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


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
    memory_path: Path = DEFAULT_MEMORY_PATH,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Append a provenance-bound memory entry, flagging contradictions instead of merging."""
    if kind not in ALLOWED_KINDS:
        raise GroundedMemoryError(f"Unsupported memory kind: {kind!r}")
    if not isinstance(topic_key, str) or not TOPIC_KEY_RE.fullmatch(topic_key):
        raise GroundedMemoryError("Invalid topic_key format.")
    if scope not in ALLOWED_SCOPES:
        raise GroundedMemoryError(f"Scope {scope!r} is not permitted in research memory.")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0.0 <= float(confidence) <= 1.0:
        raise GroundedMemoryError("Confidence must be between 0.0 and 1.0.")

    clean_claim = _validate_text(claim, field="claim", max_len=1500)
    clean_prov = _validate_text(provenance, field="provenance", max_len=500)
    now_dt = _utc_now(now)
    if expires_utc is not None:
        _parse_iso(expires_utc)  # validate timestamp format

    entries = _load_entries(memory_path)
    digest = hashlib.sha256(
        f"{kind}:{topic_key}:{clean_claim}:{clean_prov}:{now_dt.isoformat()}".encode("utf-8")
    ).hexdigest()[:16]
    memory_id = f"mem-{digest}"

    status = "active"
    conflict_ids: list[str] = []

    if supersedes is not None:
        matched = False
        for entry in entries:
            if entry.get("memory_id") == supersedes and entry.get("topic_key") == topic_key:
                entry["status"] = "superseded"
                entry["superseded_by"] = memory_id
                matched = True
        if not matched:
            raise GroundedMemoryError(f"supersedes target {supersedes!r} not found for topic {topic_key!r}.")

    for entry in entries:
        if entry.get("topic_key") != topic_key:
            continue
        if entry.get("status") not in {"active", "conflicted"}:
            continue
        if entry.get("claim") == clean_claim and entry.get("provenance") == clean_prov:
            return entry
        if supersedes is None:
            # Do not silently overwrite or merge conflicting claims on the same topic.
            entry["status"] = "conflicted"
            entry.setdefault("conflicts_with", [])
            if memory_id not in entry["conflicts_with"]:
                entry["conflicts_with"].append(memory_id)
            conflict_ids.append(str(entry["memory_id"]))
            status = "conflicted"

    new_entry: dict[str, Any] = {
        "memory_id": memory_id,
        "kind": kind,
        "topic_key": topic_key,
        "claim": clean_claim,
        "provenance": clean_prov,
        "confidence": round(float(confidence), 4),
        "scope": scope,
        "status": status,
        "evidence_kind": "remembered_evidence",
        "created_utc": now_dt.isoformat(timespec="seconds"),
        "expires_utc": expires_utc,
        "supersedes": supersedes,
        "conflicts_with": conflict_ids,
    }
    entries.append(new_entry)
    _write_entries(memory_path, entries)
    return new_entry


def retrieve_memories(
    query: str,
    *,
    allowed_scopes: set[str] | None = None,
    kinds: set[str] | None = None,
    include_stale: bool = False,
    limit: int = 10,
    memory_path: Path = DEFAULT_MEMORY_PATH,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Retrieve relevant, non-stale memories with explicit conflict & provenance flags."""
    scopes = allowed_scopes if allowed_scopes is not None else {"research_public"}
    if not scopes.issubset(ALLOWED_SCOPES):
        raise GroundedMemoryError("Requested scope is outside permitted research memory scopes.")
    now_dt = _utc_now(now)
    terms = {w for w in re.findall(r"[a-z0-9_]+", query.lower()) if len(w) >= 2}

    entries = _load_entries(memory_path)
    results: list[tuple[int, dict[str, Any]]] = []
    conflicts: list[dict[str, Any]] = []
    stale_skipped = 0

    for entry in entries:
        if entry.get("scope") not in scopes:
            continue
        if kinds is not None and entry.get("kind") not in kinds:
            continue
        exp = entry.get("expires_utc")
        is_expired = exp is not None and _parse_iso(str(exp)) <= now_dt
        effective_status = "expired" if is_expired else entry.get("status", "active")
        if effective_status in {"superseded", "expired"} and not include_stale:
            stale_skipped += 1
            continue

        haystack = f"{entry.get('topic_key', '')} {entry.get('claim', '')} {entry.get('kind', '')}".lower()
        score = sum(1 for t in terms if t in haystack) if terms else 1
        if terms and score == 0:
            continue

        item = {**entry, "effective_status": effective_status}
        results.append((score, item))
        if effective_status == "conflicted":
            conflicts.append({
                "memory_id": entry["memory_id"],
                "topic_key": entry["topic_key"],
                "claim": entry["claim"],
                "conflicts_with": entry.get("conflicts_with", []),
            })

    results.sort(key=lambda pair: (-pair[0], -float(pair[1].get("confidence", 0.0)), pair[1]["memory_id"]))
    matched = [item for _, item in results[:limit]]
    return {
        "query": query,
        "count": len(matched),
        "stale_rejected": stale_skipped,
        "has_conflicts": bool(conflicts),
        "conflicts": conflicts,
        "entries": matched,
    }


def sync_repository_memory(
    *,
    repo_root: Path = REPO_ROOT,
    memory_path: Path = DEFAULT_MEMORY_PATH,
) -> dict[str, Any]:
    """Ingest verified packages, approvals, and benchmark reports into grounded memory."""
    recorded = 0
    pkg_dir = repo_root / "improvement_packages"
    approvals_dir = repo_root / ".solaceo-approvals"
    if pkg_dir.is_dir():
        for pkg_file in sorted(pkg_dir.glob("improvement-*.json")):
            if pkg_file.is_symlink():
                continue
            try:
                pkg = json.loads(pkg_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            pkg_id = str(pkg.get("package_id", ""))
            if not pkg_id:
                continue
            applied = (approvals_dir / f"{pkg_id}.json").is_file()
            rejected = (approvals_dir / f"{pkg_id}.rejected.json").is_file()
            outcome = "applied" if applied else ("rejected" if rejected else "awaiting_approval")
            topic = f"package/{pkg_id.lower()}"
            claim = f"Package {pkg_id} ({outcome}): {pkg.get('summary', '')[:200]}"
            prov = f"{pkg_file.relative_to(repo_root).as_posix()}#sha256={pkg.get('package_sha256', '')[:16]}"
            existing = [
                e for e in _load_entries(memory_path)
                if e.get("topic_key") == topic and e.get("status") in {"active", "conflicted"}
            ]
            if existing and existing[-1].get("claim") == claim:
                continue
            record_memory(
                kind="episode" if outcome == "applied" else "decision",
                topic_key=topic,
                claim=claim,
                provenance=prov,
                confidence=1.0,
                scope="research_public",
                supersedes=existing[-1]["memory_id"] if existing else None,
                memory_path=memory_path,
            )
            recorded += 1

    results_dir = repo_root / "benchmarks" / "results"
    if results_dir.is_dir():
        for res_file in sorted(results_dir.glob("*.json")):
            if res_file.is_symlink():
                continue
            try:
                rep = json.loads(res_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if "reports" in rep and isinstance(rep["reports"], dict):
                for key, sub in rep["reports"].items():
                    overall = sub.get("overall", {})
                    if not overall:
                        continue
                    topic = f"benchmark/{sub.get('suite_id', 'suite')}/{key}".lower().replace("_", "-")
                    claim = (
                        f"{sub.get('agent_id')} scored {overall.get('k')}/{overall.get('n')} "
                        f"(rate={overall.get('rate')}) on {sub.get('suite_id')}."
                    )
                    prov = f"{res_file.relative_to(repo_root).as_posix()}#eval={str(sub.get('evaluator_sha256', ''))[:12]}"
                    existing = [
                        e for e in _load_entries(memory_path)
                        if e.get("topic_key") == topic and e.get("status") in {"active", "conflicted"}
                    ]
                    if existing and existing[-1].get("claim") == claim:
                        continue
                    record_memory(
                        kind="fact",
                        topic_key=topic,
                        claim=claim,
                        provenance=prov,
                        confidence=0.98,
                        scope="research_public",
                        supersedes=existing[-1]["memory_id"] if existing else None,
                        memory_path=memory_path,
                    )
                    recorded += 1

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
        if e.get("topic_key") == topic and e.get("status") in {"active", "conflicted"}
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
    """Retrieve active synthesized skills matching ``query``."""
    return retrieve_memories(
        query,
        allowed_scopes={"research_public", "research_internal"},
        kinds={"skill"},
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
            existing = [
                e for e in _load_entries(memory_path)
                if e.get("topic_key") == topic and e.get("status") in {"active", "conflicted"}
            ]
            if existing and existing[-1].get("claim") == claim:
                continue
            try:
                record_memory(
                    kind="failure" if score < 7.0 else "fact",
                    topic_key=topic,
                    claim=claim,
                    provenance="docs/scorecard.json",
                    confidence=0.95,
                    scope="research_internal",
                    supersedes=existing[-1]["memory_id"] if existing else None,
                    memory_path=memory_path,
                )
                recorded += 1
            except GroundedMemoryError:
                continue

    runs_dir = repo_root / "src" / "solaceo_autonomous" / "runs"
    if runs_dir.is_dir():
        try:
            from . import research_history

            runs = research_history.verified_completed_runs()
        except Exception:
            runs = []
        best_by_ds: dict[str, tuple[float, str]] = {}
        for run in runs:
            metrics_map = run.get("development_metrics") or {}
            accs = [
                float(m["accuracy"])
                for m in metrics_map.values()
                if isinstance(m, dict) and isinstance(m.get("accuracy"), (int, float))
            ]
            if not accs:
                continue
            top_acc = max(accs)
            for ds in run.get("dataset_ids", []):
                prev = best_by_ds.get(ds)
                if prev is not None and top_acc < prev[0] - 0.02:
                    slug = re.sub(r"[^a-z0-9._-]+", "-", str(ds).lower()).strip("-")
                    topic = f"downstream/regression-{slug}"
                    claim = (
                        f"Development accuracy regressed on {ds}: latest={top_acc:.4f} vs best={prev[0]:.4f} "
                        f"(run={run.get('run_id')})."
                    )
                    existing = [
                        e for e in _load_entries(memory_path)
                        if e.get("topic_key") == topic and e.get("status") in {"active", "conflicted"}
                    ]
                    if existing and existing[-1].get("claim") == claim:
                        continue
                    try:
                        record_memory(
                            kind="failure",
                            topic_key=topic,
                            claim=claim,
                            provenance=f"research_history:{run.get('run_id')}",
                            confidence=0.95,
                            scope="research_internal",
                            supersedes=existing[-1]["memory_id"] if existing else None,
                            memory_path=memory_path,
                        )
                        recorded += 1
                    except GroundedMemoryError:
                        continue
                if prev is None or top_acc > prev[0]:
                    best_by_ds[ds] = (top_acc, str(run.get("run_id", "")))
    return {"newly_recorded": recorded, "memory_path": str(memory_path)}


def distill_and_prune_skills(
    dev_report: dict[str, Any],
    *,
    baseline_report: dict[str, Any] | None = None,
    memory_path: Path = DEFAULT_MEMORY_PATH,
) -> dict[str, Any]:
    """Distill dev-only failure patterns into skills and supersede regression-inducing skills."""
    if dev_report.get("split") == "held_back":
        raise GroundedMemoryError("Cannot distill or prune skills from held_back splits.")

    distilled: list[str] = []
    pruned: list[str] = []
    suite_id = str(dev_report.get("suite_id", "dev-suite"))
    taxonomy = dev_report.get("failure_taxonomy") if isinstance(dev_report.get("failure_taxonomy"), dict) else {}

    if "constraint_violation" in taxonomy:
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

    if baseline_report is not None and baseline_report.get("split") != "held_back":
        base_rate = float(baseline_report.get("overall", {}).get("rate", 0.0))
        cand_rate = float(dev_report.get("overall", {}).get("rate", 0.0))
        base_brier = float(baseline_report.get("calibration", {}).get("brier_score", 0.0))
        cand_brier = float(dev_report.get("calibration", {}).get("brier_score", 0.0))
        base_calls = float(baseline_report.get("overall", {}).get("mean_tool_calls", 0.0))
        cand_calls = float(dev_report.get("overall", {}).get("mean_tool_calls", 0.0))
        if cand_rate <= base_rate and cand_brier > base_brier + 0.01 and cand_calls > base_calls:
            entries = _load_entries(memory_path)
            by_dim = dev_report.get("by_dimension") if isinstance(dev_report.get("by_dimension"), dict) else {}
            changed = False
            for entry in entries:
                if entry.get("kind") != "skill" or entry.get("status") != "active":
                    continue
                topic = str(entry.get("topic_key", ""))
                # Prune skills for dimensions that stayed under 1.0 when overall calibration regressed.
                weak_dims = [dim for dim, stats in by_dim.items() if isinstance(stats, dict) and float(stats.get("rate", 1.0)) < 1.0]
                if not weak_dims or any(topic.startswith(f"skill/{dim}") for dim in weak_dims):
                    continue
                entry["status"] = "superseded"
                entry["superseded_by"] = f"pruned:{suite_id}"
                pruned.append(topic)
                changed = True
            if changed:
                _write_entries(memory_path, entries)

    return {"distilled": distilled, "pruned": pruned, "memory_path": str(memory_path)}

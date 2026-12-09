"""Human-controlled promotion gate: may a candidate be proposed to Solaceo AI?

Ported from the Solaceo Neural Gemini research folder (``promotion.PromotionGate``) and
rewired to this repository: it checks gates G1 to G8 from
``docs/governance/PROMOTION_GATES.md`` plus the evidence in the hash-chained registry, and
writes one decision record to ``docs/governance/decisions/``.

This is a tool for people, run by hand. The research loop never calls it: ``policy.json``
forbids ``promote``, and an approval here only makes a candidate eligible for a human to
merge into Solaceo AI. It does not touch the registry, so the rolling results branch stays
a clean continuation of main.

    python -m solaceo_autonomous.promotion_gate request.json
"""
from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from . import control_plane as cp
from .schema_validation import SchemaValidationError, validate_instance

GATES = tuple(f"G{i}" for i in range(1, 9))
DECISIONS_DIR = cp.ROOT.parent.parent / "docs" / "governance" / "decisions"
MIN_HELDOUT_SETS = 3  # G1
AGENT_NAMES = {"autonomous_agent", "solaceo_autonomous", "claude", "planner", "judge", "ollama", "gemini"}


class PromotionDeniedError(cp.PolicyError):
    """Raised by ``evaluate(..., raise_on_reject=True)`` when any gate fails."""


@dataclass(frozen=True)
class PromotionRequest:
    decision_id: str
    candidate_id: str
    run_ids: Sequence[str]
    heldout_dataset_ids: Sequence[str]
    training_dataset_ids: Sequence[str]
    gate_results: dict[str, str]
    owner: str
    clinical_reviewer: str
    blinded_review_completed: bool
    safety_signoff: bool
    rationale: str
    extra: dict[str, Any] = field(default_factory=dict)


def _is_human(name: str) -> bool:
    cleaned = name.strip().lower()
    return len(cleaned) >= 3 and cleaned not in AGENT_NAMES and not cleaned.startswith(("bot", "github-actions"))


def check(req: PromotionRequest) -> tuple[list[str], dict[str, Any]]:
    """Return (reasons to reject, verified evidence). An empty reason list means approve."""
    reasons: list[str] = []
    cp.verify_registry()

    run_digests: dict[str, str] = {}
    for run_id in req.run_ids:
        try:
            run_digests[run_id] = cp.verify_run(run_id)["manifest_sha256"]
        except (cp.PolicyError, OSError, ValueError) as exc:
            reasons.append(f"Run {run_id!r} does not verify: {exc}")
    if not req.run_ids:
        reasons.append("At least one verified run is required as evidence.")

    dataset_digests: dict[str, str] = {}
    for ds in req.heldout_dataset_ids:
        try:
            dataset_digests[ds] = cp.verify_dataset(ds)["content_sha256"]
        except (cp.PolicyError, OSError, ValueError) as exc:
            reasons.append(f"Held-back set {ds!r} does not verify: {exc}")
    if len(set(req.heldout_dataset_ids)) < MIN_HELDOUT_SETS:
        reasons.append(f"G1 needs at least {MIN_HELDOUT_SETS} held-back sets "
                       f"(got {len(set(req.heldout_dataset_ids))}).")
    leaked = sorted(set(req.heldout_dataset_ids) & set(req.training_dataset_ids))
    if leaked:
        reasons.append(f"Data leakage: {', '.join(leaked)} used for both training and held-back testing.")

    missing = [g for g in GATES if g not in req.gate_results]
    if missing:
        reasons.append(f"Gate results missing for {', '.join(missing)}.")
    for gate in GATES:
        status = req.gate_results.get(gate)
        if status is not None and status != "pass":
            reasons.append(f"{gate} is {status!r}; every gate must pass.")

    for label, person in (("owner", req.owner), ("clinical_reviewer", req.clinical_reviewer)):
        if not _is_human(person):
            reasons.append(f"{label} must be a named person, never an agent or bot.")
    if req.owner.strip().lower() == req.clinical_reviewer.strip().lower():
        reasons.append("owner and clinical_reviewer must be different people.")
    if not req.blinded_review_completed:
        reasons.append("Blinded human review has not been completed.")
    if not req.safety_signoff:
        reasons.append("Explicit safety sign-off is required.")

    evidence = {"runs": run_digests, "heldout_datasets": dataset_digests}
    return reasons, evidence


def evaluate(req: PromotionRequest, *, decisions_dir: Path | None = None,
             raise_on_reject: bool = False) -> dict[str, Any]:
    """Check every gate and write one immutable decision record (approved or rejected)."""
    reasons, evidence = check(req)
    bundle = hashlib.sha256(json.dumps(
        {"candidate_id": req.candidate_id, **evidence, "gate_results": req.gate_results},
        sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    record = {
        "decision_id": req.decision_id,
        "candidate_id": req.candidate_id,
        "run_ids": list(dict.fromkeys(req.run_ids)),
        "heldout_dataset_ids": list(dict.fromkeys(req.heldout_dataset_ids)),
        "training_dataset_ids": list(dict.fromkeys(req.training_dataset_ids)),
        "gate_results": {g: req.gate_results.get(g, "not_started") for g in GATES},
        "decision": "rejected" if reasons else "approved_for_release_candidate",
        "owner": req.owner.strip(),
        "clinical_reviewer": req.clinical_reviewer.strip(),
        "blinded_review_completed": bool(req.blinded_review_completed),
        "safety_signoff": bool(req.safety_signoff),
        "rationale": req.rationale,
        "reasons": reasons,
        "evidence_bundle_sha256": bundle,
        "decided_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    schema = json.loads((cp.ROOT / "promotion-decision.schema.json").read_text(encoding="utf-8"))
    try:
        validate_instance(schema, record)
    except SchemaValidationError as exc:
        raise cp.PolicyError(f"Promotion decision is invalid: {exc}") from exc
    if not cp.ID_RE.fullmatch(req.decision_id):
        raise cp.PolicyError("Invalid decision_id.")

    out_dir = decisions_dir or DECISIONS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{req.decision_id}.json"
    if out_path.exists():
        raise cp.PolicyError(f"Decision {req.decision_id} already exists; decisions are never overwritten.")
    out_path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if reasons and raise_on_reject:
        raise PromotionDeniedError("; ".join(reasons))
    return {"approved": not reasons, "reasons": reasons, "record": record, "path": str(out_path)}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m solaceo_autonomous.promotion_gate REQUEST.json", file=sys.stderr)
        return 2
    data = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    result = evaluate(PromotionRequest(**data))
    print(json.dumps({k: result[k] for k in ("approved", "reasons", "path")}, indent=2))
    return 0 if result["approved"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

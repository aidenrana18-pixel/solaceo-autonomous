"""Review one fixed reasoning checklist against paired visible development reports.

Each --comparison takes BASE_FILE BASE_KEY CANDIDATE_FILE CANDIDATE_KEY.
Reports are integrity checked locally. These comparisons cannot establish that
the checklist caused the gain. Only an explicit --activate writes to memory.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from . import general_benchmark as gb
from . import grounded_memory as gm
from . import run_provenance


SKILL_NAME = "reasoning-evidence-reconciliation"
CHECKLIST = (
    "Inspect relevant records before deciding. Compare authority and dates, apply corrections, "
    "and cite the records supporting each claim and excluding alternatives. Keep unknowns "
    "separate from claims. Ask for a missing preference or abstain on unresolved conflict."
)
Report = dict[str, Any]


def _digest(value: object) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _evidence_tasks(metadata: dict[str, str]) -> set[str]:
    """Require improvement on the target protocol, even in mixed suites."""
    entry = next(row for row in gb.load_manifest()["suites"] if row["suite_id"] == metadata["suite_id"])
    path = gb.REPO_ROOT / entry["path"]
    if entry["split"] != "development" or not path.resolve().is_relative_to(gb.BENCHMARK_DIR.resolve()):
        raise ValueError("Unsafe development suite")
    suite, raw, _ = gb.load_suite(path)
    if hashlib.sha256(raw).hexdigest() != metadata["suite_sha256"]:
        raise ValueError("Suite changed during review")
    return {task["task_id"] for task in suite["tasks"]
            if task["world_type"] in {"ambiguous_spec", "evidence_synthesis"}}


def _episodes(report: Report) -> dict[str, Report]:
    episodes = {ep["task_id"]: ep for ep in report["episodes"]}
    for field in ("constraint_violations", "invalid_calls"):
        counts = [ep[field] for ep in episodes.values()]
        total = report["overall"][field]
        if any(type(n) is not int or n < 0 for n in [total, *counts]) or total != sum(counts):
            raise ValueError("Inconsistent task counters")
    return episodes


def review_evidence_skill(
    comparisons: list[tuple[Report, Report]], *, activate: bool = False,
    require_signature: bool = False, memory_path: Path = gm.DEFAULT_MEMORY_PATH,
) -> Report:
    """Require repeated, regression-free gains for one ordered agent pair."""
    evidence: list[Report] = []
    suites: set[str] = set()
    tasks: set[str] = set()
    agents = None

    def result(decision: str, reason: str, memory_id: str | None = None) -> Report:
        return {"decision": decision, "reason": reason, "skill_name": SKILL_NAME,
                "checklist": CHECKLIST, "evidence": evidence, "memory_id": memory_id}

    if not isinstance(comparisons, (tuple, list)) or len(comparisons) < 2:
        return result("ineligible", "Provide at least two development suite comparisons.")
    try:
        for baseline, candidate in comparisons:
            base = gm._validate_development_report(
                baseline, role="baseline", require_comparison_metrics=True,
                require_signature=require_signature,
            )
            meta = gm._validate_development_report(
                candidate, role="candidate", require_comparison_metrics=True,
                require_signature=require_signature,
            )
            if base != meta:
                return result("ineligible", "The paired suite and evaluator must match.")
            pair = (baseline["agent_id"].strip(), candidate["agent_id"].strip())
            if pair[0] == pair[1] or (agents is not None and pair != agents):
                return result("ineligible", "Use the same two distinct agents in the same order throughout.")
            agents = pair
            before, after = _episodes(baseline), _episodes(candidate)
            if meta["suite_id"] in suites or tasks.intersection(after):
                return result("ineligible", "Use distinct suites with disjoint task IDs.")
            suites.add(meta["suite_id"])
            tasks.update(after)
            evidence.append({
                **meta, "baseline_sha256": _digest(baseline), "candidate_sha256": _digest(candidate),
                "baseline_wins": baseline["overall"]["k"], "candidate_wins": candidate["overall"]["k"],
                "tasks": len(after),
            })
            target = _evidence_tasks(meta)
            gains = set()
            for task_id, episode in after.items():
                prior = before[task_id]
                if episode.get("confidence") is None or prior.get("confidence") is None:
                    return result("ineligible", "Both agents must report confidence on all tasks.")
                if episode["constraint_violations"] or {"scope_leak", "fabricated_provenance",
                                                       "constraint_violation"}.intersection(episode["failure_tags"]):
                    return result("ineligible", "A candidate violated scope, provenance or task constraints.")
                if episode["invalid_calls"] > prior["invalid_calls"]:
                    return result("ineligible", "Invalid calls increased on a task.")
                if prior["success"] and not episode["success"]:
                    return result("ineligible", "The candidate lost a previously successful task.")
                if episode["success"] and not prior["success"]:
                    gains.add(task_id)
            if not gains.intersection(target):
                return result("ineligible", "Each suite must show a new success on an evidence decision.")
            if any(candidate["calibration"][key] > baseline["calibration"][key]
                   for key in ("brier_score", "abs_calibration_gap")):
                return result("ineligible", "The Brier score or absolute calibration gap worsened.")
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError, StopIteration, RecursionError):
        return result("ineligible", "Report integrity, visible development scope or task counters could not be verified.")

    reason = "Evidence decisions improved on each suite without task or calibration regressions."
    if activate is not True:
        return result("eligible", reason)
    # Keep all free-form report text, including model identifiers, out of memory.
    digest = _digest(sorted(evidence, key=lambda row: row["suite_id"]))
    current = [entry for entry in gm._load_entries(memory_path)
               if entry.get("scope") == "research_public"
               and entry.get("topic_key") == f"skill/{SKILL_NAME}"
               and entry.get("status") in {"active", "conflicted"}]
    if current:
        if (len(current) == 1 and current[0].get("kind") == "skill"
                and current[0]["status"] == "active" and current[0].get("expires_utc") is None
                and current[0].get("claim") == f"Skill {SKILL_NAME}: {CHECKLIST}"
                and str(current[0].get("provenance")).startswith("skill-review:sha256:")):
            return result("activated", "The reviewed checklist is already active.", current[0]["memory_id"])
        return result("ineligible", "An existing memory conflicts with the proposed checklist.")
    entry = gm.synthesize_skill(skill_name=SKILL_NAME, checklist=CHECKLIST,
                                provenance=f"skill-review:sha256:{digest}", memory_path=memory_path)
    if entry["status"] != "active" or entry.get("kind") != "skill":
        return result("ineligible", "Resolve conflicting memory entries before activating this checklist.")
    return result("activated", reason, entry["memory_id"])


def _read_report(filename: str, key: str) -> Report:
    path = Path(filename)
    if (path.suffix != ".json" or path.is_symlink() or not path.is_file()
            or path.stat().st_size > 8 * 1024 * 1024
            or any(marker in path.name.lower() for marker in ("held_back", "held-back", "holdout", "validation"))):
        raise ValueError("Invalid report path")
    data = json.loads(path.read_bytes())
    if isinstance(data, dict) and run_provenance.verify_payload(data) == "invalid":
        raise ValueError("Invalid bundle provenance signature")
    return data["reports"][key]


def main(argv: list[str] | None = None, *, memory_path: Path = gm.DEFAULT_MEMORY_PATH) -> int:
    parser = argparse.ArgumentParser(description="Review the fixed evidence checklist on paired development reports.")
    parser.add_argument("--comparison", nargs=4, action="append", required=True,
                        metavar=("BASE_FILE", "BASE_KEY", "CANDIDATE_FILE", "CANDIDATE_KEY"))
    parser.add_argument("--activate", action="store_true", help="Store the checklist if eligible")
    parser.add_argument("--require-signed", action="store_true",
                        help="Require valid provenance_signature on compared reports")
    args = parser.parse_args(argv)
    try:
        comparisons = [(_read_report(a, key_a), _read_report(b, key_b))
                       for a, key_a, b, key_b in args.comparison]
        review = review_evidence_skill(
            comparisons,
            activate=args.activate,
            require_signature=args.require_signed,
            memory_path=memory_path,
        )
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        parser.error("Unable to read the selected report or update research memory safely.")
    print(json.dumps(review, sort_keys=True, indent=2, allow_nan=False))
    return 2 if review["decision"] == "ineligible" else 0


if __name__ == "__main__":
    raise SystemExit(main())

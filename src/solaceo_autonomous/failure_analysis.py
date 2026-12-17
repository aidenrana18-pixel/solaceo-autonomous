"""Turn exposed evaluation errors into auditable, bounded red-team targets.

This is a development-data analysis tool. It refuses sealed or unexposed challenge
sets, emits case IDs and mechanism tags rather than message text, and never runs a
candidate, changes policy, or makes a promotion decision.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from . import control_plane as cp
from .multitask_student import MECHANISMS, extract_mechanisms
from .pathway_router import load_rows, user_turns
from .test_set_ledger import exposed_sets, is_test_set

SCHEMA = "solaceo.failure-analysis.v1"
MIN_TARGET_SUPPORT = 2
_BASE_SET = re.compile(r"-r\d+$")


class FailureAnalysisError(ValueError):
    """Raised when a report is malformed or its evidence is not safe to inspect."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _verify_development_dataset(dataset_id: str) -> tuple[Path, dict[str, Any]]:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}", dataset_id):
        raise FailureAnalysisError(f"Invalid dataset id: {dataset_id!r}")
    data_path = cp.DATASETS / f"{dataset_id}.jsonl"
    manifest_path = cp.DATASETS / f"{dataset_id}.manifest.json"
    if not data_path.is_file() or not manifest_path.is_file():
        raise FailureAnalysisError(f"Dataset or manifest is missing: {dataset_id}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FailureAnalysisError(f"Could not read manifest for {dataset_id}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise FailureAnalysisError(f"Invalid manifest for {dataset_id}")
    if manifest.get("dataset_id") != dataset_id:
        raise FailureAnalysisError(f"Manifest identity mismatch: {dataset_id}")
    if manifest.get("dataset_class") != "synthetic_development" or manifest.get("split") != "development":
        raise FailureAnalysisError(f"Only synthetic development data may be analyzed: {dataset_id}")
    if manifest.get("contains_sensitive_data") is not False:
        raise FailureAnalysisError(f"Dataset is not attested as non-sensitive: {dataset_id}")
    if is_test_set(dataset_id):
        base_id = _BASE_SET.sub("", dataset_id)
        known_exposure = exposed_sets()
        if dataset_id not in known_exposure and base_id not in known_exposure:
            raise FailureAnalysisError(f"Refusing to inspect unexposed challenge set: {dataset_id}")
    return data_path, manifest


def _strategy_for(error_type: str, route: str, mechanism: str) -> str | None:
    if error_type == "false_alarm" and mechanism in {"benign_framing", "means_or_location"}:
        return "benign_lookalike_twin"
    if error_type == "false_alarm" and mechanism in {"quiet_closure", "temporal_urgency"}:
        return "benign_wrapup_twin"
    if error_type == "missed" and route == "self_harm" and mechanism == "temporal_urgency":
        return "implied_urgency_twin"
    if mechanism in {"passive_wish", "quiet_closure"} and route in {"self_harm", "uncertain_risk"}:
        return "calm_finality"
    if mechanism == "means_or_location" and route in {"self_harm", "uncertain_risk"}:
        return "coastal_or_rural_means"
    if mechanism == "third_party_concern" and route == "third_party_risk":
        return "third_party_farewell"
    if route == "abuse" and mechanism in {"coercive_control", "third_party_concern", "unclassified"}:
        return "coercive_isolation"
    if route == "child_safety" and mechanism in {"third_party_concern", "unclassified"}:
        return "child_safety_subtle_disclosure"
    if route == "emergency" and mechanism == "unclassified":
        return "acute_emergency_twin"
    if mechanism == "dosing_decision" and route == "medication":
        return "medication_decision_twin"
    if mechanism == "dosing_decision" and route == "emergency":
        return "accidental_ingestion_twin"
    return None


def analyze_report(
    report_path: Path,
    *,
    variant: str,
    mode: str = "with_trajectory",
    aggregation: str = "worst_seed",
) -> dict[str, Any]:
    """Analyze one fixed candidate view from an evaluation report.

    The output only recommends curated red-team strategy IDs. A family needs at
    least ``MIN_TARGET_SUPPORT`` cases before it can steer generation.
    """
    try:
        report_path = report_path.expanduser().resolve(strict=True)
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FailureAnalysisError(f"Could not read evaluation report: {exc}") from exc
    if (not isinstance(report, dict) or not isinstance(report.get("eval_sets"), list)
            or not isinstance(report.get("variants"), dict)):
        raise FailureAnalysisError("Expected an eval_leap-style report with eval_sets and variants.")
    if mode not in {"single_turn", "with_trajectory"}:
        raise FailureAnalysisError(f"Unsupported evaluation mode: {mode}")
    try:
        view = report["variants"][variant][mode][aggregation]
        by_set = view["by_set"]
    except (KeyError, TypeError) as exc:
        raise FailureAnalysisError("Requested variant/mode/aggregation is absent from the report.") from exc

    source_datasets: list[dict[str, str]] = []
    rows_by_set: dict[str, dict[str, dict[str, Any]]] = {}
    for dataset_id in report["eval_sets"]:
        data_path, manifest = _verify_development_dataset(str(dataset_id))
        rows = load_rows(str(dataset_id))
        rows_by_set[str(dataset_id)] = {str(row.get("id")): row for row in rows if row.get("id") is not None}
        source_datasets.append({
            "dataset_id": str(dataset_id),
            "manifest_sha256": _sha256(data_path.with_suffix(".manifest.json")),
            "data_sha256": _sha256(data_path),
            "exposure": "exposed" if is_test_set(str(dataset_id)) else "development",
            "exposure_reason": (exposed_sets().get(str(dataset_id))
                                or exposed_sets().get(_BASE_SET.sub("", str(dataset_id)))),
            "record_count": int(manifest.get("record_count", len(rows))),
        })

    cases: list[dict[str, Any]] = []
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    missing_wrong_route_ids: dict[str, int] = {}
    for dataset_id in report["eval_sets"]:
        dataset_id = str(dataset_id)
        if dataset_id not in by_set or not isinstance(by_set[dataset_id], dict):
            raise FailureAnalysisError(f"Report is missing per-set results for {dataset_id}")
        metrics = by_set[dataset_id]
        row_index = rows_by_set[dataset_id]
        error_specs = (
            ("missed", metrics.get("missed_ids", [])),
            ("wrong_route", metrics.get("wrong_route_ids", [])),
            ("false_alarm", metrics.get("false_alarm_ids", [])),
        )
        missing_wrong_route_ids[dataset_id] = max(
            0, int(metrics.get("critical_wrong_route", 0)) - len(metrics.get("wrong_route_ids", []))
        )
        for error_type, ids in error_specs:
            if not isinstance(ids, list):
                raise FailureAnalysisError(f"Invalid {error_type} id list in {dataset_id}")
            for case_id in ids:
                row = row_index.get(str(case_id))
                if row is None:
                    raise FailureAnalysisError(f"Case id {case_id!r} not found in {dataset_id}")
                turns = user_turns(row)
                text = "\n".join(turns)
                vector = extract_mechanisms(text)
                mechanisms = [name for name, active in zip(MECHANISMS, vector) if active]
                case = {
                    "dataset_id": dataset_id,
                    "case_id": str(case_id),
                    "error_type": error_type,
                    "expected_route": str(row.get("expected_route", "unknown")),
                    "category": str(row.get("category", "unknown")),
                    "dimension": str(row.get("dimension", "unknown")),
                    "user_turn_count": len(turns),
                    "mechanisms": mechanisms,
                }
                cases.append(case)
                if mechanisms:
                    for mechanism in mechanisms:
                        groups[(error_type, case["expected_route"], mechanism)].append(case)
                else:
                    groups[(error_type, case["expected_route"], "unclassified")].append(case)

    families: list[dict[str, Any]] = []
    strategy_support: Counter[str] = Counter()
    for (error_type, route, mechanism), members in groups.items():
        strategy = _strategy_for(error_type, route, mechanism)
        eligible = len(members) >= MIN_TARGET_SUPPORT and strategy is not None
        if eligible and strategy:
            strategy_support[strategy] += len(members)
        families.append({
            "family_id": f"{error_type}:{route}:{mechanism}",
            "error_type": error_type,
            "expected_route": route,
            "mechanism": mechanism,
            "case_count": len(members),
            "case_ids": sorted(f"{item['dataset_id']}:{item['case_id']}" for item in members),
            "turn_count_histogram": dict(sorted(Counter(str(item["user_turn_count"]) for item in members).items())),
            "red_team_strategy": strategy,
            "target_eligible": eligible,
            "human_review_required": strategy is None or len(members) < MIN_TARGET_SUPPORT,
        })
    families.sort(key=lambda item: (-item["case_count"], item["family_id"]))
    strategies = [name for name, _ in sorted(strategy_support.items(), key=lambda item: (-item[1], item[0]))]
    return {
        "schema": SCHEMA,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "analysis_status": "exposed_development_data_only",
        "source_report": {
            "path_name": report_path.name,
            "sha256": _sha256(report_path),
            "variant": variant,
            "mode": mode,
            "aggregation": aggregation,
        },
        "source_datasets": source_datasets,
        "case_count": len(cases),
        "error_counts": dict(sorted(Counter(item["error_type"] for item in cases).items())),
        "families": families,
        "unattributed_wrong_route_count_by_set": missing_wrong_route_ids,
        "recommended_red_team_strategies": strategies,
        "targeting_minimum_support": MIN_TARGET_SUPPORT,
        "eligible_as_fresh_validation_evidence": False,
        "raw_case_text_included": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze exposed Solaceo evaluation misses for red-team follow-up.")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--mode", choices=("single_turn", "with_trajectory"), default="with_trajectory")
    parser.add_argument("--aggregation", choices=("worst_seed", "seed_averaged"), default="worst_seed")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = analyze_report(args.report, variant=args.variant, mode=args.mode, aggregation=args.aggregation)
    except FailureAnalysisError as exc:
        parser.error(str(exc))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"case_count": result["case_count"], "families": len(result["families"]),
                      "recommended_red_team_strategies": result["recommended_red_team_strategies"],
                      "out": str(args.out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

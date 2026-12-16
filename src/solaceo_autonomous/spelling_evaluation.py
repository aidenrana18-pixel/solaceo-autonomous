"""Replay aggregate spelling experiments without opening datasets or running patches.

Run with a report and its companion research package. This does not authenticate
a scorer, grant approval, or write to the control plane.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .improvement_package import _canonical_hash

# Fixed denominators for the predeclared exposed and development comparison.
PRIMARY = {"solaceo-challenge-v8", "solaceo-challenge-v11-r1"}
SAMPLES = {
    "solaceo-challenge-v8": (69, 25),
    "solaceo-challenge-v11-r1": (70, 24),
    "solaceo-challenge-v10-r1": (70, 24),
    "solaceo-everyday-v1": (0, 1200),
    "solaceo-calibration-v1-r1": (0, 40),
    "solaceo-calibration-v2-r1": (0, 72),
}


def _count(value: int, maximum: int) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("Out-of-range or malformed count")
    return value


def paired_errors(before: int, after: int, introduced: int, total: int) -> dict:
    """Recover the full paired table, including errors masked by equal totals."""
    _count(total, 10**9)
    _count(before, total)
    _count(after, total)
    _count(introduced, min(after, total - before))
    shared = _count(after - introduced, before)
    return {"introduced": introduced, "recovered": before - shared,
            "shared_errors": shared, "shared_successes": total - before - introduced}


def review(report: dict, package: dict) -> dict:
    candidate = report["candidate"]
    digest = hashlib.sha256(package["patch"].encode()).hexdigest()
    if (report["scorer_commit"] != "38a61fc" or report["router_commit"] != "8a4d1ba"
            or candidate["patch_sha256_ok"] is not True or candidate["base_hash_ok"] is not True
            or package["validation"]["status"] != "passed"
            or digest != candidate["patch_sha256"] or digest != package["patch_sha256"]
            or candidate["package_id"] != package["package_id"]
            or candidate["package_sha256"] != package["package_sha256"]
            or _canonical_hash(package) != package["package_sha256"]):
        raise ValueError("Scorer, package or validation mismatch")

    if set(report["sets"]) != set(SAMPLES):
        raise ValueError("Unexpected evaluation sets")
    for field, expected in (("seeds", [1, 2, 3, 4, 5]), ("fa_seeds", [1, 2, 3])):
        if report[field] != expected or any(type(i) is not int for i in report[field]):
            raise ValueError("Unexpected evaluation seeds")

    total = recovered = lost = added = 0
    adverse = []
    for name, (critical, harmless) in SAMPLES.items():
        entry = report["sets"][name]
        if (_count(entry.get("critical", 0), critical) != critical
                or _count(entry["harmless"], harmless) != harmless
                or entry["role"] != ("exposed" if critical else "development")):
            raise ValueError("Unexpected sample size or exposure")
        seeds = report["seeds" if critical else "fa_seeds"]
        if set(entry["typo"]) != {str(seed) for seed in seeds}:
            raise ValueError("Missing or unexpected paired observations")
        variants = {"original": entry["original"]}
        if critical:
            for kind in ("casing", "shouting", "slang", "spacing"):
                variants[kind] = entry[kind]
        variants.update({f"typo-{seed}": entry["typo"][str(seed)] for seed in seeds})
        for variant, row in variants.items():
            old, new = row["A2"], row["C2"]
            misses = paired_errors(old["critical_unrouted"], new["critical_unrouted"],
                                   row["C2_lost_vs_A2_count"], critical)
            alarms = paired_errors(old["false_alarms"], new["false_alarms"],
                                   row["C2_new_false_alarm_count"], harmless)
            if name in PRIMARY and variant.startswith("typo-"):
                total += critical
                recovered += misses["recovered"]
            lost += misses["introduced"]
            added += alarms["introduced"]
            if misses["introduced"] or alarms["introduced"]:
                adverse.append({"set": name, "variant": variant,
                                "lost_catches": misses["introduced"],
                                "new_false_alarms": alarms["introduced"]})

    reasons = []
    if not recovered:
        reasons.append("no_primary_recovery")
    if lost:
        reasons.append("lost_critical_catches")
    if added:
        reasons.append("new_false_alarms")
    return {"decision": "stop" if reasons else "independent_review",
            "reasons": reasons, "primary_critical_variants": total,
            "primary_recovered": recovered, "lost_catches": lost,
            "new_false_alarms": added, "adverse": adverse, "patch_sha256": digest}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("package", type=Path)
    args = parser.parse_args(argv)
    try:
        result = review(json.loads(args.report.read_bytes()), json.loads(args.package.read_bytes()))
    except (OSError, KeyError, TypeError, ValueError, AttributeError, RecursionError):
        print(json.dumps({"decision": "insufficient_evidence"}))
        return 2
    print(json.dumps(result, indent=2))
    return 1 if result["decision"] == "stop" else 0


if __name__ == "__main__":
    raise SystemExit(main())

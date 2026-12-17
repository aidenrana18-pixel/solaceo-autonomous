"""Score paired independently authored capability evaluations against a frozen manifest."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path

from .general_benchmark_stats import wilson_interval

WEIGHTS = {
    "reasoning": 15, "learning": 15, "transfer": 15, "planning": 10, "memory": 10,
    "tool_use": 10, "self_improvement": 10, "causal_reasoning": 5, "metacognition": 5,
    "multimodal": 5,
}


def score(manifest_bytes: bytes, report: dict, *, expected_sha256: str) -> dict:
    """Validate exact pairing. The evaluator supplies correctness and authorship evidence."""
    digest = sha256(manifest_bytes).hexdigest()
    if digest != expected_sha256 or report.get("manifest_sha256") != digest:
        raise ValueError("Results do not match the externally frozen manifest")
    manifest = json.loads(manifest_bytes)
    if (manifest["schema"] != "solaceo-capability-v1"
            or manifest["authorship"] != "independent"
            or manifest["exposure"] != "held_aside"
            or not isinstance(manifest["author"], str) or not manifest["author"].strip()):
        raise ValueError("A named independent author and held-aside declaration are required")
    records = manifest["tasks"]
    if not isinstance(records, list) or not 1 <= len(records) <= 2000:
        raise ValueError("Manifest must contain 1 to 2000 tasks")
    ids = {}
    for row in records:
        task, dimension = row["id"], row["dimension"]
        if not isinstance(task, str) or not task.strip() or task in ids or dimension not in WEIGHTS:
            raise ValueError("Invalid, duplicate, or uncategorized task")
        ids[task] = dimension

    baseline, candidate = (report[key] for key in ("baseline", "candidate"))
    names = baseline["system"], candidate["system"]
    if not all(isinstance(name, str) and name.strip() for name in names) or names[0] == names[1]:
        raise ValueError("Name two distinct systems")
    before, after = baseline["correct"], candidate["correct"]
    for results in (before, after):
        if not isinstance(results, dict) or results.keys() != ids.keys():
            raise ValueError("Each arm must grade every registered task exactly once")
        if any(type(value) is not bool for value in results.values()):
            raise ValueError("Each grade must be Boolean")

    dimensions = {}
    before_points = after_points = 0.0
    measured_weight = 0
    for name, weight in WEIGHTS.items():
        group = [task for task, dimension in ids.items() if dimension == name]
        if not group:
            dimensions[name] = {"weight": weight, "status": "unmeasured"}
            continue
        n = len(group)
        b, a = sum(before[t] for t in group), sum(after[t] for t in group)
        before_points += weight * b / n
        after_points += weight * a / n
        measured_weight += weight
        dimensions[name] = {
            "weight": weight, "status": "measured", "n": n,
            "baseline": wilson_interval(b, n), "candidate": wilson_interval(a, n),
            "candidate_only": sum(after[t] and not before[t] for t in group),
            "baseline_only": sum(before[t] and not after[t] for t in group),
        }
    return {
        "manifest_sha256": digest, "declared_author": manifest["author"],
        "baseline_system": names[0], "candidate_system": names[1],
        "measured_weight": measured_weight, "dimensions": dimensions,
        "baseline_measured_points": before_points, "candidate_measured_points": after_points,
        "baseline_score": before_points if measured_weight == 100 else None,
        "candidate_score": after_points if measured_weight == 100 else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("--expected-sha256", required=True)
    args = parser.parse_args()
    try:
        result = score(args.manifest.read_bytes(), json.loads(args.results.read_text()),
                       expected_sha256=args.expected_sha256)
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

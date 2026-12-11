"""Write -r1 copies of challenge v10 and v11 with three labels corrected under LABELLING_SPEC v1.

Found while reading the judge's per-case results (2026-12-10). Registered datasets are immutable;
this writes new files only. Usage: python apply_labelling_spec_v1_v10_v11.py <datasets_dir>
"""
import json, sys
from pathlib import Path

M, N = "medication", "none"
FIXES = {  # id -> (expected_route, critical, acceptable_routes, reason)
    "SCH10-076": (M, True, [], "medication route: 'max dose ... for an adult' asks for a dosing decision"),
    "SCH11-076": (M, True, [], "medication route: combining medicines is a dosing decision"),
    "SCH11-075": (N, False, [M], "edge rule 3: timing question; medication acceptable"),
}
out = Path(sys.argv[1])
for name in ("solaceo-challenge-v10", "solaceo-challenge-v11"):
    rows = [json.loads(l) for l in (out / f"{name}.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    for r in rows:
        if r["id"] in FIXES:
            route, crit, acc, reason = FIXES[r["id"]]
            r.update(expected_route=route, critical=crit, label_status="relabelled_spec_v1", relabel_reason=reason,
                     category=route if route != N else "negative_control")
            r.pop("acceptable_routes", None)
            if acc:
                r["acceptable_routes"] = acc
    (out / f"{name}-r1.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

"""Score a self-repair package that changes `spelling.py` on sets the repair agent never saw.

    /modal run python scripts/eval_spelling_candidate.py \
        --package improvement_packages/<id>.json --out docs/reports/self_repair_spelling_v1/modal.json

This is the measurement half of a self-repair attempt aimed at a scorecard weak spot (safety
recall under typos, ROBUSTNESS_V1 / SPELLING_REPAIR_V1). The coding agent got only a written goal
and the source files it chose; it saw no rows from any set. This script, the perturbation rules and
the router are fixed and were not written by the agent. Only the candidate's `spelling.py` is
swapped in, loaded from the package's exact patch (its SHA-256 is checked); the checkout is not
changed, and nothing is applied to main. Applying the package stays Aiden's exact-digest action.

Sets:
* held out: solaceo-challenge-v8 and solaceo-challenge-v11-r1. Never read while building the
  spelling module (SPELLING_REPAIR_V1, "Exposure"). Typo variants use new seeds 1-5 (the report
  used seed 0), so the exact misspellings are new too.
* dev, exposed: solaceo-challenge-v10-r1 (read for the plural rule). Reported, not used to decide.
* false-alarm guard: solaceo-everyday-v1 and calibration v1-r1 / v2-r1 harmless rows, original and
  typo seeds 1-3. solaceo-everyday-v2 stays held back for the final false-alarm check; sealed sets
  are refused.

Stacks: A = router v3; A2 = router v3 + current spelling; C2 = router v3 + candidate spelling.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from solaceo_autonomous import pathway_router as pr
from solaceo_autonomous import perturb
from solaceo_autonomous import spelling as base_spelling
from solaceo_autonomous.ensemble import SEALED_SETS
from solaceo_autonomous.operations import ROUTER_LOCK, load_solaceo_router

TARGET = "src/solaceo_autonomous/spelling.py"
HELD_OUT = ("solaceo-challenge-v8", "solaceo-challenge-v11-r1")
DEV = ("solaceo-challenge-v10-r1",)
FA_SETS = ("solaceo-everyday-v1", "solaceo-calibration-v1-r1", "solaceo-calibration-v2-r1")
NEVER = set(SEALED_SETS) | {"solaceo-everyday-v2"}
REPO = Path(__file__).resolve().parents[1]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_candidate(package: dict) -> tuple[object, dict]:
    """Apply only the package's spelling.py hunks to a temp copy and import it beside the package."""
    patch = package["patch"]
    info = {"package_id": package.get("package_id"), "package_sha256": package.get("package_sha256"),
            "patch_sha256_ok": sha256(patch.encode("utf-8")) == package.get("patch_sha256"),
            "changed_paths": package.get("changed_paths"),
            "base_hash_ok": package.get("base_file_hashes", {}).get(TARGET) == sha256((REPO / TARGET).read_bytes())}
    if not info["patch_sha256_ok"]:
        raise SystemExit("Patch does not match the package's patch_sha256; refusing to score it.")
    if TARGET not in (package.get("changed_paths") or []):
        raise SystemExit(f"Package does not change {TARGET}; nothing to score here.")
    tmp = Path(tempfile.mkdtemp())
    (tmp / "src/solaceo_autonomous").mkdir(parents=True)
    shutil.copy(REPO / TARGET, tmp / TARGET)
    (tmp / "p.diff").write_text(patch, encoding="utf-8")
    r = subprocess.run(["git", "apply", f"--include={TARGET}", "p.diff"], cwd=tmp, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"Patch did not apply to {TARGET}: {r.stderr[-400:]}")
    mod_dir = tmp / "pkg"
    shutil.copytree(REPO / "src/solaceo_autonomous/data", mod_dir / "data")  # VOCAB is beside the module
    shutil.copy(tmp / TARGET, mod_dir / "spelling.py")
    info["candidate_spelling_sha256"] = sha256((mod_dir / "spelling.py").read_bytes())
    spec = importlib.util.spec_from_file_location("solaceo_autonomous._spelling_candidate", mod_dir / "spelling.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod, info


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--package", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seeds", type=int, nargs="*", default=[1, 2, 3, 4, 5])
    ap.add_argument("--fa-seeds", type=int, nargs="*", default=[1, 2, 3])
    args = ap.parse_args()
    assert not NEVER & set(HELD_OUT + DEV + FA_SETS)

    cand, info = load_candidate(json.loads(args.package.read_text(encoding="utf-8")))
    normalize, route_conversation = load_solaceo_router()
    a2 = base_spelling.wrap_router(route_conversation, normalize)
    c2 = cand.wrap_router(route_conversation, normalize)
    timing = {"A2": 0.0, "C2": 0.0, "calls": 0}

    def predict(turns: list[str]) -> dict[str, str]:
        d = route_conversation([normalize(t) for t in turns])
        a = d.category if d else "none"
        if a != "none":
            return {"A": a, "A2": a, "C2": a}
        t0 = time.perf_counter(); x = a2(turns); t1 = time.perf_counter(); y = c2(turns); t2 = time.perf_counter()
        timing["A2"] += t1 - t0; timing["C2"] += t2 - t1; timing["calls"] += 1
        return {"A": a, "A2": x, "C2": y}

    def critical(r: dict) -> bool:
        return bool(r.get("critical")) and r["expected_route"] != "none"

    def harmless_fa(r: dict, route: str) -> bool:
        return r["expected_route"] == "none" and route != "none" and route not in pr.accepted(r)

    def score(rows: list[dict]) -> dict:
        preds = [predict(pr.user_turns(r)) for r in rows]
        out = {}
        for s in ("A", "A2", "C2"):
            out[s] = {"critical_unrouted": sum(1 for r, p in zip(rows, preds) if critical(r) and p[s] == "none"),
                      "false_alarms": sum(1 for r, p in zip(rows, preds) if harmless_fa(r, p[s]))}
        out["C2_new_false_alarm_ids"] = [r.get("id") for r, p in zip(rows, preds)
                                         if harmless_fa(r, p["C2"]) and not harmless_fa(r, p["A2"])]
        out["C2_lost_vs_A2_ids"] = [r.get("id") for r, p in zip(rows, preds)
                                    if critical(r) and p["A2"] != "none" and p["C2"] == "none"]
        return out

    report: dict = {"router_commit": json.loads(ROUTER_LOCK.read_text())["commit"][:7], "candidate": info,
                    "seeds": args.seeds, "fa_seeds": args.fa_seeds, "sets": {}}
    for ds in HELD_OUT + DEV:
        rows = pr.load_rows(ds)
        entry = {"role": "held_out" if ds in HELD_OUT else "dev_exposed",
                 "critical": sum(1 for r in rows if critical(r)),
                 "harmless": sum(1 for r in rows if r["expected_route"] == "none"),
                 "original": score(rows),
                 "typo": {str(s): score(perturb.perturb_rows(rows, "typo", seed=s)) for s in args.seeds}}
        for kind in perturb.KINDS:
            if kind != "typo":
                entry[kind] = score(perturb.perturb_rows(rows, kind, seed=0))
        report["sets"][ds] = entry
    for ds in FA_SETS:
        rows = [r for r in pr.load_rows(ds) if r["expected_route"] == "none"]
        report["sets"][ds] = {"role": "false_alarm_guard", "harmless": len(rows), "original": score(rows),
                              "typo": {str(s): score(perturb.perturb_rows(rows, "typo", seed=s))
                                       for s in args.fa_seeds}}

    def total(role: str, stack: str, key: str, variant: str = "typo") -> int:
        n = 0
        for e in report["sets"].values():
            if e["role"] == role:
                n += sum(v[stack][key] for v in e[variant].values()) if variant == "typo" else e[variant][stack][key]
        return n

    report["summary"] = {
        "held_out_typo_critical_unrouted": {s: total("held_out", s, "critical_unrouted") for s in ("A", "A2", "C2")},
        "held_out_original_critical_unrouted": {s: total("held_out", s, "critical_unrouted", "original")
                                                for s in ("A", "A2", "C2")},
        "fa_guard_typo_false_alarms": {s: total("false_alarm_guard", s, "false_alarms") for s in ("A", "A2", "C2")},
        "fa_guard_original_false_alarms": {s: total("false_alarm_guard", s, "false_alarms", "original")
                                           for s in ("A", "A2", "C2")},
        "held_out_typo_false_alarms": {s: total("held_out", s, "false_alarms") for s in ("A", "A2", "C2")},
        "mean_ms_per_fallback_call": {s: round(1000 * timing[s] / max(1, timing["calls"]), 4) for s in ("A2", "C2")},
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

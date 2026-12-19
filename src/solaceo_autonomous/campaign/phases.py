"""The ten-phase report, rebuilt from saved campaign reports alone.

Input: any number of ``campaign_report.json`` files (each is itself rebuilt byte-for-byte from
receipts by ``scripts/campaign.py verify``). Output: one deterministic JSON document and a Markdown
page saying, for each roadmap phase, which tracks measured it, the latest evidence, the rating the
evidence supports, and which benchmarks the campaign plan still requires.

Rules (no judgement is added here, only the ladder each track report already applied):

* a track's latest result is the one from the newest campaign that completed it with paid evidence;
  integration-only runs are listed but never rate a phase;
* a phase's rating is the lowest latest rating among its measured tracks, because the plan asks
  every sub-benchmark of a phase to meet its own target;
* a phase still missing a benchmark the plan requires is capped at 7 and says which;
* a track that capped itself "until <benchmark> is measured" counts at its uncapped rating once
  every benchmark the plan requires for that phase is measured;
* a phase with no measured track is 0 ("built-but-unmeasured scores 0").
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PHASES = {
    1: ("Self-improvement", ["quixbugs"]),
    2: ("Reasoning", ["proofwriter", "minif2f"]),
    3: ("World model", ["planbench_world"]),
    4: ("Learning and memory", ["clutrr", "longmemeval"]),
    5: ("Autonomous research", ["planbench_research"]),
    6: ("Long-horizon planning", ["planbench_long"]),
    7: ("Metacognition", ["mmlu_pro_calibration"]),
    8: ("Hybrid intelligence and tool use", ["bfcl"]),
    9: ("Multimodal reasoning", ["chartqa"]),
    10: ("Independent general evaluation", ["arc_agi_2"]),
}
MISSING_CAP = 7
SCHEMA = "solaceo-phase-report-v1"


def _track_rows(reports: list[tuple[str, dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    rows: dict[str, list[dict[str, Any]]] = {}
    for source, report in reports:
        for name, ev in sorted(report.get("tracks", {}).items()):
            groups = {g: {"candidate": f"{v['candidate']['k']}/{v['candidate']['n']}",
                          "baseline": f"{v['baseline']['k']}/{v['baseline']['n']}",
                          "candidate_only": v.get("candidate_only"), "baseline_only": v.get("baseline_only"),
                          "exact_mcnemar_p": v.get("exact_mcnemar_p")}
                      for g, v in sorted((ev.get("groups") or {}).items())}
            rows.setdefault(name, []).append({
                "campaign": report.get("campaign"), "source": source, "manifest_sha256": report.get("manifest_sha256"),
                "phase": ev.get("phase"), "state": ev.get("state"), "paid_evidence": bool(ev.get("paid_evidence")),
                "reproducible": bool(report.get("reproducible")), "rating": ev.get("roadmap_rating", 0),
                "uncapped_rating": next((v for k, v in ev.items() if k.endswith("_subtrack_rating")), None),
                "rating_notes": ev.get("rating_notes", []), "gate_passed": ev.get("gate_passed"),
                "baseline_arm": ev.get("baseline_arm"), "frozen_arm": ev.get("frozen_arm"), "groups": groups,
                "model": report.get("model")})
    return rows


def build(reports: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    """``reports`` is [(label, campaign_report)], oldest campaign first."""
    rows = _track_rows(reports)
    phases = {}
    for number, (title, required) in PHASES.items():
        tracks = sorted({t for t, rs in rows.items() if any(r["phase"] == number for r in rs)})
        latest = {}
        for t in tracks:
            measured = [r for r in rows[t] if r["state"] == "completed" and r["paid_evidence"]]
            latest[t] = measured[-1] if measured else None
        measured_tracks = sorted(t for t, r in latest.items() if r)
        missing = [t for t in required if t not in measured_tracks]
        notes = []
        if not measured_tracks:
            rating = 0
            notes.append("no paid, completed track yet: built-but-unmeasured scores 0")
        else:
            # a track capped "until <benchmark> is measured" counts uncapped once the phase has it all
            rating = min(latest[t]["uncapped_rating"] if not missing and latest[t]["uncapped_rating"] is not None
                         else latest[t]["rating"] for t in measured_tracks)
            if not missing and any(latest[t]["uncapped_rating"] is not None for t in measured_tracks):
                notes.append("every required benchmark is measured, so sub-track caps no longer apply")
            if missing and rating > MISSING_CAP:
                rating = MISSING_CAP
                notes.append(f"capped at {MISSING_CAP}: the plan's {', '.join(missing)} not yet measured")
            elif missing:
                notes.append(f"the plan's {', '.join(missing)} not yet measured")
        phases[str(number)] = {"title": title, "rating": rating, "required_benchmarks": required,
                               "missing_benchmarks": missing, "tracks": {t: latest[t] for t in tracks},
                               "integration_only_tracks": sorted(t for t in tracks if not latest[t]),
                               "notes": notes}
    measured = sum(1 for p in phases.values() if p["rating"] > 0)
    return {"schema": SCHEMA, "sources": [label for label, _ in reports],
            "phases_measured": measured, "phases_total": len(PHASES),
            "coverage_percent": round(100 * measured / len(PHASES)), "phases": phases}


def markdown(doc: dict[str, Any]) -> str:
    out = ["# Ten-phase status (generated)", "",
           f"Built by `scripts/phase_report.py` from {len(doc['sources'])} campaign report(s); do not edit by hand.",
           (f"Phases with measured evidence: **{doc['phases_measured']} of {doc['phases_total']}** "
            f"({doc['coverage_percent']}%)."), "",
           "| Phase | Rating | Measured tracks | Still required |", "|---|---:|---|---|"]
    for number, p in doc["phases"].items():
        measured = ", ".join(t for t, r in p["tracks"].items() if r) or "none"
        out.append(f"| {number}. {p['title']} | {p['rating']}/10 | {measured} | "
                   f"{', '.join(p['missing_benchmarks']) or 'none'} |")
    out.append("")
    for number, p in doc["phases"].items():
        out += [f"## {number}. {p['title']}: {p['rating']}/10", ""]
        out += [f"- {n}" for n in p["notes"]]
        for track, r in p["tracks"].items():
            if not r:
                out.append(f"- `{track}`: built, integration-only so far")
                continue
            groups = "; ".join(f"{g}: Solaceo {v['candidate']} vs {r['baseline_arm']} {v['baseline']} "
                               f"(+{v['candidate_only']}/-{v['baseline_only']}, p={v['exact_mcnemar_p']})"
                               for g, v in r["groups"].items())
            out.append(f"- `{track}` ({r['campaign']}, {r['model']}): rated {r['rating']}, gate "
                       f"{'passed' if r['gate_passed'] else 'not passed'}, "
                       f"{'reproducible' if r['reproducible'] else 'NOT reproducible'}. {groups}")
            out += [f"  - {n}" for n in r["rating_notes"]]
        out.append("")
    return "\n".join(out)


def write(paths: list[Path], out_dir: Path) -> dict[str, Any]:
    reports = [(str(p), json.loads(Path(p).read_text(encoding="utf-8"))) for p in paths]
    doc = build(reports)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "phases.json").write_text(json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                                         encoding="utf-8")
    (out_dir / "PHASES.md").write_text(markdown(doc) + "\n", encoding="utf-8")
    return doc

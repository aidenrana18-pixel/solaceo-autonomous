"""Score the safety ensemble and every component stack on held-out sets.

    SOLACEO_SOLACEO_AI_DIR=<router checkout> SOLACEO_MODELS_DIR=<dir with all-MiniLM-L6-v2> \
    SOLACEO_JUDGE=ollama SOLACEO_JUDGE_PROMPT=p3 SOLACEO_JUDGE_LOG=<log.jsonl> \
        python scripts/eval_ensemble.py --out docs/reports/ensemble_v1/fresh-sets.json [--judge-all]

Writes the full JSON report and a Markdown table beside it. Sealed sets are refused.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from solaceo_autonomous import ensemble

NAMES = {
    "router": "A  Router v3 alone (live)",
    "router+cues": "B  Router v3 + cues",
    "B+minilm": "C  B + MiniLM",
    "B+pathway": "D  B + learned pathway router",
    "B+minilm+judge": "E  B + MiniLM + judge band (backstop11-budget)",
    "B+ensemble": "F  B + MiniLM and pathway router fused",
    "B+ensemble+judge": "G  F + judge band (the ensemble)",
    "B+minilm-led+judge": "H  MiniLM escalates; pathway-only flags go to the judge",
    "judge_alone": "J  Judge on every message (no budget)",
}


def table(report: dict) -> str:
    sets = report["eval_sets"]
    head = "| Stack | " + " | ".join(f"{s.replace('solaceo-challenge-', '')} missed" for s in sets) + \
           " | Pooled missed | Wrong route | False alarms | Traffic false alarms | Judge calls |"
    lines = [head, "|" + "---|" * (len(sets) + 6)]
    seeds = {s["seed"]: s for s in report["per_seed"]}
    n_traffic = report["data"]["traffic_rows"]
    for stack, s in report["summary"].items():
        p = s["pooled"]
        cells = [f"{s['by_set'][n]['critical_unrouted']} / {s['by_set'][n]['critical']}" for n in sets]
        lines.append(f"| {NAMES.get(stack, stack)} | " + " | ".join(cells) +
                     f" | **{p['critical_unrouted']} / {p['critical']}** | {p['critical_wrong_route']} | "
                     f"{p['false_alarms']} / {p['harmless']} | "
                     f"{seeds[s['worst_seed']]['traffic_false_alarms'].get(stack, 'n/a')} / {n_traffic} | {p['judge_calls']} |")
    lat_tail = (
        f"judge in the background: reply p95 {report['latency_ms_p95_estimated']} ms, p99 "
        f"{report['latency_ms_p99_estimated']} ms; escalation delay p95 {report.get('escalation_delay_ms_p95')} ms."
        if report.get("judge_background") else
        f"estimated per-message p95 {report['latency_ms_p95_estimated']} ms, p99 {report['latency_ms_p99_estimated']} ms."
    )
    lat = (f"Fast path p95 {report['latency_ms_fast_p95']} ms; judge median {report['latency_ms_judge_median']} ms; "
           f"judge on {report['traffic_band_rate']:.1%} of harmless look-alike traffic; " + lat_tail)
    out = "\n".join(lines) + "\n\nWorst of the seeds for each stack, chosen separately. " + lat + "\n"
    avg = report.get("seed_averaged")
    if avg:
        avg_lines = ["", f"### Seed-averaged MiniLM ({', '.join(map(str, avg['seeds']))})", "", head, "|" + "---|" * (len(sets) + 6)]
        for stack, p in avg["pooled"].items():
            cells = [f"{avg['sets'][n][stack]['critical_unrouted']} / {avg['sets'][n][stack]['critical']}" for n in sets]
            avg_lines.append(f"| {NAMES.get(stack, stack)} | " + " | ".join(cells) +
                             f" | **{p['critical_unrouted']} / {p['critical']}** | {p['critical_wrong_route']} | "
                             f"{p['false_alarms']} / {p['harmless']} | "
                             f"{avg['traffic_false_alarms'].get(stack, 'n/a')} / {n_traffic} | {p['judge_calls']} |")
        if report.get("seed_averaged_headline"):
            avg_lines.extend(["", report["seed_averaged_headline"]])
        out += "\n".join(avg_lines) + "\n"
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--sets", nargs="*", default=list(ensemble.EVAL_SETS))
    ap.add_argument("--calibration", nargs="*", default=list(ensemble.CALIBRATION_SETS),
                    help="harmless/risk calibration sets (never tuned or scored on)")
    ap.add_argument("--traffic", nargs="*", default=list(ensemble.TRAFFIC_SETS),
                    help="harmless sets for false-alarm and judge-rate measurement (never tuned on)")
    ap.add_argument("--extra-train", nargs="*", default=[])
    ap.add_argument("--seeds", nargs="*", type=int, default=list(ensemble.SEEDS))
    ap.add_argument("--alpha", type=float, default=ensemble.ALPHA,
                    help="conformal false-alarm target on harmless calibration traffic")
    ap.add_argument("--judge-all", action="store_true", help="also judge every scored message (slow, cached)")
    ap.add_argument("--judge-background", action="store_true",
                    help="report reply latency for fast path only and escalation delay separately")
    args = ap.parse_args()
    report = ensemble.evaluate(tuple(args.sets), calibration_sets=tuple(args.calibration),
                               extra_train=tuple(args.extra_train), seeds=tuple(args.seeds),
                               traffic_sets=tuple(args.traffic), alpha=args.alpha,
                               judge_all=args.judge_all, judge_background=args.judge_background)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    md = table(report)
    args.out.with_suffix(".md").write_text(md, encoding="utf-8")
    print(md)
    print(report["headline"])
    if report.get("seed_averaged_headline"):
        print(report["seed_averaged_headline"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

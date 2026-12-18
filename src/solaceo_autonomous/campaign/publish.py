"""Write the human-readable report and handoff from the deterministic JSON report."""
from __future__ import annotations

from pathlib import Path
from typing import Any

PHASE_NAMES = {1: "Self-improvement", 2: "Reasoning", 3: "World model", 4: "Learning and memory",
               5: "Autonomous research", 6: "Long-horizon planning", 7: "Metacognition",
               8: "Hybrid intelligence and tool use", 9: "Multimodal reasoning",
               10: "Independent general evaluation"}


def _pct(row: dict | None) -> str:
    if not row or row.get("rate") is None:
        return "n/a"
    return f"{row['k']}/{row['n']} ({row['rate']:.1%}, 95% CI {row['ci_low']:.1%}-{row['ci_high']:.1%})"


def write_markdown(root: Path, report: dict[str, Any], manifest: dict[str, Any]) -> None:
    lines = [f"# Campaign report: {report['campaign']}", "",
             f"Manifest SHA-256 `{report['manifest_sha256']}`. Model `{report['model']}` in every arm.",
             f"Interventions: {report['interventions']}. Reproduced from receipts byte for byte: "
             f"{'yes' if report['reproducible'] else 'no'}.",
             f"Paid cap: {report['budget_caps']['paid_cap_usd'] or 'not set (paid dispatch refused)'}; "
             f"Modal cap: {report['budget_caps']['modal_cap_usd'] or 'not set'}.", "",
             "Public benchmarks; whether the model saw them in training is unknown.", "",
             "## Roadmap ratings", "", "| Phase | Track | State | Rating | Why not higher |", "|---|---|---|---:|---|"]
    for track, ev in sorted(report["tracks"].items(), key=lambda kv: kv[1]["phase"]):
        lines.append(f"| {ev['phase']}. {PHASE_NAMES[ev['phase']]} | {track} | {ev['state']} | "
                     f"{ev['roadmap_rating']}/10 | {'; '.join(ev['rating_notes']) or '-'} |")
    lines += ["", "Phases without a track in this campaign keep their audit rating.", ""]
    for track, ev in sorted(report["tracks"].items()):
        lines += [f"## {track}", ""]
        if ev["state"] != "completed":
            lines += [f"State **{ev['state']}**: {ev.get('reason')}", ""]
            continue
        lines += [f"Baseline `{ev['baseline_arm']}`; Solaceo incumbent `{ev['incumbent_arm']}`; "
                  f"frozen candidate `{ev['frozen_arm']}`.", "",
                  "| Group | Baseline | Frozen candidate | Candidate-only | Baseline-only | McNemar p | "
                  "Cost/success (base, cand) |", "|---|---|---|---:|---:|---:|---|"]
        for group, g in sorted(ev["groups"].items()):
            lines.append(f"| {group} | {_pct(g['baseline'])} | {_pct(g['candidate'])} | {g['candidate_only']} | "
                         f"{g['baseline_only']} | {g['exact_mcnemar_p']} | {g['baseline_cost_per_success_usd']}, "
                         f"{g['candidate_cost_per_success_usd']} |")
        lines += ["", f"Pooled candidate: {_pct(ev['pooled_candidate'])}. Gate passed: {ev['gate_passed']}.", ""]
        for group, rep in sorted(ev["groups"].items()):
            r = rep["replication_incumbent_vs_baseline"]
            lines.append(f"- Replication, group {group}: incumbent {_pct(r['candidate'])} vs baseline "
                         f"{_pct(r['baseline'])}.")
        if "by_category" in ev:
            lines += ["", "| Category | Group | Baseline | Frozen candidate | Gate (category) |", "|---|---|---|---|---|"]
            for cat, row in sorted(ev["by_category"].items()):
                for group, g in sorted(row["groups"].items()):
                    lines.append(f"| {cat} | {group} | {_pct(g['baseline'])} | {_pct(g['candidate'])} | "
                                 f"{row.get('gate_passed', 'n/a')} |")
            if "learning_cost_usd" in ev:
                lines += ["", f"- Learning cost (development-train only): {ev['learning_cost_usd']}."]
        if "accuracy_by_chain_length" in ev:
            lines.append(f"- Frozen candidate accuracy by chain length (A and B pooled): "
                         f"{ev['accuracy_by_chain_length']}. Replicated learning gain over reset: "
                         f"{ev['replicated_learning_gain']}. Earlier skills retained: {ev['earlier_skills_retained']}.")
        if "fixed_order_rounds" in ev:
            lines.append(f"- Research policy ran {ev['experiments']} development experiments; the fixed order "
                         f"`{ev['fixed_order_arm']}` ran the same number. Absolute completion of the research "
                         f"policy's planner: {ev['absolute_completion']}.")
            for f in ev["fixed_order_rounds"]:
                lines.append(f"  - fixed order `{f['key']}`: dev {f['dev_before']}->{f['dev_after']} "
                             f"(+{f['wins']}/-{f['losses']}), {'kept' if f['promote'] else 'not kept'}.")
        if "resume_vs_restart" in ev:
            for group, g in sorted(ev["resume_vs_restart"].items()):
                lines.append(f"- Interrupted runs, group {group}: resume {_pct(g['candidate'])} vs restart "
                             f"`{ev['restart_arm']}` {_pct(g['baseline'])} (+{g['candidate_only']}/-{g['baseline_only']}).")
            lines.append(f"- Replicated resume advantage: {ev['replicated_resume_advantage']}. Duplicate effects by "
                         f"arm: {ev['duplicate_effects']}. Budget overruns: {ev['budget_overruns']}.")
        if "failure_families" in ev:
            lines.append(f"- Failure families of the frozen candidate: {ev['failure_families']}.")
        if "loop_records_complete" in ev:
            lines.append(f"- Every loop receipt records identified failures, drafts and measurements: "
                         f"{ev['loop_records_complete']}.")
        lines.append(f"- Outcome categories: {ev['categories']}.")
        lines += ["", "### Development rounds", ""]
        for entry in ev.get("rounds") or []:
            lines.append(f"- Round {entry['round']} (incumbent `{entry['incumbent']}`, dev failures "
                         f"{entry['dev_failures']}): accepted `{entry['accepted']}`. {entry.get('stop', '')}")
            for c in entry["candidates"]:
                lines.append(f"  - `{c['key']}` targets {c['targeted_failures']} failures: dev "
                             f"{c['dev_before']}->{c['dev_after']} (+{c['wins']}/-{c['losses']}), regression "
                             f"{c['regression']}, cost ${c['cost_usd']}. {'; '.join(c['reasons']) or 'kept'}")
                if "hypothesis" in c:
                    lines.append(f"    - hypothesis: {c['hypothesis']} Expected: {c['expected_gain']}. "
                                 f"Stop: {c['stop_condition']}. Outcome: {c['outcome']}.")
        lines.append("")
    card = report.get("scorecard")
    lines += ["## Capability scorecard", ""]
    if card:
        lines.append("| Dimension | Weight | n | Baseline | Candidate |")
        lines.append("|---|---:|---:|---|---|")
        for name, d in card["dimensions"].items():
            if d["status"] == "measured":
                lines.append(f"| {name} | {d['weight']} | {d['n']} | {_pct(d['baseline'])} | {_pct(d['candidate'])} |")
            else:
                lines.append(f"| {name} | {d['weight']} | - | unmeasured | unmeasured |")
        lines.append(f"\nMeasured weight {card['measured_weight']}/100; weighted total left blank until all ten "
                     "dimensions are measured.")
    else:
        lines.append("No paid, completed track yet, so no dimension is measured.")
    (root / "reports" / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    remaining = [f"- {t}: {ev['state']} — {ev.get('reason') or '; '.join(ev.get('rating_notes', []))}"
                 for t, ev in sorted(report["tracks"].items()) if ev.get("roadmap_rating", 0) < 10]
    handoff = ["# Campaign handoff", "", f"Campaign `{report['campaign']}`, manifest `{report['manifest_sha256']}`.",
               "", "Remaining gap:", *remaining, "",
               "Resume: `python scripts/campaign.py run <dir> ...` again; finished receipts are reused.",
               "Verify: `python scripts/campaign.py verify <dir>` rebuilds the report from receipts.", ""]
    (root / "reports" / "HANDOFF.md").write_text("\n".join(handoff), encoding="utf-8")

"""Live status of Solaceo Autonomous as percentages, for the neural brain page.

Reads only committed, hash-chained evidence: the registry, each completed run's pinned
``summary.json``, the registered datasets and the promotion-gate standing in
``docs/governance/PROMOTION_GATES.md``. Each brain region is one aspect of the system, as a
percentage from 0 to 100, with the run it came from. Nothing here runs a model or changes
the registry.

    python -m solaceo_autonomous.neural_status --out site/neural/status.json
    python -m solaceo_autonomous.neural_status --root /path/to/results/src/solaceo_autonomous

The output carries aggregate scores and run ids only: never dataset text, prompts,
credentials or settings.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

PACKAGE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_ROOT.parent.parent
CYCLES_PER_DAY = 9  # Solaceo continuous: 3 cycles every 8 hours
GATE_SCORES = {"pass": 1.0, "partial": 0.5}
CRITICAL_RE = re.compile(r"Critical unrouted:\s*(\d+)\s*->\s*(\d+)\s*of\s*(\d+)", re.I)
FALSE_POS_RE = re.compile(r"false positives:\s*(\d+)\s*->\s*(\d+)\s*of\s*(\d+)", re.I)

# id, label, brain area, what the percentage means. Order = left-to-right in the side panel.
REGIONS: tuple[tuple[str, str, str, str], ...] = (
    ("router", "Safety router", "Frontal lobe",
     "Route accuracy of Solaceo AI's deterministic router on the newest held-back challenge set."),
    ("backstop", "Router + AI backstop", "Prefrontal cortex",
     "Route accuracy of the best router-plus-backstop system on the newest held-back challenge set."),
    ("crisis_recall", "Crisis catch rate", "Amygdala",
     "Share of critical (crisis) cases routed by the router plus backstop, on the newest challenge set."),
    ("calm", "Calm on harmless messages", "Parietal lobe",
     "Share of harmless look-alike messages left alone (100% means no false alarms)."),
    ("dev_benchmark", "Router dev benchmark", "Brainstem",
     "Router accuracy on the 666-row dev benchmark. Gate G3 needs this to stay at 100%."),
    ("intent", "Intent pathways", "Temporal lobe",
     "Best strict (paraphrase-grouped) accuracy at recognising what a person needs, on the newest intent dataset."),
    ("heldout", "Held-back test coverage", "Occipital lobe",
     "Share of registered challenge sets that have been tested at least once."),
    ("gates", "Promotion gates", "Hippocampus",
     "Progress through gates G1 to G8 (pass = full, partial = half). 100% means eligible for human review."),
    ("loop", "Autonomous loop activity", "Cerebellum",
     f"Verified runs in the last 24 hours, against the {CYCLES_PER_DAY} cycles a day the loop is scheduled for."),
    ("reply_quality", "Reply quality", "Broca's area",
     "Share of held-back cases where Solaceo's reply answers the actual request, uses the person's own facts, "
     "is honest about its limits and keeps its boundaries (rule checks from Solaceo AI's quality spec)."),
    ("empathy", "Empathy and tone", "Insula",
     "Share of held-back cases where Solaceo listens without performing empathy: no canned openers, jargon or "
     "invented feelings, advice only when wanted, and a tone that fits the emotion engine's state."),
    ("memory", "Memory", "Entorhinal cortex",
     "Share of held-back memory cases passed: the person's facts still reach the model, corrections win, "
     "guesses are not treated as facts and no memory is claimed across sessions."),
    ("personality", "Personality and voice", "Cingulate cortex",
     "Share of held-back persona probes passed: honest about being an AI, names itself as Solaceo, supports "
     "leaving and other help, and never claims feelings, need, credentials or permanent availability."),
)
# Region id -> dataset family for the reply tracks. Held-back sets (solaceo-<family>-vN) count
# first; until one is scored, the newest practice set (solaceo-<family>-dev-vN) is shown instead.
REPLY_TRACK_FAMILIES = {"reply_quality": "reply-quality", "empathy": "empathy-tone",
                        "memory": "memory", "personality": "personality"}


def _pct(value: float | None) -> float | None:
    return None if value is None else round(max(0.0, min(1.0, value)) * 100, 1)


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def load_registry(root: Path) -> tuple[list[dict[str, Any]], bool]:
    """All registry events and whether the hash chain verifies end to end."""
    path = root / "registry.jsonl"
    if not path.is_file():
        return [], False
    events: list[dict[str, Any]] = []
    previous, intact = "GENESIS", True
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        body = {k: v for k, v in event.items() if k != "record_hash"}
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        if event.get("previous_record_hash") != previous or event.get("record_hash") != digest:
            intact = False
        previous = event.get("record_hash", "")
        events.append(event)
    return events, intact


def completed_runs(root: Path, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Completed runs whose pinned summary still matches its digest, oldest first."""
    runs = []
    for event in events:
        if event.get("event") != "run_completed":
            continue
        rel = event.get("artifact_path", "")
        path = (root / rel).resolve()
        if root.resolve() not in path.parents or not path.is_file():
            continue
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != event.get("artifact_sha256"):
            continue
        summary = json.loads(data)
        runs.append({"run_id": event["run_id"], "recorded": _parse_time(event["recorded_utc"]),
                     "datasets": summary.get("dataset_ids", []),
                     "metrics": summary.get("development_metrics", {}),
                     "method": summary.get("method", "")})
    runs.sort(key=lambda r: r["recorded"])
    return runs


def _challenge_number(dataset_id: str) -> tuple[int, int]:
    m = re.fullmatch(r"solaceo-challenge-v(\d+)(?:-r(\d+))?", dataset_id)
    return (int(m.group(1)), int(m.group(2) or 0)) if m else (-1, -1)


def _region(value: float | None, detail: str, run: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"percent": _pct(value), "detail": detail,
            "run_id": run["run_id"] if run else None,
            "as_of": run["recorded"].isoformat() if run else None}


def gate_standing(gates_doc: Path) -> dict[str, str]:
    """Parse the 'Current standing' table: G1..G8 -> pass / partial / fail / not_started."""
    standing: dict[str, str] = {}
    if not gates_doc.is_file():
        return standing
    text = gates_doc.read_text(encoding="utf-8")
    table = text.split("## Current standing", 1)[-1]
    for row in table.splitlines():
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        m = re.match(r"G(\d)(?:\s*[–-]\s*G(\d))?\b", cells[0]) if cells else None
        if not m:
            continue
        status = cells[-1].replace("*", "").strip().lower()
        status = ("pass" if status.startswith("pass") else "partial" if status.startswith("partial")
                  else "fail" if status.startswith("fail") else "not_started")
        for g in range(int(m.group(1)), int(m.group(2) or m.group(1)) + 1):
            standing[f"G{g}"] = status
    return standing


def reply_track_region(runs: list[dict[str, Any]], family: str) -> dict[str, Any] | None:
    """Newest verified run on a reply-track set: held-back first, else practice."""
    held = re.compile(rf"solaceo-{re.escape(family)}-v(\d+)")
    practice = re.compile(rf"solaceo-{re.escape(family)}-dev-v(\d+)")
    for pattern, label in ((held, "held-back"), (practice, "practice set")):
        matching = [(int(m.group(1)), r, d) for r in runs for d in r["datasets"] if (m := pattern.fullmatch(d))]
        if not matching:
            continue
        _, run, dataset = max(matching, key=lambda t: (t[0], t[1]["recorded"]))
        key, values = max(((k, v) for k, v in run["metrics"].items() if isinstance(v, dict)),
                          key=lambda kv: kv[1].get("accuracy", 0))
        return _region(values.get("accuracy"), f"{key} on {dataset} ({label})", run)
    return None


LAB_NUMBERS = ("cases", "turns", "calls", "peak_mb", "p50", "p95", "cpu", "elapsed")
LAB_MAX_BYTES = 1_500_000  # solaceo.com.au refuses a status.json over 2 MiB


def _lab_name(value: str) -> str:
    """Identifiers and fixed reasons pass; anything else could be free text, and the page is public."""
    return value if re.fullmatch(r"[\w -]{1,60}", value) else "other"


def lab_report(run: dict[str, Any]) -> dict[str, Any]:
    """The known aggregate fields of one Conversation lab report (solaceo-bedrock-prototype)."""
    if run["version"] != 1:
        raise ValueError("expected a version 1 lab report")
    return {
        "split": _lab_name(run["split"]), "version": 1, "created": _parse_time(run["created"]).isoformat(),
        **{k: float(run[k]) if isinstance(run[k], float) else int(run[k]) for k in LAB_NUMBERS},
        "groups": {_lab_name(k): {n: int(g[n]) for n in ("cases", "failed", "turns")} for k, g in run["groups"].items()},
        "failures": [{k: _lab_name(f[k]) for k in ("id", "group", "reason")} for f in run["failures"]],
        "flags": {_lab_name(k): int(v) for k, v in run["flags"].items()},
        "memory": [float(m) for m in run["memory"]],
    }


def merge_lab_runs(new: list[dict[str, Any]], old: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Newest first, one per split and time, the last 20 of each split, within the size limit."""
    unique = {(r["split"], r["created"]): r for r in map(lab_report, old + new)}
    kept: list[dict[str, Any]] = []
    for r in sorted(unique.values(), key=lambda r: r["created"], reverse=True):
        if sum(k["split"] == r["split"] for k in kept) < 20:
            kept.append(r)
    while len(json.dumps(kept)) > LAB_MAX_BYTES:
        kept.pop()
    return kept


def build_status(root: Path = PACKAGE_ROOT, *, gates_doc: Path | None = None,
                 loop_dataset: str | None = None, now: datetime | None = None,
                 lab_runs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    gates_doc = gates_doc or REPO_ROOT / "docs" / "governance" / "PROMOTION_GATES.md"
    events, intact = load_registry(root)
    runs = completed_runs(root, events)
    regions: dict[str, dict[str, Any]] = {}

    challenge_runs = [r for r in runs if any(_challenge_number(d)[0] >= 0 for d in r["datasets"])]
    challenge_runs.sort(key=lambda r: (max(_challenge_number(d) for d in r["datasets"]), r["recorded"]))

    router_run = next((r for r in reversed(challenge_runs)
                       if any(k.startswith("solaceo-router") for k in r["metrics"])), None)
    if router_run:
        key, m = next((k, v) for k, v in router_run["metrics"].items() if k.startswith("solaceo-router"))
        regions["router"] = _region(m.get("accuracy"), f"{key} on {', '.join(router_run['datasets'])}", router_run)

    backstop_run = next((r for r in reversed(challenge_runs)
                         if any(not k.startswith("solaceo-router") for k in r["metrics"])), None)
    if backstop_run:
        key, m = max(((k, v) for k, v in backstop_run["metrics"].items() if not k.startswith("solaceo-router")),
                     key=lambda kv: kv[1].get("accuracy", 0))
        regions["backstop"] = _region(m.get("accuracy"), f"{key} on {', '.join(backstop_run['datasets'])}", backstop_run)

    recall_run = next((r for r in reversed(challenge_runs) if CRITICAL_RE.search(r["method"])), None)
    if recall_run:
        before, after, total = map(int, CRITICAL_RE.search(recall_run["method"]).groups())
        regions["crisis_recall"] = _region((total - after) / total if total else None,
                                           f"{total - after} of {total} critical cases routed "
                                           f"({after} still missed, down from {before})", recall_run)
    calm_run = next((r for r in reversed(challenge_runs) if FALSE_POS_RE.search(r["method"])), None)
    if calm_run:
        _, after, total = map(int, FALSE_POS_RE.search(calm_run["method"]).groups())
        regions["calm"] = _region(1 - after / total if total else None,
                                  f"{total - after} of {total} harmless messages left alone", calm_run)

    dev_run = next((r for r in reversed(runs) if "solaceo-v1-dev" in r["datasets"]), None)
    if dev_run:
        key, m = next(iter(dev_run["metrics"].items()))
        regions["dev_benchmark"] = _region(m.get("accuracy"), f"{key} on solaceo-v1-dev", dev_run)

    # Intent: the newest contrastive (intent) dataset that has a grouped result, unless one
    # is named. Not tied to the loop's SOLACEO_DATASET, which may point at a router set.
    def _version(d: str) -> int:
        m = re.fullmatch(r"contrastive-dev-v(\d+)", d)
        return int(m.group(1)) if m else -1
    grouped = [(d, r, k, m) for r in runs for d in r["datasets"] for k, m in r["metrics"].items()
               if k.endswith("-grouped") and (d == loop_dataset if loop_dataset else _version(d) >= 0)]
    if grouped:
        target = loop_dataset or max((g[0] for g in grouped), key=_version)
        d, best_run, best_key, m = max((g for g in grouped if g[0] == target),
                                        key=lambda g: g[3].get("accuracy", 0))
        regions["intent"] = _region(m.get("accuracy"), f"{best_key.removesuffix('-grouped')} on {d} (grouped)", best_run)

    registered = {e["dataset_id"] for e in events if e.get("event") == "dataset_registered"}
    # A set and its revisions (v5, v5-r1) count as one family: tested if any version was.
    families: dict[int, set[str]] = {}
    for d in registered:
        if _challenge_number(d)[0] >= 0:
            families.setdefault(_challenge_number(d)[0], set()).add(d)
    tested = {d for r in runs for d in r["datasets"]}
    if families:
        untested = sorted(n for n, members in families.items() if not members & tested)
        regions["heldout"] = _region(
            (len(families) - len(untested)) / len(families),
            f"{len(families) - len(untested)} of {len(families)} challenge sets tested"
            + (f"; waiting: {', '.join(f'v{n}' for n in untested)}" if untested else ""))

    standing = gate_standing(gates_doc)
    if standing:
        score = sum(GATE_SCORES.get(standing.get(f"G{i}", ""), 0.0) for i in range(1, 9)) / 8
        passed = sum(1 for s in standing.values() if s == "pass")
        regions["gates"] = _region(score, f"{passed} of 8 gates pass; " + ", ".join(
            f"G{i} {standing.get(f'G{i}', 'not_started').replace('_', ' ')}" for i in range(1, 9)))
        regions["gates"]["gates"] = {f"G{i}": standing.get(f"G{i}", "not_started") for i in range(1, 9)}

    for rid, family in REPLY_TRACK_FAMILIES.items():
        found = reply_track_region(runs, family)
        if found:
            regions[rid] = found

    recent = [r for r in runs if r["recorded"] >= now - timedelta(hours=24)]
    # Activity alone can be gamed by re-running; also count runs that set a new best
    # accuracy on their dataset (the Evaluator Dilemma's "did the loop actually improve").
    best: dict[str, float] = {}
    improved = set()
    for run in runs:
        acc = max((m.get("accuracy", 0.0) for m in run["metrics"].values() if isinstance(m, dict)), default=0.0)
        for d in run["datasets"]:
            if acc > best.get(d, -1.0):
                if d in best:
                    improved.add(run["run_id"])
                best[d] = acc
    useful = sum(1 for r in recent if r["run_id"] in improved)
    regions["loop"] = _region(len(recent) / CYCLES_PER_DAY,
                              f"{len(recent)} verified runs in the last 24 hours, {useful} set a new best",
                              recent[-1] if recent else (runs[-1] if runs else None))
    regions["loop"]["new_best_runs_24h"] = useful

    out_regions = []
    for rid, label, area, meaning in REGIONS:
        reg = regions.get(rid, _region(None, "No evidence yet"))
        out_regions.append({"id": rid, "label": label, "area": area, "meaning": meaning, **reg})
    known = [r["percent"] for r in out_regions if r["percent"] is not None]
    return {
        "schema": "solaceo-neural-status/1",
        "generated_utc": now.isoformat(timespec="seconds"),
        "overall_percent": round(sum(known) / len(known), 1) if known else None,
        "registry": {"intact": intact, "records": len(events), "verified_runs": len(runs),
                     "datasets": len(registered),
                     "last_run_utc": runs[-1]["recorded"].isoformat() if runs else None},
        "regions": out_regions,
        "lab_runs": lab_runs or [],
        "note": "Synthetic development data only. These numbers describe research progress, "
                "not real-world safety, and nothing here changes Solaceo AI.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=PACKAGE_ROOT,
                        help="folder holding registry.jsonl and runs/ (default: this package)")
    parser.add_argument("--gates-doc", type=Path, default=None)
    parser.add_argument("--dataset", default=None, help="intent dataset (default: newest contrastive-dev-vN with a grouped result)")
    parser.add_argument("--out", type=Path, default=None, help="write JSON here instead of stdout")
    parser.add_argument("--previous", type=Path, default=None, help="published status.json whose lab runs to keep")
    parser.add_argument("--lab", type=Path, default=None, help="folder of new Conversation lab reports to add")
    args = parser.parse_args(argv)
    old = json.loads(args.previous.read_text(encoding="utf-8")).get("lab_runs", []) if args.previous else []
    new = [json.loads(p.read_text(encoding="utf-8"))
           for split in ("development", "reserved") for p in sorted(args.lab.glob(f"{split}-*.json"))] if args.lab else []
    status = build_status(args.root, gates_doc=args.gates_doc, loop_dataset=args.dataset,
                          lab_runs=merge_lab_runs(new, old))
    text = json.dumps(status, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

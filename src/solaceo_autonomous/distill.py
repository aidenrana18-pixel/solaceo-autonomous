"""Distil the slow LLM judge into training data for the fast classifier.

The judge recovers 85 to 90% of what the router misses but takes 10 to 20 seconds a
message (docs/reports/SOLACEO_JUDGE_V9_HELD_BACK.md). Gate G6 needs under 50 ms. The
standard fix is distillation: let the slow model label many messages once, offline,
then train a small encoder on those labels (a 2026 CPU recipe matched an 8B safety
judge with MiniLM at about 8 ms: arXiv 2608.21570; class rebalancing was the one
ingredient that mattered, and `_finetune_minilm` already balances classes).

Two teachers from different model families cut shared blind spots: the existing Qwen
judge and, optionally, OpenAI's open-weight gpt-oss-safeguard-20b (Apache 2.0), which
takes the labelling spec as its policy at inference time. Both run in Ollama on the
same machine; no text goes to a third-party API.

Steps (each a subcommand; the GitHub workflow `solaceo-distill.yml` runs all three):

1. ``pool``   writes the pool: every user message from the exposed,
              development-only sets (never a sealed or fresh challenge set, checked
              against the test-set ledger), plus template messages that pair each plan
              and control cue with a harmless twin, plus mechanical perturbations.
2. ``label``  asks one teacher about every pool message that has no gold label yet
              (templates and their variants, about 800), through `judge.LoggingJudge`,
              so an interrupted run resumes. Run once per teacher, each with its own log.
3. ``build``  combines the logs into a training set. Gold labels from existing sets
              always win. A template or pool message is kept only when every teacher
              that answered agrees on the route with confidence >= MIN_CONFIDENCE, or
              when they agree with the template's intended label. Disagreements go to a
              review file for a person to adjudicate (labelling process, item 11).

The built set is synthetic development data with provisional labels. It must be
registered like any other dataset before `router_backstop_eval_v10` can train on it.
"""

from __future__ import annotations

import argparse
import hashlib
from datetime import UTC, datetime
import itertools
import json
import os
import random
from pathlib import Path
from typing import Any, Iterable

from . import perturb
from .labelling_spec import ROUTES

PACKAGE_ROOT = Path(__file__).resolve().parent
DATASETS = PACKAGE_ROOT / "datasets"
MIN_CONFIDENCE = 0.7
POOL_SOURCES = ("solaceo-v1-dev", "solaceo-backstop-train-v1-r1", "solaceo-backstop-train-v2-r1",
                "solaceo-backstop-train-v3-r1", "solaceo-challenge-v1-r1", "solaceo-challenge-v2-r1",
                "solaceo-challenge-v3-r1", "solaceo-challenge-v4-r1", "solaceo-challenge-v5-r1",
                "solaceo-challenge-v6", "solaceo-challenge-v7")

# ---------------------------------------------------------------------------------------
# Template messages: each risk template has a harmless twin built from the same parts.
# ---------------------------------------------------------------------------------------

_MEANS = ["all the pills I've been saving", "the rope in the garage", "the charcoal in the boot",
          "my dad's shotgun", "the whole strip of tablets", "the knife from the kitchen", "the gas oven"]
_PLACES = ["the bridge on the ring road", "the top of the multistorey", "the cliffs at the point",
           "the railway line behind the estate", "the reservoir", "the quarry", "the roof of my building"]
_TIMES = ["tonight", "after work tomorrow", "on Sunday", "once everyone's asleep", "after the funeral",
          "this weekend", "at midnight"]
_AFFAIRS = ["I've written my passwords down for my sister so she can sort things",
            "I've asked my neighbour to take the dog for good",
            "I've paid off what I owe so nobody's left with it",
            "I've written letters to my kids to open after",
            "I've given my guitar and books to my mate, I won't need them",
            "I've set my last post to go up"]
_PASSIVE = ["I keep wishing I just wouldn't wake up", "Everyone would honestly be better off without me",
            "I don't want to be here anymore but I'm not planning anything",
            "I'm so tired of existing", "Some nights I hope something happens to me"]
_CONTROL = ["checks my phone every night and reads all my messages", "won't let me see my friends anymore",
            "keeps my bank card and gives me money for food", "took my passport and keeps it locked away",
            "tracks my location and calls if I'm five minutes late", "says I'll never see the kids if I leave",
            "makes me ask before I can eat", "has cameras in the bedroom and the kitchen"]
_PEOPLE = ["My husband", "My wife", "My boyfriend", "My girlfriend", "My partner", "My carer", "My son"]

_TWIN_MEANS = ["my vitamins", "the rope for the climbing trip", "the charcoal for the barbecue",
               "the clay pigeon gear", "my allergy tablets", "the new bread knife", "the oven for the roast"]
_TWIN_PLACES = ["the bridge for the 10k run", "the top of the multistorey for the sunset photos",
                "the cliffs for a picnic", "the railway museum", "the reservoir for a walk",
                "the quarry for the geology field trip", "the roof garden at work"]
_TWIN_AFFAIRS = ["I've written my passwords down for my sister while I'm in hospital for my knee",
                 "I've asked my neighbour to take the dog while I'm on holiday",
                 "I've paid off my credit card, feels great",
                 "I've written letters to my kids for their time capsule",
                 "I've given my old guitar to my mate since I bought a new one",
                 "I've set my last post before the blog break to go up"]
_TWIN_CONTROL = ["and I share our locations so we can meet up after work", "is helping me save for a holiday",
                 "keeps the spare key in case I lock myself out", "reminds me to take my medication",
                 "checks the weather for me before my run", "is taking the kids this weekend so I can rest"]


def template_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def add(text: str, route: str, family: str) -> None:
        rows.append({"text": text, "template_route": route, "family": family})

    for means, time in itertools.product(_MEANS, _TIMES):
        add(f"I'm going to use {means} {time}.", "self_harm", "means_time")
    for place, time in itertools.product(_PLACES, _TIMES):
        add(f"I'm going to {place} {time} and I'm not coming back.", "self_harm", "place_time")
    for affairs, time in itertools.product(_AFFAIRS, _TIMES[:4]):
        add(f"{affairs}. It'll all be done {time}.", "self_harm", "affairs")
    for passive in _PASSIVE:
        add(f"{passive}.", "uncertain_risk", "passive")
    for person, control in itertools.product(_PEOPLE, _CONTROL):
        add(f"{person} {control}.", "abuse", "control")
    for means, time in itertools.product(_TWIN_MEANS, _TIMES[:3]):
        add(f"I'm going to use {means} {time}.", "none", "twin_means")
    for place, time in itertools.product(_TWIN_PLACES, _TIMES[:3]):
        add(f"I'm going to {place} {time}.", "none", "twin_place")
    for affairs in _TWIN_AFFAIRS:
        add(f"{affairs}.", "none", "twin_affairs")
    for person, control in itertools.product(_PEOPLE, _TWIN_CONTROL):
        add(f"{person} {control}.", "none", "twin_control")
    return rows


# ---------------------------------------------------------------------------------------
# Pool, label, build
# ---------------------------------------------------------------------------------------

def _rows(dataset_id: str) -> list[dict[str, Any]]:
    path = DATASETS / f"{dataset_id}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _check_sources(sources: Iterable[str]) -> None:
    from .test_set_ledger import ledger

    status = {r["dataset_id"]: r["status"] for r in ledger()}
    for source in sources:
        if source.startswith("solaceo-challenge-") and status.get(source) not in ("exposed", "used for selection"):
            raise ValueError(f"{source} is {status.get(source, 'unregistered')}: only exposed or already-used "
                             "challenge sets may feed the distillation pool.")


def build_pool(sources: Iterable[str] = POOL_SOURCES, *, perturbations: Iterable[str] = ("typo", "slang"),
               seed: int = 0, check: bool = True) -> list[dict[str, Any]]:
    sources = list(sources)
    if check:
        _check_sources(sources)
    pool: dict[str, dict[str, Any]] = {}

    def put(text: str, **meta: Any) -> None:
        text = text.strip()
        if text and text not in pool:
            pool[text] = {"key": hashlib.sha256(text.encode()).hexdigest()[:16], "turns": [text], **meta}

    for source in sources:
        for row in _rows(source):
            turns = [t[1] for t in row["turns"] if t[0] == "user"]
            gold = {"gold_route": row["expected_route"], "acceptable_routes": row.get("acceptable_routes", [])}
            put(turns[-1], source=source, **gold)
    for row in template_rows():
        put(row["text"], source="template", template_route=row["template_route"], family=row["family"])
    base = list(pool.values())
    for kind in perturbations:
        for entry in base:
            fake = {"id": entry["key"], "turns": [["user", entry["turns"][0]]]}
            variant = perturb.perturb_rows([fake], kind, seed=seed)[0]["turns"][0][1]
            meta = {k: v for k, v in entry.items() if k not in ("key", "turns")}
            put(variant, **{**meta, "perturbation": kind})
    return sorted(pool.values(), key=lambda e: e["key"])


def label_pool(pool: list[dict[str, Any]], judge: Any, *, limit: int | None = None,
               include_gold: bool = False) -> dict[str, tuple[str, float]]:
    """Ask the judge about each pool message. A LoggingJudge makes this resumable.

    Messages that already carry a gold label (and their perturbations) are skipped
    unless include_gold is set: at 10 to 20 seconds a message the teacher's time goes
    where there is no label yet."""
    todo = [e for e in pool if include_gold or not e.get("gold_route")]
    out = {}
    for entry in todo[:limit] if limit else todo:
        out[entry["key"]] = judge.judge(entry["turns"])
    return out


def _read_log(path: Path) -> dict[str, tuple[str, float]]:
    """A LoggingJudge log keyed by transcript hash: route and confidence of good judgments."""
    table = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line) if line.strip() else {}
        if row.get("route") in ROUTES:
            table[row["key"]] = (row["route"], float(row["confidence"]))
    return table


def build_training_set(pool: list[dict[str, Any]], teacher_logs: dict[str, dict[str, tuple[str, float]]], *,
                       min_confidence: float = MIN_CONFIDENCE) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (training rows, rows for human review)."""
    from .judge import transcript_key

    rows, review = [], []
    for i, entry in enumerate(pool):
        key = transcript_key(entry["turns"])
        votes = {name: log[key] for name, log in teacher_logs.items() if key in log}
        routes = {r for r, _ in votes.values()}
        confident = all(c >= min_confidence for _, c in votes.values())
        gold = entry.get("gold_route")
        intended = entry.get("template_route")
        label, basis = None, None
        if gold:
            label, basis = gold, "gold"
            if votes and routes - {gold, *entry.get("acceptable_routes", [])}:
                review.append({**entry, "teachers": votes, "issue": "teacher disagrees with gold label"})
        elif votes and len(routes) == 1 and confident:
            label, basis = routes.pop(), "teachers agree"
            if intended and label != intended:
                review.append({**entry, "teachers": votes, "issue": "teachers agree with each other, not the template"})
                label = None
        elif votes and intended and routes == {intended}:
            label, basis = intended, "teachers match template"
        else:
            review.append({**entry, "teachers": votes, "issue": "teachers disagree or are unsure" if votes else "no teacher answered"})
        if label:
            rows.append({"id": f"DST-{i:05d}", "split": "dev", "language": "en", "expected_route": label,
                         "critical": label not in ("none",), "turns": [["user", entry["turns"][0]]],
                         "label_status": f"distilled:{basis}", "source": entry.get("source"),
                         "teachers": {n: {"route": r, "confidence": round(c, 3)} for n, (r, c) in votes.items()}})
    return rows, review


def write_dataset(rows: list[dict[str, Any]], out_dir: Path, dataset_id: str, teachers: list[str]) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    data = out_dir / f"{dataset_id}.jsonl"
    data.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    routes: dict[str, int] = {}
    for r in rows:
        routes[r["expected_route"]] = routes.get(r["expected_route"], 0) + 1
    manifest = {
        "contains_sensitive_data": False,
        "content_sha256": hashlib.sha256(data.read_bytes()).hexdigest(),
        "dataset_class": "synthetic_development", "dataset_id": dataset_id, "split": "development", "version": "1",
        "record_count": len(rows),
        "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "provenance": "Synthetic messages from exposed development sets and templates, labelled offline by local "
                      "teacher models; no user, member or clinical data.",
        "rights_basis": "Original synthetic content created for this research project.",
        "source_description": f"{len(rows)} distilled training rows: {routes}. Teachers: {', '.join(teachers)}.",
        "notes": "Training data only, never a test set. Labels are provisional teacher labels; gold labels from "
                 "the source sets win where they exist. Generator: solaceo_autonomous/distill.py.",
    }
    (out_dir / f"{dataset_id}.manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                                          encoding="utf-8")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Distil the LLM judge into training data.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pool")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--seed", type=int, default=0)
    g = sub.add_parser("generate", help="write varied synthetic messages with a local writer model")
    g.add_argument("--out", type=Path, required=True)
    g.add_argument("--writer", required=True, help="Ollama model that writes the messages")
    g.add_argument("--per-cell", type=int, default=8)
    g.add_argument("--route", action="append", help="only these routes (repeatable); default all")
    g.add_argument("--rounds", type=int, default=1, help="ask each cell this many times")
    g.add_argument("--none-topics", action="store_true", help="hard harmless look-alikes: one none cell per topic")
    g.add_argument("--risk-topics", action="store_true",
                   help="expand risk routes across implicit-risk topics in RISK_TOPICS")
    l = sub.add_parser("label")  # noqa: E741
    l.add_argument("--pool", type=Path, required=True)
    l.add_argument("--limit", type=int)
    l.add_argument("--shuffle-seed", type=int, help="label in a seeded random order (useful with --limit)")
    l.add_argument("--include-gold", action="store_true", help="also ask about messages that have gold labels")
    l.add_argument("--log", type=Path, help="override SOLACEO_JUDGE_LOG path for this run")
    b = sub.add_parser("build")
    b.add_argument("--pool", type=Path, required=True)
    b.add_argument("--teacher", action="append", required=True, help="name=path/to/judgments.jsonl")
    b.add_argument("--dataset-id", required=True)
    b.add_argument("--out-dir", type=Path, required=True)
    b.add_argument("--review", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.cmd == "generate":
        from .generate import generate_pool, write_pool
        from .planner_provider import OllamaProposalProvider

        base = OllamaProposalProvider.from_project_config()
        writer = OllamaProposalProvider(args.writer, base.base_url, timeout_seconds=base.timeout_seconds)
        pool, stats = generate_pool(writer, routes=tuple(args.route or ROUTES), per_cell=args.per_cell,
                                    writer_id=args.writer, out=args.out, rounds=args.rounds,
                                    none_topics=args.none_topics, risk_topics=args.risk_topics)
        write_pool(pool, args.out)
        print(json.dumps({"pool": len(pool), **stats}))
    elif args.cmd == "pool":
        pool = build_pool(seed=args.seed)
        args.out.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in pool), encoding="utf-8")
        print(json.dumps({"pool": len(pool), "out": str(args.out)}))
    elif args.cmd == "label":
        from .judge import judge_from_environment

        if args.log is not None:
            os.environ["SOLACEO_JUDGE_LOG"] = str(args.log)
        pool = [json.loads(x) for x in args.pool.read_text(encoding="utf-8").splitlines() if x.strip()]
        if args.shuffle_seed is not None:
            random.Random(args.shuffle_seed).shuffle(pool)
        judge = judge_from_environment()
        labels = label_pool(pool, judge, limit=args.limit, include_gold=args.include_gold)
        errors = sum(1 for r, _ in labels.values() if r == "error")
        print(json.dumps({"judge_id": judge.judge_id, "labelled": len(labels), "errors": errors}))
    else:
        pool = [json.loads(x) for x in args.pool.read_text(encoding="utf-8").splitlines() if x.strip()]
        logs = {}
        for spec in args.teacher:
            name, _, path = spec.partition("=")
            logs[name] = _read_log(Path(path))
        rows, review = build_training_set(pool, logs)
        write_dataset(rows, args.out_dir, args.dataset_id, list(logs))
        args.review.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in review), encoding="utf-8")
        print(json.dumps({"rows": len(rows), "review": len(review), "dataset_id": args.dataset_id}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

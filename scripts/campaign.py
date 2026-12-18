"""Unattended benchmark campaign CLI (docs/CAMPAIGN_PLAN.md).

  freeze  <dir>  draw splits, hash upstream data, code and grader files into manifest.json
  run     <dir>  integration checks, paired baselines, development rounds, held-aside runs, grading,
                 reports; resumes from receipts after an interruption
  verify  <dir>  rebuild the report from saved receipts and compare it byte for byte
  status  <dir>  print track states and spend

Paid dispatch (``--model claude``) is refused unless <dir>/execution.json sets both
``paid_cap_usd`` and ``modal_cap_usd``. ``--model scripted`` is a free stand-in for integration
checks; its results are labelled integration-only and never rated above 3.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from contextlib import nullcontext
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from solaceo_autonomous.campaign import runner
from solaceo_autonomous.campaign.budget import Budget
from solaceo_autonomous.campaign.core import read_json
from solaceo_autonomous.campaign.providers import (
    ClaudeModel,
    ScriptedModel,
)
from solaceo_autonomous.campaign.sandbox import select_backend

DEFAULT_CAPS = {"proofwriter": {"paid_usd": "3.00", "modal_usd": "1.00"},
                "quixbugs": {"paid_usd": "3.00", "modal_usd": "2.00"},
                "planbench_world": {"paid_usd": "3.00", "modal_usd": "1.00"},
                "planbench_long": {"paid_usd": "3.00", "modal_usd": "2.00"},
                "planbench_research": {"paid_usd": "3.00", "modal_usd": "2.00"},
                "clutrr": {"paid_usd": "2.00", "modal_usd": "1.00"},
                "bbh_logic": {"paid_usd": "2.00", "modal_usd": "0.50"},
                "minif2f": {"paid_usd": "3.00", "modal_usd": "3.00"},
                "mmlu_pro_calibration": {"paid_usd": "3.00", "modal_usd": "0.50"},
                "bfcl": {"paid_usd": "3.00", "modal_usd": "1.00"},
                "chartqa": {"paid_usd": "3.00", "modal_usd": "0.50"},
                "arc_agi_2": {"paid_usd": "3.00", "modal_usd": "1.00"},
                "longmemeval": {"paid_usd": "1.00", "modal_usd": "0.50"}}
FENCE = re.compile(r"```python\n(.*?)\n```", re.DOTALL)


def scripted_response(prompt: str, schema: dict) -> dict:
    """Integration stand-in: fixed labels, a trivial formalization, or the program unchanged."""
    props = schema.get("properties", {})
    if "actions" in props:
        return {"actions": []}
    if "legal" in props:
        return {"legal": True}
    if "reached" in props:
        return {"reached": False}
    if "added" in props:
        return {"added": [], "deleted": []}
    if "plan" in props:
        return {"plan": []}
    if "calls" in props:
        return {"calls": []}
    if "confidence" in props:
        return {"reasoning": "integration stand-in", "answer": "A", "confidence": 0.5}
    if "keywords" in props:
        return {"keywords": [], "date_from": "", "date_to": ""}
    if "attempt_1" in props:
        return {"reasoning": "integration stand-in", "attempt_1": [[0]], "attempt_2": [[1]]}
    if {"reasoning", "program"} <= set(props):
        return {"reasoning": "integration stand-in", "program": "def transform(grid):\n    return grid\n"}
    if "expression" in props:
        return {"table": [], "expression": "", "answer": "Yes"}
    if "table" in props:
        return {"table": []}
    if {"reasoning", "answer"} <= set(props):
        return {"reasoning": "integration stand-in", "answer": "Yes"}
    if "proof" in props:
        return {"proof": "norm_num"}
    if "claim_json" in props:
        return {"answer": "Yes", "claim_json": "{}"}
    if set(props) == {"answer"}:
        return {"answer": "Yes"}
    if "chain" in props:
        return {"chain": ["mother"]}
    if "relation" in props:
        return {"relation": "mother"}
    if "label" in props:
        return {"label": "unknown"}
    if "facts" in props:
        return {"facts": ["x(a)"], "rules": [], "query": "x(a)"}
    program = FENCE.search(prompt).group(1)
    return {"diagnosis": "integration stand-in", "program": program} if "diagnosis" in props else {"program": program}


def context(args, manifest) -> runner.Context:
    if args.model == "claude":
        model = ClaudeModel.from_env_file(args.env)
    else:
        model = ScriptedModel(scripted_response)
    caps = {t: s["caps"] for t, s in manifest["tracks"].items()}
    budget = Budget.load(args.dir / "execution.json", caps)
    root = args.dir
    # Restore spend already recorded, so a resume cannot spend a cap twice. The spend ledger holds every
    # charge, including calls whose task crashed before its receipt; campaigns from before the ledger
    # existed only have receipts, so a track gets whichever record shows more spend.
    from decimal import Decimal

    from solaceo_autonomous.campaign.receipts import ReceiptStore
    ledger = budget.attach_ledger(root / "receipts" / runner.SPEND_LEDGER)
    for track in caps:
        spent = Decimal(0)
        for name in (f"{track}.jsonl", f"{track}.infra_retried.jsonl"):  # retried receipts still spent money
            path = root / "receipts" / name
            if path.exists():
                spent += sum((Decimal(r["resources"]["usd"]) for r in ReceiptStore(path).rows()), Decimal(0))
        missing = spent - ledger.get(track, {}).get("paid", Decimal(0))
        if missing > 0:
            budget.restore(track, missing, Decimal(0))
    return runner.Context(root=root, manifest=manifest, model=model, backend=select_backend(args.backend),
                          budget=budget, workers=args.workers, val_binary=args.val_binary)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("freeze", "run", "verify", "status", "retry-infra"))
    parser.add_argument("dir", type=Path)
    parser.add_argument("--name", default="campaign-1")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--research-registry", type=Path,
                        help="freeze: Stage C registry.json whose priors order the improvement rounds")
    parser.add_argument("--proofwriter-archive", type=Path)
    parser.add_argument("--original-manifest", type=Path,
                        default=Path(__file__).resolve().parents[1] / "docs/reports/phase10/proofwriter/manifest.json")
    parser.add_argument("--quixbugs-repo", type=Path)
    parser.add_argument("--clutrr-data", type=Path, help="CLUTRR_huggingface_dataset/gen_train234_test2to10")
    parser.add_argument("--bbh-data", type=Path, help="BIG-Bench-Hard bbh/ directory at the pinned commit")
    parser.add_argument("--minif2f-test", type=Path, help="miniF2F MiniF2F/Test.lean at the pinned revision")
    parser.add_argument("--bfcl-dir", type=Path, help="gorilla/berkeley-function-call-leaderboard at the pinned commit")
    parser.add_argument("--longmemeval-dir", type=Path, help="directory holding longmemeval_s_cleaned.json (pinned)")
    parser.add_argument("--arc-agi-2-dir", type=Path, help="ARC-AGI-2 checkout at the pinned commit")
    parser.add_argument("--chartqa-dir", type=Path, help="directory holding ChartQA's pinned test parquet")
    parser.add_argument("--mmlu-pro-dir", type=Path, help="directory holding MMLU-Pro's pinned test parquet")
    parser.add_argument("--planbench-repo", type=Path, help="LLMs-Planning checkout (PlanBench)")
    parser.add_argument("--val-binary", type=Path, help="VAL's Validate binary, built from a pinned checkout")
    parser.add_argument("--model", choices=("scripted", "claude"), default="scripted")
    parser.add_argument("--env", type=Path, default=Path("assistant/.env"))
    parser.add_argument("--backend", choices=("auto", "linux", "modal"), default="auto")
    parser.add_argument("--tracks", default="proofwriter,quixbugs")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--reason", help="retry-infra: why the owner approved the intervention")
    args = parser.parse_args()

    if args.action == "freeze":
        if args.seed is None:
            parser.error("freeze needs --seed")
        backend = select_backend(args.backend)
        with backend.session() if hasattr(backend, "session") else nullcontext():
            manifest = runner.freeze_campaign(
                args.dir, name=args.name, seed=args.seed, proofwriter_archive=args.proofwriter_archive,
                quixbugs_repo=args.quixbugs_repo, original_manifest=args.original_manifest,
                planbench_repo=args.planbench_repo, val_binary=args.val_binary, clutrr_dir=args.clutrr_data,
                extra_sources={k: v for k, v in (("bbh_dir", args.bbh_data),
                                                  ("minif2f_test_lean", args.minif2f_test),
                                                  ("mmlu_pro_dir", args.mmlu_pro_dir),
                                                  ("bfcl_dir", args.bfcl_dir),
                                                  ("chartqa_dir", args.chartqa_dir),
                                                  ("arc_agi_2_dir", args.arc_agi_2_dir),
                                                  ("longmemeval_dir", args.longmemeval_dir)) if v},
                run_job=lambda job: backend.run(job, 1800)[0], model_id="claude-haiku-5-5", track_caps=DEFAULT_CAPS,
                research_priors=read_json(args.research_registry)["priors"] if args.research_registry else None)
        print(json.dumps({"manifest": str(args.dir / "manifest.json"), "tracks": sorted(manifest["tracks"])}))
        return
    manifest = read_json(args.dir / "manifest.json")
    if args.action == "retry-infra":
        if not args.reason:
            parser.error("retry-infra needs --reason (an owner-approved intervention)")
        print(json.dumps([runner.retry_infra_failures(args.dir, t, reason=args.reason)
                          for t in args.tracks.split(",") if t in manifest["tracks"]], indent=2))
        return
    if args.action == "status":
        states = {t: read_json(p) for t in manifest["tracks"] if (p := args.dir / "state" / f"{t}.json").exists()}
        print(json.dumps({t: {k: s.get(k) for k in ("state", "stage", "reason", "frozen")} for t, s in states.items()},
                         indent=2))
        return
    ctx = context(args, manifest)
    with ctx.backend.session() if hasattr(ctx.backend, "session") else nullcontext():
        if args.action == "run":
            report = runner.run_campaign(ctx, [t for t in args.tracks.split(",") if t in manifest["tracks"]])
            print(json.dumps({t: {"state": e["state"], "rating": e["roadmap_rating"]}
                              for t, e in report["tracks"].items()}, indent=2))
        else:
            print(json.dumps(runner.verify_reproduction(ctx), indent=2))


if __name__ == "__main__":
    main()

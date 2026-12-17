"""Trial of the `network` claim mode on QUITE test-split items, against a direct-answer baseline.

    python benchmarks/external/quite/fetch.py                      # once: download and verify
    python scripts/quite_trial.py --n 60 --budget 0.25             # needs ANTHROPIC_API_KEY
    python scripts/quite_trial.py --dry-run --n 3                  # no model

Same model for both arms (claude-haiku-5-5). External, public data that may be in training
data. Prints one JSON report; writes a file only with --out.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from solaceo_autonomous import quite_adapter  # noqa: E402

DATA = ROOT / "benchmarks/external/quite/data/quite-corpus"
MANIFEST = json.loads((ROOT / "benchmarks/external/quite/manifest.json").read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--split", default="test")
    ap.add_argument("--budget", default="0.25")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--max-tokens", type=int, default=8000)
    ap.add_argument("--no-direct", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    items = quite_adapter.load_items(DATA, args.n, args.seed, args.split)
    if args.dry_run:
        print(json.dumps({"items": [(i["id"], i["target"]) for i in items],
                          "example_prompt": quite_adapter.claim_prompt_for(items[0])}, indent=1))
        return 0

    from solaceo_autonomous.planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider, _setting

    workers = max(1, min(args.workers, len(items)))
    share = (Decimal(args.budget) / workers).quantize(Decimal("0.0001"))
    if share < Decimal("0.01"):
        raise SystemExit("Budget too small for that many workers (each needs at least $0.01).")
    providers = [ClaudeCodingProvider(_setting("ANTHROPIC_API_KEY"), CHEAPEST_CLAUDE_MODEL, run_budget_usd=share)
                 for _ in range(workers)]

    def run_worker(w: int) -> list[dict]:
        p = providers[w]

        def call_claim(prompt: str) -> str:
            return p.complete_json_text(prompt, quite_adapter.API_SCHEMA, max_tokens=args.max_tokens)

        def call_direct(prompt: str) -> str:
            return p.complete_json_text(prompt, quite_adapter.DIRECT_SCHEMA, max_tokens=1500)

        out, consecutive = [], 0
        for item in items[w::workers]:
            if consecutive >= 5:
                out.append({"id": item["id"], "error": "skipped: worker stopped after 5 consecutive errors"})
                continue
            try:
                out.append(quite_adapter.solve_item(call_claim, None if args.no_direct else call_direct, item))
                consecutive = 0
            except Exception as error:  # budget cap, output limit or provider failure: record, go on
                consecutive += 1
                out.append({"id": item["id"], "error": f"{type(error).__name__}: {str(error)[:200]}"})
        return out

    with ThreadPoolExecutor(max_workers=workers) as pool:
        records = sorted((r for rs in pool.map(run_worker, range(workers)) for r in rs), key=lambda r: r["id"])
    results = [r for r in records if "error" not in r]
    report = {"model": CHEAPEST_CLAUDE_MODEL, "source": {"commit": MANIFEST["commit"], "status": MANIFEST["status"]},
              "split": args.split, "seed": args.seed, "n": args.n, "workers": workers,
              "tolerance": quite_adapter.TOLERANCE,
              "summary": quite_adapter.summarise(results) if results else None,
              "errors": [r for r in records if "error" in r], "rows": results,
              "spend": {"spent_usd": float(sum(p.spent_usd for p in providers)),
                        "input_tokens": sum(p.input_tokens for p in providers),
                        "output_tokens": sum(p.output_tokens for p in providers)}}
    text = json.dumps(report, indent=1)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

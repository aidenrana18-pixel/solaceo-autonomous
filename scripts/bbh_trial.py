"""Trial of the claim checker on a seeded sample of BIG-Bench Hard logic items, with Claude Haiku.

    python benchmarks/external/bbh/fetch.py                 # once: download and verify the data
    python scripts/bbh_trial.py --per-task 10 --budget 0.25 # needs ANTHROPIC_API_KEY, spends cents
    python scripts/bbh_trial.py --dry-run                   # no model: show the sample and one prompt

External, public data that may be in the model's training data; report scores with that caveat.
Prints one JSON report; writes a file only with --out.
"""
from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from solaceo_autonomous import bbh_adapter  # noqa: E402

DATA = ROOT / "benchmarks/external/bbh/data"
MANIFEST = json.loads((ROOT / "benchmarks/external/bbh/manifest.json").read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-task", type=int, default=10)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--tasks", nargs="*", default=sorted(bbh_adapter.TASKS))
    ap.add_argument("--budget", default="0.25")
    ap.add_argument("--max-tokens", type=int, default=3000)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    unknown = set(args.tasks) - set(bbh_adapter.TASKS)
    if unknown:
        raise SystemExit(f"Unknown tasks: {sorted(unknown)}")
    items = [it for t in args.tasks for it in bbh_adapter.load_items(DATA, t, args.per_task, args.seed)]
    if args.dry_run:
        print(json.dumps({"items": [(i["task"], i["index"], i["target"]) for i in items],
                          "example_prompt": bbh_adapter.build_prompt(items[0])}, indent=1))
        return 0

    from solaceo_autonomous.planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider, _setting

    provider = ClaudeCodingProvider(_setting("ANTHROPIC_API_KEY"), CHEAPEST_CLAUDE_MODEL,
                                    run_budget_usd=Decimal(args.budget))

    def call(prompt: str) -> str:
        return provider.complete_json_text(prompt, bbh_adapter.API_SCHEMA, max_tokens=args.max_tokens)

    results = []
    stopped = None
    for item in items:
        try:
            results.append(bbh_adapter.solve_item(call, item))
        except Exception as error:  # budget cap or provider failure: stop, report what we have
            stopped = f"{type(error).__name__}: {str(error)[:200]}"
            break
    report = {"model": CHEAPEST_CLAUDE_MODEL, "source": {"commit": MANIFEST["commit"], "status": MANIFEST["status"]},
              "seed": args.seed, "per_task": args.per_task, "stopped_early": stopped,
              "summary": bbh_adapter.summarise(results) if results else None,
              "per_item": [{"task": r["task"], "index": r["index"], "target": r["target"],
                            "attempts": [{k: a[k] for k in ("status", "reason", "answer", "answer_correct",
                                                             "claim_matches")} for a in r["attempts"]]}
                           for r in results],
              "spend": {"spent_usd": float(provider.spent_usd), "input_tokens": provider.input_tokens,
                        "output_tokens": provider.output_tokens}}
    text = json.dumps(report, indent=1)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

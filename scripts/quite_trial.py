"""Trial of the claim verifier on QUITE Bayesian-network problems, against a direct-answer baseline.

    QUITE_DATA_DIR=/path/to/quite/data python scripts/quite_trial.py --n 20 --workers 8 --budget 0.10

PAID: claude-haiku-5-5, up to 3 calls per item. QUITE is public (CC BY 4.0, cite Schrader
et al., EMNLP 2024) and may be in the model's training data. The data stays outside the
repo. Uses only networks of at most 7 nodes by default. Prints one JSON report.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from solaceo_autonomous import claim_prompt, quite_adapter  # noqa: E402

DIRECT_SCHEMA = {"type": "object", "properties": {"answer": {"type": "number"}}, "required": ["answer"]}
_BLANK = {"verified": False, "correct": False, "structure_ok": False}
MAX_CONSECUTIVE_ERRORS = 5


def _one(call_claim, call_direct, item, retries):
    row = {"network": item.network, "qe_id": item.qe_id, "gold": item.answer, "direct": False,
           "first": _BLANK, "final": _BLANK, "attempts": 0, "error": None}
    try:
        row["direct"] = quite_adapter.score_direct(item, call_direct(quite_adapter.direct_prompt(item)))
        result = claim_prompt.solve(call_claim, item.text, None, retries=retries)
        row["first"] = quite_adapter.score_claim(item, result["attempts"][0]["claim"])
        row["final"] = quite_adapter.score_claim(item, result["final"]["claim"])
        row["attempts"] = len(result["attempts"])
        row["final_reason"] = result["final"]["reason"][:160]
    except Exception as error:  # noqa: BLE001 - recorded per item, never fatal
        row["error"] = f"{type(error).__name__}: {str(error)[:120]}"
    return row


def run_trial(make_calls, items, workers=1, retries=1):
    local = threading.local()

    def work(item):
        if not hasattr(local, "calls"):
            local.calls = make_calls()
        return _one(*local.calls, item, retries)

    rows = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for start in range(0, len(items), max(1, workers)):
            rows.extend(pool.map(work, items[start:start + max(1, workers)]))
            tail = rows[-MAX_CONSECUTIVE_ERRORS:]
            if len(tail) == MAX_CONSECUTIVE_ERRORS and all(r["error"] for r in tail):
                break
    return {"summary": quite_adapter.summarise(rows), "rows": rows, "stopped_early": len(rows) < len(items)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=20)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--budget", default="0.10")
    args = parser.parse_args()
    data_dir = os.environ.get("QUITE_DATA_DIR")
    if not data_dir:
        raise SystemExit("Set QUITE_DATA_DIR to the directory holding the QUITE data/*.json files.")
    from solaceo_autonomous.planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider, _setting
    items = quite_adapter.load_items(data_dir, limit=args.n, seed=args.seed)
    workers = max(1, min(args.workers, 16))
    providers = []

    def make_calls():
        provider = ClaudeCodingProvider(_setting("ANTHROPIC_API_KEY"), CHEAPEST_CLAUDE_MODEL,
                                        run_budget_usd=max(Decimal("0.01"), Decimal(args.budget) / workers))
        providers.append(provider)
        return (lambda p: provider.complete_json_text(p, claim_prompt.API_SCHEMA, max_tokens=9000),
                lambda p: provider.complete_json_text(p, DIRECT_SCHEMA, max_tokens=1500))

    report = run_trial(make_calls, items, workers)
    report.update(model=CHEAPEST_CLAUDE_MODEL, seed=args.seed, n=args.n, spend={
        "spent_usd": float(sum(p.spent_usd for p in providers)),
        "input_tokens": sum(p.input_tokens for p in providers),
        "output_tokens": sum(p.output_tokens for p in providers)})
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

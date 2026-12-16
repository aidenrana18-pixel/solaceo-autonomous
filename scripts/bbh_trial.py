"""Trial of the claim verifier on BIG-Bench Hard logic items, against a no-verifier baseline.

    BBH_DATA_DIR=/path/to/bbh python scripts/bbh_trial.py --per-task 10 --budget 0.25

PAID: calls claude-haiku-5-5 (about 3 calls per item). Run it only with Aiden's go-ahead.
BBH is public and probably in the model's training data, so a good score here says little
about generalisation. The data directory is outside the repo and must stay there (canary
string). No sealed Solaceo sets are touched. Prints one JSON report; writes no files.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from solaceo_autonomous import bbh_adapter, claim_prompt  # noqa: E402

DIRECT_SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}


MAX_CONSECUTIVE_ERRORS = 5
_BLANK = {"verified": False, "correct": False}


def _one(call_claim, call_direct, item, retries: int) -> dict:
    row = {"task": item.task, "index": item.index, "direct": False, "first": _BLANK,
           "final": _BLANK, "attempts": 0, "error": None}
    try:
        row["direct"] = bbh_adapter.score_direct(item, call_direct(bbh_adapter.direct_prompt(item)))
        result = claim_prompt.solve(call_claim, bbh_adapter.problem_text(item), None, retries=retries)
        row["first"] = bbh_adapter.score_claim(item, result["attempts"][0]["claim"])
        row["final"] = bbh_adapter.score_claim(item, result["final"]["claim"])
        row["attempts"] = len(result["attempts"])
    except Exception as error:  # noqa: BLE001 - recorded per item, never fatal
        row["error"] = f"{type(error).__name__}: {str(error)[:120]}"
    return row


def run_trial_parallel(make_calls, items, workers: int = 8, retries: int = 1) -> dict:
    """Same report as run_trial, with `workers` items in flight at once.

    `make_calls()` returns a fresh (call_claim, call_direct) pair; each worker thread
    gets its own, so no client state is shared. Rows keep the order of `items`. If the
    first `MAX_CONSECUTIVE_ERRORS` items all fail, the rest are skipped.
    """
    import threading
    from concurrent.futures import ThreadPoolExecutor
    local = threading.local()

    def work(item):
        if not hasattr(local, "calls"):
            local.calls = make_calls()
        return _one(*local.calls, item, retries)

    rows = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, len(items), workers):
            batch = list(pool.map(work, items[start:start + workers]))
            rows.extend(batch)
            tail = rows[-MAX_CONSECUTIVE_ERRORS:]
            if len(tail) == MAX_CONSECUTIVE_ERRORS and all(r["error"] for r in tail):
                break
    return {"summary": bbh_adapter.summarise(rows), "rows": rows, "stopped_early": len(rows) < len(items)}


def run_trial(call_claim, call_direct, items, retries: int = 1) -> dict:
    """call_claim(prompt) and call_direct(prompt) return raw model JSON text.

    A failed call is recorded on that item (counted wrong, not hidden) and the run goes
    on; five failures in a row stop it, so a systematic fault cannot burn the budget.
    """
    rows, streak = [], 0
    for item in items:
        row = {"task": item.task, "index": item.index, "direct": False, "first": _BLANK,
               "final": _BLANK, "attempts": 0, "error": None}
        try:
            row["direct"] = bbh_adapter.score_direct(item, call_direct(bbh_adapter.direct_prompt(item)))
            result = claim_prompt.solve(call_claim, bbh_adapter.problem_text(item), None, retries=retries)
            row["first"] = bbh_adapter.score_claim(item, result["attempts"][0]["claim"])
            row["final"] = bbh_adapter.score_claim(item, result["final"]["claim"])
            row["attempts"] = len(result["attempts"])
            streak = 0
        except Exception as error:  # noqa: BLE001 - recorded per item, never fatal
            row["error"] = f"{type(error).__name__}: {str(error)[:120]}"
            streak += 1
        rows.append(row)
        if streak >= MAX_CONSECUTIVE_ERRORS:
            break
    return {"summary": bbh_adapter.summarise(rows), "rows": rows,
            "stopped_early": len(rows) < len(items)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-task", type=int, default=10)
    parser.add_argument("--budget", default="0.25")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--workers", type=int, default=1, help="items in flight at once (default 1)")
    args = parser.parse_args()
    data_dir = os.environ.get("BBH_DATA_DIR")
    if not data_dir:
        raise SystemExit("Set BBH_DATA_DIR to the directory holding the BBH task JSON files.")
    from solaceo_autonomous.planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider, _setting
    items = [i for task in bbh_adapter.TASKS
             for i in bbh_adapter.load_items(data_dir, task, limit=args.per_task, seed=args.seed)]
    workers = max(1, min(args.workers, 16))
    providers = []

    def make_calls():
        # Each worker gets its own client and an equal share of the dollar cap.
        provider = ClaudeCodingProvider(_setting("ANTHROPIC_API_KEY"), CHEAPEST_CLAUDE_MODEL,
                                        run_budget_usd=max(Decimal("0.01"), Decimal(args.budget) / workers))
        providers.append(provider)
        return (lambda p: provider.complete_json_text(p, claim_prompt.API_SCHEMA, max_tokens=1500),
                lambda p: provider.complete_json_text(p, DIRECT_SCHEMA, max_tokens=1500))

    if workers == 1:
        report = run_trial(*make_calls(), items)
    else:
        report = run_trial_parallel(make_calls, items, workers)
    spend = lambda: {"spent_usd": float(sum(p.spent_usd for p in providers)),  # noqa: E731
                     "input_tokens": sum(p.input_tokens for p in providers),
                     "output_tokens": sum(p.output_tokens for p in providers)}
    report.update(model=CHEAPEST_CLAUDE_MODEL, seed=args.seed, per_task=args.per_task,
                  spend=spend())
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

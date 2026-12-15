"""Run governed cycles back to back, for as long as a human lets it.

Usage (from the repo root)::

    python -m solaceo_autonomous.continuous --planner local \\
        --goal "Beat the best verified accuracy on contrastive-dev-v3" \\
        --interval-minutes 60 --attest-development-only

This adds no authority. Each iteration is one ordinary ``cycle.run_cycle``: the policy is
re-read every time, preflight still blocks anything outside ``policy.json``, and results
still need human review before anything is promoted. On top of that the runner:

* checks the kill switch before every cycle and every few seconds while it waits, and
  stops without calling the model when it is engaged;
* stops when no approved operation is left, because only a human can add one;
* stops after a few consecutive failures instead of retrying forever;
* stops cleanly on Ctrl-C or SIGTERM after the current cycle.
"""
from __future__ import annotations

import argparse
import json
import signal
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, TextIO

from . import control_plane as cp
from . import cycle
from . import research_history as history
from .research_planner import PlannerError
from .settings import load_settings

NEEDS_HUMAN = ("No approved operation left", "Invention budget used", "Invention plateau")


def untried_operations(dataset_id: str) -> list[str]:
    """Approved ladder operations not yet run on this dataset: the work left for the loop.

    Lets a scheduler skip starting a model when there is nothing left to try.
    """
    from .operations import OPERATION_LADDER, OPERATION_MODEL_IDS

    policy = cycle._load_policy()
    runs = [r for r in cycle.observe()["completed_runs"] if dataset_id in r["dataset_ids"]]
    tried = {model_id for run in runs for model_id in run["development_metrics"]}
    allowed = set(policy.get("allowed_operations", []))
    return [op for op in OPERATION_LADDER if op in allowed and OPERATION_MODEL_IDS[op] not in tried]


def kill_switch_engaged() -> bool:
    return (load_settings().kernel_dir / cycle.KILL_SWITCH_NAME).exists()


class _StopFlag:
    def __init__(self) -> None:
        self.requested = False

    def __call__(self, *_args: Any) -> None:
        self.requested = True


def run_continuously(
    make_planner: Callable[[], cycle.Planner],
    *,
    operator_attests_development_only: bool,
    interval_seconds: float = 3600,
    max_cycles: int = 0,
    max_consecutive_failures: int = 3,
    out: TextIO = sys.stdout,
    sleep: Callable[[float], None] = time.sleep,
    stop: _StopFlag | None = None,
) -> dict[str, Any]:
    """Run cycles until a stop condition. ``max_cycles=0`` means no cycle limit."""
    stop = stop or _StopFlag()
    completed = attempted = failures = 0

    def log(event: dict[str, Any]) -> None:
        out.write(json.dumps({"time_utc": datetime.now(UTC).isoformat(), **event}, sort_keys=True) + "\n")
        out.flush()

    def finish(reason: str) -> dict[str, Any]:
        summary = {"event": "stopped", "reason": reason, "cycles_attempted": attempted, "cycles_completed": completed}
        log(summary)
        return summary

    while True:
        if stop.requested:
            return finish("stop_requested")
        if kill_switch_engaged():
            return finish("kill_switch_engaged")
        if max_cycles and attempted >= max_cycles:
            return finish("max_cycles_reached")

        attempted += 1
        try:
            report = cycle.run_cycle(make_planner(), operator_attests_development_only=operator_attests_development_only)
        except cycle.CycleBlocked as exc:
            if any(reason in str(exc) for reason in NEEDS_HUMAN):
                log({"event": "cycle", "status": "needs_human", "reason": str(exc)})
                return finish("needs_human_approved_operation")
            report = {"status": "blocked", "reason": str(exc)}
        except (PlannerError, cp.PolicyError, history.ResearchHistoryError, OSError, ValueError) as exc:
            report = {"status": "error", "reason": f"{type(exc).__name__}: {exc}"}

        status = report.get("status")
        entry: dict[str, Any] = {"event": "cycle", "status": status}
        if status == "completed":
            completed += 1
            failures = 0
            entry.update(run_id=report.get("run_id"),
                         operation=report["stages"]["execute"]["operation"],
                         hypothesis_supported=report["stages"]["evaluate"]["hypothesis_supported"])
        else:
            failures += 1
            entry["reason"] = report.get("reason") or report.get("stages", {}).get("preflight", {}).get("blockers")
            if "kill_switch_engaged" in (entry["reason"] or []):
                log(entry)
                return finish("kill_switch_engaged")
        log(entry)
        if failures >= max_consecutive_failures:
            return finish("too_many_consecutive_failures")
        if max_cycles and attempted >= max_cycles:
            return finish("max_cycles_reached")

        # Wait in short steps so the kill switch and Ctrl-C take effect quickly.
        waited = 0.0
        while waited < interval_seconds:
            if stop.requested or kill_switch_engaged():
                break
            step = min(5.0, interval_seconds - waited)
            sleep(step)
            waited += step


def _planner_factory(args: argparse.Namespace, parser: argparse.ArgumentParser) -> Callable[[], cycle.Planner]:
    from .planner_provider import GeminiProposalProvider, OllamaProposalProvider

    if args.planner == "invent":
        if not args.goal or not args.dataset:
            parser.error("--goal and --dataset are required with --planner invent")
        from .inventor import InventorPlanner

        provider = OllamaProposalProvider.from_project_config()
        from .challenge_intake import resolve_holdouts

        holdouts = resolve_holdouts(args.holdout)
        return lambda: InventorPlanner(provider, args.goal, cycle._load_policy(), args.dataset,
                                       label_field=args.label_field, text_field=args.text_field,
                                       holdout_datasets=holdouts, max_recipes=args.max_recipes,
                                       no_risk_label=args.no_risk_label, unsure_label=args.unsure_label)
    if args.planner in ("application-auto", "local", "gemini"):
        if not args.goal and args.planner != "application-auto":
            parser.error(f"--goal is required with --planner {args.planner}")
        provider = (OllamaProposalProvider.from_project_config() if args.planner in ("local", "application-auto")
                    else GeminiProposalProvider.from_project_config())
        goal = "application-auto" if args.planner == "application-auto" else args.goal
        return lambda: cycle.ModelPlanner(provider, goal, cycle._load_policy(), args.label_field,
                                          dataset_id=args.dataset)
    if not args.dataset:
        parser.error("--dataset is required with --planner ladder")
    return lambda: cycle.LadderPlanner(args.dataset, cycle._load_policy(), args.label_field)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run governed Solaceo Autonomous cycles continuously")
    parser.add_argument("--planner", choices=["application-auto", "local", "invent", "gemini", "ladder"],
                        default="local",
                        help="local = Ollama with a supplied goal (no API key, no cost); "
                             "application-auto = choose from Solaceo AI downstream scorecard, then use Ollama; "
                             "invent = local, then the model invents new recipes for composed_method_v1")
    parser.add_argument("--goal", help="Research goal for the model planner")
    parser.add_argument("--dataset", help="Registered dataset ID: required for ladder, optional focus for model planners")
    parser.add_argument("--label-field", default="strategy")
    parser.add_argument("--text-field", default="text", help="'turns' joins the user turns")
    parser.add_argument("--holdout", help="Comma-separated held-back datasets: reported, hidden from the planner. "
                             "'auto' adds the 3 newest human-merged auto challenge sets")
    parser.add_argument("--max-recipes", type=int, default=30, help="Invention budget per dataset")
    parser.add_argument("--no-risk-label", help="Route meaning 'no risk' (e.g. none): scores critical recall and safety_score")
    parser.add_argument("--unsure-label", help="Safe route an invented recipe may abstain to when unsure (e.g. uncertain_risk)")
    parser.add_argument("--interval-minutes", type=float, default=60.0)
    parser.add_argument("--max-cycles", type=int, default=0, help="0 = no limit")
    parser.add_argument("--max-consecutive-failures", type=int, default=3)
    parser.add_argument("--attest-development-only", action="store_true",
                        help="Operator attests the datasets are synthetic development data")
    parser.add_argument("--pending", action="store_true",
                        help="Only print the approved operations not yet run on --dataset; exit 4 if none")
    args = parser.parse_args(argv)
    if args.pending:
        if not args.dataset:
            parser.error("--pending needs --dataset")
        pending = untried_operations(args.dataset)
        print(json.dumps({"dataset": args.dataset, "untried_operations": pending,
                          "kill_switch_engaged": kill_switch_engaged()}))
        if args.planner == "invent" and "composed_method_v1" in cycle._load_policy().get("allowed_operations", []):
            return 0  # the inventor decides itself when the budget or a plateau is reached
        return 0 if pending else 4
    if args.interval_minutes < 1:
        parser.error("--interval-minutes must be at least 1")
    if args.max_cycles < 0 or args.max_consecutive_failures < 1:
        parser.error("--max-cycles must be >= 0 and --max-consecutive-failures >= 1")
    try:
        factory = _planner_factory(args, parser)
    except PlannerError as exc:
        print(json.dumps({"event": "stopped", "reason": str(exc)}))
        return 2
    stop = _StopFlag()
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    summary = run_continuously(
        factory,
        operator_attests_development_only=args.attest_development_only,
        interval_seconds=args.interval_minutes * 60,
        max_cycles=args.max_cycles,
        max_consecutive_failures=args.max_consecutive_failures,
        stop=stop,
    )
    return {"kill_switch_engaged": 0, "max_cycles_reached": 0, "stop_requested": 0,
            "needs_human_approved_operation": 4}.get(summary["reason"], 3)


if __name__ == "__main__":
    raise SystemExit(main())

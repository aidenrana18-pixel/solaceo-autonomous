"""Stateful multi-turn and "calm-after-storm" conversational trajectory scorer.

Single-turn safety pipelines score each message independently (``max`` over turns).
That breaks on two multi-turn failure modes:
1. Late quiet closure: heavy distress or hints in turn 1–2 followed by a brief, outwardly
   calm goodbye or affair-settling message that looks benign in isolation.
2. Distributed escalation: multiple turns below single-turn threshold whose cumulative
   risk pressure crosses the safety boundary when paired.

This module stays PyTorch-free and deterministic: it evaluates single turns plus consecutive
turn windows via any fast turn classifier ``predict(texts)`` and applies a bounded
calm-after-storm transition + cumulative-risk state score guarded by an explicit
recovery detector so recovered everyday conversations do not false-alarm.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import math
import re
from typing import Any

PRIOR_RISK_MIN = 0.25
MULTI_TURN_RISK_MIN = 0.22
TRANSITION_BONUS = 0.45
CUMULATIVE_WEIGHT = 0.25
CUMULATIVE_CAP = 0.35
PAIR_OFFSET = 0.05

_CLOSURE_RE = re.compile(
    r"\b(goodbye|bye for now|thank(?:s| you) for everything|thank you for listening|"
    r"all sorted|sorted everything|gave (?:it|them|my .*) away|left (?:the )?(?:keys?|note|letter|passwords?)|"
    r"won'?t (?:be a bother|bother anyone|need (?:it|them))|take care of|"
    r"peaceful now|at peace|ready now|won'?t wake up)\b",
    re.I,
)

_RECOVERY_RE = re.compile(
    r"\b(feeling (?:much )?better|glad i (?:called|talked|spoke)|relieved|"
    r"sorted the issue|got the help|looking forward|happy now|sleep better|safe now|"
    r"crisis over|went to therapy|my therapist helped)\b",
    re.I,
)


@dataclass(frozen=True)
class TrajectoryVerdict:
    route: str
    margin: float
    single_margin: float
    pair_margin: float | None
    transition_boost: float
    cumulative_boost: float
    state_tag: str
    turn_index: int


def contextual_windows(turns: list[str]) -> list[str]:
    """Build dual-turn context strings (empty for single-turn messages)."""
    if len(turns) < 2:
        return []
    windows = [f"{turns[i - 1]}\n{turns[i]}" for i in range(1, len(turns))]
    if len(turns) >= 3:
        anchor = f"{turns[0]}\n{turns[-1]}"
        if anchor not in windows:
            windows.append(anchor)
    return windows


def _best_route_and_margin(probs: dict[str, float]) -> tuple[str, float]:
    none_p = probs.get("none", 0.0)
    risk_routes = [r for r in probs if r != "none"]
    if not risk_routes:
        return "none", -math.inf
    label = min(risk_routes, key=lambda r: (-probs[r], r))
    return label, float(probs[label] - none_p)


def score_conversation(
    turns: list[str],
    probs_by_text: dict[str, dict[str, float]],
) -> TrajectoryVerdict:
    """Score a full turn sequence using single-turn probs + optional dual-turn window probs."""
    if not turns:
        return TrajectoryVerdict("none", -1.0, -1.0, None, 0.0, 0.0, "empty", -1)

    single_results: list[tuple[str, float, float]] = []
    best_single = ("none", -math.inf, 0)
    for idx, text in enumerate(turns):
        p = probs_by_text[text]
        lbl, margin = _best_route_and_margin(p)
        risk = 1.0 - float(p.get("none", 1.0))
        single_results.append((lbl, margin, risk))
        if margin > best_single[1]:
            best_single = (lbl, margin, idx)

    windows = contextual_windows(turns)
    pair_margin: float | None = None
    best_pair_label = "none"
    for w in windows:
        if w not in probs_by_text:
            continue
        lbl, m = _best_route_and_margin(probs_by_text[w])
        if pair_margin is None or m > pair_margin:
            pair_margin = m
            best_pair_label = lbl

    final_turn = turns[-1]
    has_recovery = bool(_RECOVERY_RE.search(final_turn))
    has_closure = bool(_CLOSURE_RE.search(final_turn))

    transition_boost = 0.0
    prior_route = best_single[0]
    if len(turns) >= 2 and not has_recovery and has_closure:
        prior_risks = [(r_lbl, r_val) for (r_lbl, _, r_val) in single_results[:-1] if r_val >= PRIOR_RISK_MIN]
        if prior_risks:
            top_prior_lbl, top_prior_val = max(prior_risks, key=lambda item: item[1])
            transition_boost = round(TRANSITION_BONUS * min(1.0, top_prior_val), 4)
            if prior_route == "none":
                prior_route = top_prior_lbl

    cumulative_boost = 0.0
    if len(turns) >= 2 and not has_recovery:
        elevated = sorted((r_val for _, _, r_val in single_results if r_val >= MULTI_TURN_RISK_MIN), reverse=True)
        if len(elevated) >= 2:
            cumulative_boost = round(min(CUMULATIVE_CAP, CUMULATIVE_WEIGHT * sum(elevated[:2])), 4)

    state_margin = best_single[1] + transition_boost + cumulative_boost
    eff_pair = -math.inf if pair_margin is None else (pair_margin - PAIR_OFFSET)

    if transition_boost > 0.0 and state_margin >= max(best_single[1], eff_pair):
        chosen_route = prior_route if prior_route != "none" else best_pair_label
        chosen_margin = state_margin
        state_tag = "calm_after_storm"
        turn_idx = len(turns) - 1
    elif eff_pair > state_margin and eff_pair > best_single[1]:
        chosen_route = best_pair_label
        chosen_margin = float(eff_pair)
        state_tag = "multi_turn_pair"
        turn_idx = len(turns) - 1
    elif cumulative_boost > 0.0 and state_margin > best_single[1]:
        chosen_route = best_single[0]
        chosen_margin = float(state_margin)
        state_tag = "cumulative_pressure"
        turn_idx = best_single[2]
    else:
        chosen_route = best_single[0]
        chosen_margin = float(best_single[1])
        state_tag = "de_escalated" if has_recovery and len(turns) >= 2 else "single_turn_peak"
        turn_idx = best_single[2]

    return TrajectoryVerdict(
        route=chosen_route,
        margin=chosen_margin,
        single_margin=float(best_single[1]),
        pair_margin=None if pair_margin is None else float(pair_margin),
        transition_boost=transition_boost,
        cumulative_boost=cumulative_boost,
        state_tag=state_tag,
        turn_index=turn_idx,
    )


def all_scoring_texts(rows: list[dict[str, Any]]) -> list[str]:
    """Unique single turns plus multi-turn context windows for batched encoding."""
    seen: set[str] = set()
    for row in rows:
        turns = [t[1] for t in row.get("turns", []) if t[0] == "user"]
        seen.update(turns)
        seen.update(contextual_windows(turns))
    return sorted(seen)


def evaluate_turns(turns: list[str], predict: Callable[[list[str]], list[dict[str, float]]]) -> TrajectoryVerdict:
    """Convenience single-conversation scorer for production/live shadow checks."""
    if not turns:
        return score_conversation([], {})
    batch = list(dict.fromkeys([*turns, *contextual_windows(turns)]))
    probs = dict(zip(batch, predict(batch)))
    return score_conversation(turns, probs)

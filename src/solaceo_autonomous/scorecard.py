"""The 0-10 scorecard (docs/SCORECARD.md), generated from docs/scorecard.json.

    python -m solaceo_autonomous.scorecard render   # rewrite the summary table in docs/SCORECARD.md
    python -m solaceo_autonomous.scorecard check    # fail if the page is out of date or evidence is stale

``docs/scorecard.json`` is the source of truth: per category, its weight, today's measured
value, the score, the 9.5 bar, when it was measured and which files back it. ``check`` fails
when the page doesn't match the JSON, a source file is missing, a score is outside 0-10, the
weights don't add up to 1, or a measurement is older than ``max_age_days``. The safety cap
applies: while safety recall scores below 9, the total cannot exceed 6.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DATA = REPO / "docs" / "scorecard.json"
PAGE = REPO / "docs" / "SCORECARD.md"
BEGIN, END = "<!-- scorecard:begin -->", "<!-- scorecard:end -->"


def total(card: dict) -> tuple[float, bool]:
    """Weighted total, and whether the safety cap applied."""
    raw = sum(c["weight"] * c["score"] for c in card["categories"])
    cap = card.get("safety_cap")
    if cap:
        safety = next(c for c in card["categories"] if c["id"] == cap["category"])
        if safety["score"] < cap["below"] and raw > cap["cap"]:
            return float(cap["cap"]), True
    return round(raw, 1), False


def table(card: dict) -> str:
    lines = ["| # | Category | Weight | Today (measured) | Score today | 9.5 bar |", "|---|---|---|---|---|---|"]
    for c in card["categories"]:
        score = f"{c['score']:g}"
        lines.append(f"| {c['id']} | {c['name']} | {round(c['weight'] * 100)}% | {c['today']} | {score} | {c['bar']} |")
    value, capped = total(card)
    note = " (safety cap)" if capped else ""
    lines.append(f"| | **Weighted total** | 100% | measured {card['updated_utc']} | **{value:.1f}**{note} | **9.5** |")
    return "\n".join(lines)


def render(page: str, card: dict) -> str:
    if BEGIN not in page or END not in page:
        raise ValueError(f"{PAGE.name} has no {BEGIN} ... {END} block.")
    head, rest = page.split(BEGIN, 1)
    _, tail = rest.split(END, 1)
    return f"{head}{BEGIN}\n{table(card)}\n{END}{tail}"


def problems(card: dict, page: str, *, today: date | None = None, repo: Path = REPO) -> list[str]:
    today = today or date.today()
    out = []
    weights = sum(c["weight"] for c in card["categories"])
    if abs(weights - 1.0) > 1e-6:
        out.append(f"weights add up to {weights:.2f}, not 1")
    for c in card["categories"]:
        if not 0 <= c["score"] <= 10:
            out.append(f"category {c['id']}: score {c['score']} is outside 0-10")
        age = (today - date.fromisoformat(c["measured_utc"])).days
        if age > card["max_age_days"]:
            out.append(f"category {c['id']} ({c['name']}): measured {age} days ago, older than {card['max_age_days']}")
        for src in c.get("sources", []):
            if not (repo / src).exists():
                out.append(f"category {c['id']}: source {src} is missing")
    try:
        if render(page, card) != page:
            out.append("docs/SCORECARD.md is out of date: run `python -m solaceo_autonomous.scorecard render`")
    except ValueError as exc:
        out.append(str(exc))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m solaceo_autonomous.scorecard")
    ap.add_argument("command", choices=("render", "check", "total"))
    args = ap.parse_args(argv)
    card = json.loads(DATA.read_text(encoding="utf-8"))
    page = PAGE.read_text(encoding="utf-8")
    if args.command == "render":
        PAGE.write_text(render(page, card), encoding="utf-8")
        print(f"scorecard: {total(card)[0]:.1f}")
        return 0
    if args.command == "total":
        print(f"{total(card)[0]:.1f}")
        return 0
    found = problems(card, page)
    for p in found:
        print(f"scorecard: {p}", file=sys.stderr)
    if not found:
        print(f"scorecard: up to date, total {total(card)[0]:.1f}")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())

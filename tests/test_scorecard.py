import json
from datetime import date

import pytest

from solaceo_autonomous import scorecard as sc


def _card(scores=(5, 5), measured="2026-12-12", sources=()):
    return {"updated_utc": measured, "max_age_days": 7, "safety_cap": {"category": 1, "below": 9, "cap": 6},
            "categories": [{"id": i + 1, "name": f"c{i + 1}", "weight": 0.5, "today": "x", "score": s, "bar": "y",
                            "measured_utc": measured, "sources": list(sources)} for i, s in enumerate(scores)]}


def _page(card):
    return sc.render(f"intro\n{sc.BEGIN}\nold\n{sc.END}\noutro\n", card)


def test_weighted_total():
    assert sc.total(_card((4, 8))) == (6.0, False)


def test_safety_cap_holds_the_total_down():
    assert sc.total(_card((8, 10))) == (6.0, True)
    assert sc.total(_card((9, 10))) == (9.5, False)


def test_render_replaces_only_the_block():
    page = _page(_card())
    assert page.startswith("intro\n") and page.endswith("outro\n") and "old" not in page
    assert "**5.0**" in page


def test_check_passes_on_a_fresh_page(tmp_path):
    card = _card()
    assert sc.problems(card, _page(card), today=date(2026, 12, 13), repo=tmp_path) == []


def test_check_flags_stale_missing_and_out_of_date(tmp_path):
    card = _card(sources=["docs/missing.md"])
    page = _page(card)
    card["categories"][0]["score"] = 11
    found = sc.problems(card, page, today=date(2026, 12, 30), repo=tmp_path)
    assert any("older than 7" in p for p in found)
    assert any("missing.md is missing" in p for p in found)
    assert any("outside 0-10" in p for p in found)
    assert any("out of date" in p for p in found)


def test_weights_must_add_up():
    card = _card()
    card["categories"][0]["weight"] = 0.2
    assert any("weights" in p for p in sc.problems(card, _page(card), today=date(2026, 12, 12)))


def test_page_without_markers_is_reported():
    assert any("no " in p for p in sc.problems(_card(), "no markers", today=date(2026, 12, 12)))


def test_the_repository_page_matches_its_json():
    card = json.loads(sc.DATA.read_text(encoding="utf-8"))
    assert sc.render(sc.PAGE.read_text(encoding="utf-8"), card) == sc.PAGE.read_text(encoding="utf-8")
    assert all((sc.REPO / s).exists() for c in card["categories"] for s in c["sources"])

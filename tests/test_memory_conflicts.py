"""Facts that change, clash or agree: the wording rules and how the memory store applies them."""
from __future__ import annotations

import itertools
from datetime import datetime, timedelta, timezone

import pytest

from solaceo_autonomous import grounded_memory as gm
from solaceo_autonomous import memory_conflicts as mc
from solaceo_autonomous import memory_controls

NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)


def day(n: int) -> str:
    return (NOW - timedelta(days=100 - n)).isoformat()


def remember(path, claim, *, topic="service/port", source="note", **kw):
    return gm.record_memory(**{"kind": "fact", "topic_key": topic, "claim": claim, "provenance": source,
                               "memory_path": path, "now": NOW, **kw})


def recall(path, query="", **kw):
    return gm.retrieve_memories(query, memory_path=path, **{"now": NOW, **kw})


@pytest.mark.parametrize("a, b", [
    ("Router latency is 120ms.", "Router latency is 450ms."),
    ("Router latency is 120 ms on the T4.", "Router latency is 450 ms on the T4."),
    ("The safety gate is enabled.", "The safety gate is disabled."),
    ("The loop runs on Modal.", "The loop does not run on Modal."),
    ("The baseline scored 5/6 on hard-dev.", "The baseline scored 6/6 on hard-dev."),
    ("budget=25", "budget = 30"),
    ("Alice works at Harvard University.", "Alice works at Yale University."),
    ("The song was performed by The Clash.", "The song was performed by The Game."),
])
def test_two_values_for_one_thing_are_noticed(a, b):
    assert mc.same_slot(a, b) and mc.same_slot(b, a)


@pytest.mark.parametrize("a, b", [
    ("Router latency is 120ms.", "router latency is 120ms"),
    ("Run 3 scored 5 on dev.", "Run 4 scored 6 on dev."),
    ("Run 3 scored 5 on dev.", "Run 4 scored 5 on dev."),
    ("The capital of France is Paris.", "The capital of Spain is Madrid."),
    ("The capital of France is Paris.", "The capital of France is Paris now."),
    ("Carl Sagan is a scientist.", "Carl Jung is a scientist."),
    ("Carl Sagan is married to Ann.", "Carl Sagan is a citizen of the USA."),
    ("Latency is 120ms on CPU.", "Latency is 450ms on GPU."),
    ("Alice met Bob in Paris.", "Alice met Carl in Paris."),
    ("It is red.", "It is blue."),
    ("The plan is " + "very " * 9 + "long", "The plan is short"),
    ("The value is what it was.", "The value is large."),
    ("The team is in Sydney.", "The team is large."),
])
def test_different_things_and_extra_detail_are_left_alone(a, b):
    assert not mc.same_slot(a, b) and not mc.same_slot(b, a)


def test_the_later_observation_wins_whatever_the_arrival_order(tmp_path):
    sightings = [("Port is 80.", 1), ("Port is 81.", 2), ("Port is 82.", 3)]
    for i, order in enumerate(itertools.permutations(sightings)):
        path = tmp_path / f"{i}.jsonl"
        for claim, n in order:
            remember(path, claim, observed_utc=day(n))
        found = recall(path)
        assert [e["claim"] for e in found["entries"]] == ["Port is 82."]
        assert not found["has_conflicts"] and found["stale_rejected"] == 2
        history = {e["claim"]: e["status"] for e in recall(path, include_stale=True)["entries"]}
        assert history == {"Port is 80.": "superseded", "Port is 81.": "superseded", "Port is 82.": "active"}


def test_importing_an_old_sighting_again_adds_nothing(tmp_path):
    path = tmp_path / "m.jsonl"
    old = remember(path, "Port is 80.", observed_utc=day(1))
    remember(path, "Port is 81.", observed_utc=day(2))
    before = path.read_bytes()
    assert remember(path, "Port is 80.", observed_utc=day(1))["memory_id"] == old["memory_id"]
    assert path.read_bytes() == before


def test_a_value_that_changes_back_is_current_again(tmp_path):
    path = tmp_path / "m.jsonl"
    remember(path, "Port is 80.", observed_utc=day(1))
    remember(path, "Port is 80.", observed_utc=day(5))  # same source, seen again
    remember(path, "Port is 81.", observed_utc=day(3))  # late news of a change in between
    assert {e["claim"] for e in recall(path)["entries"]} == {"Port is 80."}


@pytest.mark.parametrize("old, new", [
    ({"observed_utc": day(1)}, {"observed_utc": day(1)}),  # same moment
    ({}, {}),  # nobody said when
    ({"observed_utc": day(1)}, {}),
    ({"observed_utc": day(1)}, {"observed_utc": day(2), "confidence": 0.3}),  # a weak claim replaces nothing
    ({"observed_utc": day(1)}, {"observed_utc": day(2), "expires_utc": "2027-06-01T00:00:00+00:00"}),
    ({"observed_utc": day(1)}, {"observed_utc": day(2), "kind": "decision"}),
    ({"observed_utc": day(1), "kind": "skill"}, {"observed_utc": day(2), "kind": "skill"}),
])
def test_without_a_sound_later_date_the_clash_stays_visible(tmp_path, old, new):
    path = tmp_path / "m.jsonl"
    remember(path, "Port is 80.", **old)
    remember(path, "Port is 81.", **new)
    found = recall(path)
    assert found["has_conflicts"] and found["count"] == 2


def test_a_dated_update_settles_an_earlier_clash(tmp_path):
    path = tmp_path / "m.jsonl"
    remember(path, "Port is 80.", observed_utc=day(1))
    remember(path, "Port is 81.", observed_utc=day(1))
    assert recall(path)["has_conflicts"]
    remember(path, "Port is 82.", observed_utc=day(2))
    assert [(e["claim"], e["effective_status"]) for e in recall(path)["entries"]] == [("Port is 82.", "active")]


def test_two_sources_that_agree_are_not_a_conflict(tmp_path):
    path = tmp_path / "m.jsonl"
    remember(path, "Port is 80.", source="planner")
    remember(path, "port is  80", source="critic")
    found = recall(path)
    assert found["count"] == 2 and not found["has_conflicts"]
    third = remember(path, "Port is 81.", source="other")
    assert len(third["conflicts_with"]) == 2 and recall(path)["count"] == 3


def test_a_conflict_ends_when_the_other_side_expires(tmp_path):
    path = tmp_path / "m.jsonl"
    remember(path, "The desk is open.")
    remember(path, "The desk is closed.", expires_utc=(NOW + timedelta(days=1)).isoformat())
    assert recall(path)["has_conflicts"]
    later = recall(path, now=NOW + timedelta(days=2), active_only=True)
    assert [e["claim"] for e in later["entries"]] == ["The desk is open."] and not later["has_conflicts"]


def test_clashes_across_topics_are_flagged_and_reordered_but_not_stored(tmp_path):
    path = tmp_path / "m.jsonl"
    remember(path, "Router latency is 300ms.", topic="notes/b", observed_utc=day(2))
    remember(path, "Router latency is 120ms.", topic="notes/a", observed_utc=day(1))
    newest = remember(path, "Router latency is 450ms.", topic="notes/c", observed_utc=day(3))
    before = path.read_bytes()
    found = recall(path, "router latency")
    assert [e["claim"].split()[-1] for e in found["entries"]] == ["450ms.", "300ms.", "120ms."]
    assert len(found["possible_conflicts"]) == 3 and not found["has_conflicts"]
    assert path.read_bytes() == before
    only = recall(path, "router latency", limit=1)
    assert only["entries"][0]["memory_id"] == newest["memory_id"] and len(only["possible_conflicts"]) == 2


def test_an_undated_clash_across_topics_has_no_winner(tmp_path):
    path = tmp_path / "m.jsonl"
    remember(path, "Router latency is 120ms.", topic="notes/a")
    remember(path, "Router latency is 450ms.", topic="notes/b")
    assert [p["current"] for p in recall(path, "router latency")["possible_conflicts"]] == [None]


def test_future_dates_are_refused_and_corrections_keep_the_date(tmp_path):
    path = tmp_path / "m.jsonl"
    with pytest.raises(gm.GroundedMemoryError, match="future"):
        remember(path, "Port is 80.", observed_utc=(NOW + timedelta(days=1)).isoformat())
    first = remember(path, "Port is 80.", observed_utc=day(1))
    memory_controls.correct(first["memory_id"], claim="Port is 8080.", provenance="typo", memory_path=path)
    assert recall(path)["entries"][0]["observed_utc"] == first["observed_utc"]

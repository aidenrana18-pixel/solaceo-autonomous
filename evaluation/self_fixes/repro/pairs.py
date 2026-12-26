"""Request pairs that differ by one constraint (phase 2, sets already used): an unrelated check for changes to the request reader."""
from __future__ import annotations

from typing import Any

MODULE = "request_reader"


def answer(ask: dict[str, Any]) -> str:
    from datetime import UTC, datetime

    from solaceo_autonomous import request_reader as rr
    space = ask["space"]
    members = {k: tuple(t for t, about in space["things"].items() if about["kind"] == k) for k in space["kinds"]}
    vocab = rr.Vocabulary(
        things={t: tuple(about["names"]) for t, about in space["things"].items()}, places={}, messages=False, audience=(),
        acts=tuple(rr.Act(n, tuple(a["verbs"]), a["thing"], tuple(a.get("by", ())), tuple(a.get("also", ())),
                          (a["gives"],) if "gives" in a else ()) for n, a in space["actions"].items()),
        kinds={w: members[k] for k, words in space["kinds"].items() for w in words},
        outcomes={o: tuple(w) for o, w in space["outcomes"].items()},
        gauges={n: rr.Gauge(tuple(c["names"]), tuple(c["values"]) if len(c["values"]) > 1 else (),
                            c["values"][0] if len(c["values"]) == 1 else "", c.get("after", "")) for n, c in space["checks"].items()})
    got = rr.read(ask["text"], vocab, now=datetime.fromisoformat(space["clock"]).replace(tzinfo=UTC))
    if got.request is None:
        return ""
    r = got.request
    return repr((sorted(map(str, r.goal)), [str(x) for x in r.steps], sorted(str(x) for x in r.never), r.message))


def first(case: dict[str, Any]) -> dict[str, Any]:
    return {"space": case["space"], "text": case["a"]}


def step(case: dict[str, Any], ask: dict[str, Any], got: dict[str, Any]) -> str | dict[str, Any]:
    """Both readings, joined. Empty: it asks."""
    reading = got.get("ok", "crash")
    return {**ask, "text": case["b"], "found": reading} if "found" not in ask else f"{ask['found']}\n{reading}"

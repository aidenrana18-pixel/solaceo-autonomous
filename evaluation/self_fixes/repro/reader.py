"""Plain requests by crowd workers (ALFRED) for the request reader: how to repeat a recorded failure."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

MODULE = "request_reader"


# ---- in the worker, with the code under test
@lru_cache(maxsize=64)
def _vocabulary(folder: str, objects: tuple[str, ...], site: str) -> Any:
    import json

    import household
    return household.vocabulary(json.loads(Path(folder, f"{site}.json").read_text()), {"objects": objects})


def answer(ask: dict[str, Any]) -> dict[str, Any]:
    from solaceo_autonomous import request_reader as rr
    got = rr.read(ask["text"], _vocabulary(str(Path(__file__).parent), tuple(ask["objects"]), ask.get("site", "names")), answers=ask.get("answers") or {})
    if got.request is None:
        return {"phrase": got.phrase, "options": list(got.options)}
    limits = [str(x) for x in (*got.request.steps, *got.request.never)]
    return {"goal": sorted(" ".join([a[0], *(x.split("#")[0] for x in a[1:])]) for a in got.request.goal), "limits": limits}


# ---- outside it, with the case
def first(case: dict[str, Any]) -> dict[str, Any]:
    return {"text": case["text"], "objects": case["objects"], "site": case.get("site", "names")}  # which collection's names for things


def step(case: dict[str, Any], ask: dict[str, Any], got: dict[str, Any]) -> str | dict[str, Any]:
    """The verdict, or the next thing to ask: a person answers with the names in the record, three times at most."""
    if "crash" in got:
        return "wrong"
    reply = got["ok"]
    if "goal" in reply:
        return "right" if reply["goal"] == case["wanted"] else "wrong"
    answers = dict(ask.get("answers") or {})
    kinds = {x for atom in case["wanted"] for x in atom.split()[1:]}
    meant = [o for o in reply["options"] if o.split("#")[0] in kinds]
    if not reply["phrase"] or not meant or reply["phrase"] in answers or len(answers) == 3:
        return "asked"
    return {**ask, "answers": {**answers, reply["phrase"]: meant[0]}}

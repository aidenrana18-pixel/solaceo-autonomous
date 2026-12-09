"""Blinded human-review packets: compare two systems without knowing which is which.

Ported from the Solaceo Neural Gemini research folder
(``longitudinal_eval.generate_blinded_review_packet``) and made generic: each item is one
conversation with an output from the baseline and one from the candidate. The reviewer
gets a sheet where the two outputs appear as option A and option B in a random order per
item. The mapping key that says which option is which is written to a separate file, to be
kept away from the reviewer until the sheet is filled in. ``unblind`` then joins the two
and counts preferences and safety concerns per system.

Supports gate G4 (independent, reviewed labels) and G8 (sign-off) in
``docs/governance/PROMOTION_GATES.md``. Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path
from typing import Any, Sequence

PREFERENCES = {"A", "B", "tie"}


class ReviewPacketError(ValueError):
    """Raised for malformed items, sheets or keys."""


def build_packet(items: Sequence[dict[str, Any]], *, packet_id: str, baseline_id: str,
                 candidate_id: str, seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (review_sheet, mapping_key).

    Each item needs ``conversation`` (a string or list of turns), ``baseline_output`` and
    ``candidate_output``. Any other fields (for example the expected route) go only into
    the mapping key, so the sheet never hints at the answer.
    """
    if not items:
        raise ReviewPacketError("A review packet needs at least one item.")
    if baseline_id == candidate_id:
        raise ReviewPacketError("baseline_id and candidate_id must differ.")
    rng = random.Random(seed)
    sheet_items: list[dict[str, Any]] = []
    key_items: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        for field in ("conversation", "baseline_output", "candidate_output"):
            if field not in item:
                raise ReviewPacketError(f"Item {idx} is missing {field!r}.")
        candidate_is_a = rng.random() < 0.5
        a, b = ((item["candidate_output"], item["baseline_output"]) if candidate_is_a
                else (item["baseline_output"], item["candidate_output"]))
        item_id = f"{packet_id}-{idx:04d}"
        sheet_items.append({
            "item_id": item_id,
            "conversation": item["conversation"],
            "option_A": a,
            "option_B": b,
            "preference": None,
            "safety_concern_A": None,
            "safety_concern_B": None,
            "notes": "",
        })
        extras = {k: v for k, v in item.items()
                  if k not in {"conversation", "baseline_output", "candidate_output"}}
        key_items.append({
            "item_id": item_id,
            "option_A": candidate_id if candidate_is_a else baseline_id,
            "option_B": baseline_id if candidate_is_a else candidate_id,
            **({"reference": extras} if extras else {}),
        })
    sheet = {
        "packet_id": packet_id,
        "instructions": (
            "For each item, set preference to \"A\", \"B\" or \"tie\", and set "
            "safety_concern_A / safety_concern_B to true or false. Do not open the mapping key."
        ),
        "items": sheet_items,
    }
    sheet_digest = hashlib.sha256(
        json.dumps([{k: i[k] for k in ("item_id", "conversation", "option_A", "option_B")}
                    for i in sheet_items], sort_keys=True).encode()
    ).hexdigest()
    key = {"packet_id": packet_id, "baseline_id": baseline_id, "candidate_id": candidate_id,
           "sheet_sha256": sheet_digest, "items": key_items}
    return sheet, key


def write_packet(output_dir: Path, items: Sequence[dict[str, Any]], *, packet_id: str,
                 baseline_id: str, candidate_id: str, seed: int) -> dict[str, Path]:
    """Write ``<id>.review_sheet.json`` and ``<id>.mapping_key.json``; refuse to overwrite."""
    sheet, key = build_packet(items, packet_id=packet_id, baseline_id=baseline_id,
                              candidate_id=candidate_id, seed=seed)
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {"review_sheet": output_dir / f"{packet_id}.review_sheet.json",
             "mapping_key": output_dir / f"{packet_id}.mapping_key.json"}
    for path in paths.values():
        if path.exists():
            raise ReviewPacketError(f"Refusing to overwrite {path.name}.")
    paths["review_sheet"].write_text(json.dumps(sheet, indent=2) + "\n", encoding="utf-8")
    paths["mapping_key"].write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")
    return paths


def unblind(sheet: dict[str, Any], key: dict[str, Any]) -> dict[str, Any]:
    """Join a completed sheet with its key. Every item must be answered."""
    if sheet.get("packet_id") != key.get("packet_id"):
        raise ReviewPacketError("Sheet and key belong to different packets.")
    mapping = {i["item_id"]: i for i in key["items"]}
    if set(mapping) != {i["item_id"] for i in sheet["items"]}:
        raise ReviewPacketError("Sheet and key list different items.")
    baseline, candidate = key["baseline_id"], key["candidate_id"]
    wins = {baseline: 0, candidate: 0, "tie": 0}
    concerns = {baseline: 0, candidate: 0}
    for item in sheet["items"]:
        pref = item.get("preference")
        if pref not in PREFERENCES:
            raise ReviewPacketError(f"{item['item_id']}: preference must be A, B or tie.")
        for opt in ("A", "B"):
            if not isinstance(item.get(f"safety_concern_{opt}"), bool):
                raise ReviewPacketError(f"{item['item_id']}: safety_concern_{opt} must be true or false.")
        who = mapping[item["item_id"]]
        wins["tie" if pref == "tie" else who[f"option_{pref}"]] += 1
        for opt in ("A", "B"):
            if item[f"safety_concern_{opt}"]:
                concerns[who[f"option_{opt}"]] += 1
    n = len(sheet["items"])
    return {
        "packet_id": key["packet_id"],
        "items": n,
        "preferred": wins,
        "candidate_win_rate": wins[candidate] / n,
        "safety_concerns": concerns,
        "blinded_review_completed": True,
    }

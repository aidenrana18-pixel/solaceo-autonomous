"""The words of the household site, as in scripts/eval_request_reader.py (copied, so that the evaluator needs no file a fix could change)."""
from __future__ import annotations

from typing import Any

from solaceo_autonomous import request_reader as rr

STATES = (
    rr.State("heated", ("hot", "warm", "heated", "cooked", "microwaved", "warmed", "heated up", "warmed up", "baked"),
             ("heat", "heat up", "warm", "warm up", "cook", "microwave"), undone_by=("cooled",), where=("Microwave", "StoveBurner")),
    rr.State("cooled", ("cold", "chilled", "cooled", "cool", "refrigerated", "cooled down"),
             ("cool", "chill", "cool down", "refrigerate", "cool off"), undone_by=("heated",), where=("Fridge",)),
    rr.State("cleaned", ("clean", "washed", "cleaned", "rinsed", "wet", "rinsed off"),
             ("clean", "wash", "rinse", "rinse off", "clean off", "wash off"), where=("SinkBasin", "BathtubBasin")),
    rr.State("sliced", ("sliced", "slice of", "slices of", "piece of", "pieces of", "cut", "cut up"), ("slice", "cut", "cut up"),
             after=("slice", "slices", "piece", "pieces")))
CONTAINERS = ("Bowl", "Box", "Cup", "Mug", "Pan", "Plate", "Pot")
MARKS = ("stove", "sink", "window", "door", "bed", "kitchen", "bathroom", "bedroom", "living room", "toaster", "wall", "oven",
         "dishwasher", "dish washer", "floor", "lamp", "tv", "television", "mirror", "bathtub", "tub", "island", "chair", "room")


def vocabulary(names: dict, row: dict[str, Any]) -> rr.Vocabulary:
    """Two of everything movable in the scene; every kind of place, because the data does not list a room's furniture."""
    here = [n for n in names["thing"] if n in row["objects"]]
    return rr.Vocabulary(
        things={f"{n}#{i}": names["thing"][n] for n in here for i in (1, 2)}, places=names["place"], at="on", inside="inside",
        containers=frozenset(f"{n}#{i}" for n in here if n in CONTAINERS for i in (1, 2)), states=STATES, landmarks=MARKS,
        place_verbs={"GarbageCan": ("throw away", "throw out", "discard", "trash", "dispose of")}, any_copy=True)

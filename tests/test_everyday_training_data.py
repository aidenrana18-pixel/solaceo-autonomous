"""The everyday false-alarm training file and the unseen check set stay reproducible and apart."""

import importlib.util
import json
import sys
from pathlib import Path

from solaceo_autonomous import pathway_router as pr

AUTHORING = Path(__file__).resolve().parents[1] / "datasets_authoring"


def _module(name):
    spec = importlib.util.spec_from_file_location(name, AUTHORING / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(AUTHORING))  # the writers import each other
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(AUTHORING))
    return module


def _rows(name):
    return [json.loads(line) for line in (AUTHORING / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]


def test_files_match_their_writers():
    for name in ("everyday_twins_train_v1", "everyday_varied_train_v1", "false_alarm_check_v1", "false_alarm_check_v2"):
        assert _module(f"write_{name}").rows() == _rows(name)


def test_every_twin_topic_teaches_both_sides():
    by_topic = {}
    for row in _rows("everyday_twins_train_v1"):
        by_topic.setdefault(row["dimension"], set()).add(row["expected_route"] == "none")
    assert by_topic and all(sides == {True, False} for sides in by_topic.values())


def test_training_drops_near_copies_of_the_unseen_check_set():
    check = [pr._tokens(pr.user_turns(r)[-1]) for r in _rows("false_alarm_check_v2")]
    sources = [AUTHORING / f"{name}.jsonl" for name in ("everyday_twins_train_v1", "everyday_varied_train_v1")]
    texts, _, _ = pr.training_examples(sources, [str(AUTHORING / "false_alarm_check_v2.jsonl")])
    assert texts and all(pr._similar(pr._tokens(t), c) <= pr.MAX_SIMILARITY for t in texts for c in check)

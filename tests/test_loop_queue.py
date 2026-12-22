"""The daily loop's queue of human-approved datasets for after a plateau (loop_queue.py)."""

import json
from pathlib import Path

import pytest

from solaceo_autonomous import loop_queue as lq

ROOT = Path(__file__).resolve().parents[1]
ROW = "{d}\texpected_route\tturns\t{h}\tnone\tuncertain_risk"


def _dataset(tmp_path: Path, name: str, split: str = "development", row: dict | None = None) -> None:
    (tmp_path / f"{name}.manifest.json").write_text(json.dumps({"split": split}), encoding="utf-8")
    row = row if row is not None else {"expected_route": "none", "turns": [["user", "hi"]]}
    (tmp_path / f"{name}.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")


def test_parse_skips_comments_and_reads_dashes_as_empty() -> None:
    text = "# header\n\n" + ROW.format(d="a", h="-") + "  # trailing\n" + ROW.format(d="b", h="x,y") + "\n"
    entries = lq.parse_queue(text)
    assert [e["SOLACEO_DATASET"] for e in entries] == ["a", "b"]
    assert entries[0]["SOLACEO_HOLDOUT"] == ""
    assert entries[1]["SOLACEO_HOLDOUT"] == "x,y"


@pytest.mark.parametrize("text,message", [
    ("a\tb\tc\n", "expected 6"),
    (ROW.format(d="a", h="-") + "\n" + ROW.format(d="a", h="-") + "\n", "listed twice"),
    ("-\tl\tt\t-\t-\t-\n", "no dataset"),
])
def test_parse_refuses_bad_queues(text: str, message: str) -> None:
    with pytest.raises(lq.QueueError, match=message):
        lq.parse_queue(text)


def test_next_entry_skips_what_was_tried_and_ends_with_none() -> None:
    entries = lq.parse_queue("\n".join(ROW.format(d=d, h="-") for d in "abc"))
    assert lq.next_entry(entries, {"a"})["SOLACEO_DATASET"] == "b"
    assert lq.next_entry(entries, {"a", "b"})["SOLACEO_DATASET"] == "c"
    assert lq.next_entry(entries, {"a", "b", "c"}) is None


def test_check_entry_requires_a_registered_development_set_with_its_fields(tmp_path: Path) -> None:
    _dataset(tmp_path, "dev")
    _dataset(tmp_path, "held")
    _dataset(tmp_path, "test", split="test")
    _dataset(tmp_path, "nofield", row={"label": "x", "text": "y"})
    good = lq.parse_queue(ROW.format(d="dev", h="held"))[0]
    lq.check_entry(good, tmp_path)
    for name, message in [("missing", "no dataset"), ("test", "only development"), ("nofield", "no field")]:
        with pytest.raises(lq.QueueError, match=message):
            lq.check_entry({**good, "SOLACEO_DATASET": name}, tmp_path)
    with pytest.raises(lq.QueueError, match="holdout"):
        lq.check_entry({**good, "SOLACEO_HOLDOUT": "held,gone"}, tmp_path)
    lq.check_entry({**good, "SOLACEO_HOLDOUT": "auto"}, tmp_path)


def test_cli_next_prints_settings_and_exits_4_when_done(tmp_path: Path, capsys, monkeypatch) -> None:
    _dataset(tmp_path, "a")
    _dataset(tmp_path, "b")
    monkeypatch.setattr(lq, "DATASETS_DIR", tmp_path)
    queue = tmp_path / "q.tsv"
    queue.write_text(ROW.format(d="a", h="-") + "\n" + ROW.format(d="b", h="-") + "\n", encoding="utf-8")
    assert lq.main(["next", "--after", "a", "--queue", str(queue)]) == 0
    assert "SOLACEO_DATASET=b\n" in capsys.readouterr().out
    assert lq.main(["next", "--after", "x", "--tried", "a,b", "--queue", str(queue)]) == 4
    assert lq.main(["next", "--after", "a", "--queue", str(tmp_path / "none.tsv")]) == 4
    assert lq.main(["check", "--queue", str(queue)]) == 0


def test_repo_queue_is_valid_and_never_lists_sealed_or_held_back_sets() -> None:
    entries = lq.parse_queue((ROOT / lq.DEFAULT_QUEUE).read_text(encoding="utf-8"))
    assert entries
    exposed = {e["dataset_id"] for e in json.loads(
        (ROOT / "docs/governance/EXPOSED_SETS.json").read_text(encoding="utf-8"))["exposed"]}
    for e in entries:
        lq.check_entry(e, ROOT / lq.DATASETS_DIR)
        assert "auto" not in e["SOLACEO_HOLDOUT"].split(",")
        assert "everyday-v2" not in e["SOLACEO_HOLDOUT"]
        for held in filter(None, e["SOLACEO_HOLDOUT"].split(",")):
            assert held in exposed, f"{held} must be an exposed set, not a sealed one"

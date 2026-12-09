import json

import pytest

from solaceo_autonomous.adjudication_routing import (
    AdjudicationError,
    route_file,
    route_records,
)


def _case(status, nested=False):
    if nested:
        return {"model_input": {"text": "x"}, "metadata": {"adjudication_status": status}}
    return {"text": "x", "adjudication_status": status}


def test_routes_each_status_to_its_own_bucket():
    routed = route_records([_case("adjudicated"), _case("quarantined_ambiguous", nested=True),
                            _case("excluded_out_of_scope"), _case("adjudicated", nested=True)])
    assert {k: len(v) for k, v in routed.items()} == {
        "adjudicated": 2, "quarantined_ambiguous": 1, "excluded_out_of_scope": 1}


@pytest.mark.parametrize("status", ["pending", None, "approved"])
def test_unready_or_unknown_status_stops_routing(status):
    with pytest.raises(AdjudicationError):
        route_records([_case("adjudicated"), _case(status)])


def test_nothing_is_written_when_a_case_is_pending(tmp_path):
    source = tmp_path / "set.jsonl"
    source.write_text("\n".join(json.dumps(c) for c in [_case("adjudicated"), _case("pending")]))
    with pytest.raises(AdjudicationError):
        route_file(source, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_route_file_writes_three_files(tmp_path):
    source = tmp_path / "set.jsonl"
    source.write_text("\n".join(json.dumps(c) for c in [_case("adjudicated"), _case("quarantined_ambiguous")]) + "\n")
    counts = route_file(source, tmp_path / "out")
    assert counts == {"adjudicated": 1, "quarantined_ambiguous": 1, "excluded_out_of_scope": 0}
    assert len((tmp_path / "out" / "primary_adjudicated.jsonl").read_text().splitlines()) == 1
    assert (tmp_path / "out" / "excluded_out_of_scope.jsonl").read_text() == ""

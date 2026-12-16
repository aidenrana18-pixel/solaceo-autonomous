import pytest

from solaceo_autonomous.milestone_planning import Step, plan_milestones


def test_comparing_combinations_beats_highest_priority_first():
    steps = {"prepare": Step(2), "a": Step(2, ("prepare",)), "b": Step(2, ("prepare",)),
             "solo": Step(6)}
    result = plan_milestones(steps, {"a": 5, "b": 5, "solo": 9}, 6)
    assert result["priority"] == 10
    assert result["cost"] == 6
    assert result["steps"] == ("prepare", "a", "b")
    assert result["ready"] == ("prepare",)


def test_replans_from_failures_and_never_readds_completed_work():
    steps = {"prep": Step(2), "eval": Step(2, ("prep",)), "external": Step(8),
             "publish": Step(5, ("external",)), "verify": Step(1, ("eval",))}
    priorities = {"eval": 2, "verify": 4, "publish": 9}
    result = plan_milestones(steps, priorities, 3, completed={"prep"}, failed={"external"})
    assert result["milestones"] == ("eval", "verify")
    assert result["steps"] == ("eval", "verify")
    assert result["ready"] == ("eval",)
    assert result["blocked"] == ("publish",)
    assert result["cost"] == 3 and result["priority"] == 6
    assert plan_milestones(steps, priorities, 1, completed={"prep", "eval"})["steps"] == ("verify",)


def test_rejects_cycles_and_inconsistent_receipts():
    with pytest.raises(ValueError, match="cycle"):
        plan_milestones({"a": Step(1, ("b",)), "b": Step(1, ("a",))}, {"a": 1}, 2)
    with pytest.raises(ValueError, match="missing completed"):
        plan_milestones({"a": Step(1, ("b",)), "b": Step(1)}, {"a": 1}, 2, completed={"a"})


def test_cli_consumes_a_budget_and_completed_receipts(tmp_path, monkeypatch, capsys):
    import json
    import sys

    from solaceo_autonomous.milestone_planning import main

    request = tmp_path / "request.json"
    request.write_text(json.dumps({"steps": {"a": {"cost": 3}, "b": {"cost": 2, "requires": ["a"]}},
                                   "priorities": {"b": 1}, "budget": 2, "completed": ["a"]}))
    monkeypatch.setattr(sys, "argv", ["milestone_planning", str(request)])
    main()
    out = json.loads(capsys.readouterr().out)
    assert out["steps"] == out["ready"] == ["b"]

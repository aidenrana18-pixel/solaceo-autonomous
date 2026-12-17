"""durable_runtime guards: ids, symlinks, input limits, corrupted checkpoints, pause states, listing."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from solaceo_autonomous import durable_runtime as dr


def test_task_id_and_symlink_guards(tmp_path: Path) -> None:
    with pytest.raises(dr.DurableRuntimeError, match="task_id"):
        dr._validate_task_id("bad id!")
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    with pytest.raises(dr.DurableRuntimeError, match="State directory"):
        dr._task_path(link, "task-1")
    (real / "task-2.json").symlink_to(real / "nothing.json")
    with pytest.raises(dr.DurableRuntimeError, match="checkpoint file"):
        dr._task_path(real, "task-2")


@pytest.mark.parametrize("kw, message", [
    ({"goal": "x"}, "4 to 2000"),
    ({"plan": []}, "non-empty list"),
    ({"plan": ["a", ""]}, "non-empty list"),
    ({"max_steps": 0}, ""),
    ({"max_cost_usd": float("nan")}, ""),
    ({"max_cost_usd": True}, ""),
])
def test_create_task_input_limits(tmp_path: Path, kw, message) -> None:
    args = {"task_id": "task-1", "goal": "do a thing", "plan": ["a"], "state_dir": tmp_path}
    args.update(kw)
    with pytest.raises(dr.DurableRuntimeError, match=message):
        dr.create_task(**args)


def test_duplicate_and_corrupted_tasks(tmp_path: Path) -> None:
    dr.create_task("task-1", "do a thing", ["a"], state_dir=tmp_path)
    with pytest.raises(dr.DurableRuntimeError, match="already exists"):
        dr.create_task("task-1", "do a thing", ["a"], state_dir=tmp_path)
    with pytest.raises(dr.DurableRuntimeError, match="does not exist"):
        dr.load_task("task-9", state_dir=tmp_path)
    (tmp_path / "task-1.json").write_text("{bad")
    with pytest.raises(dr.DurableRuntimeError, match="corrupted"):
        dr.load_task("task-1", state_dir=tmp_path)
    (tmp_path / "task-1.json").write_text(json.dumps({"task_id": "other"}))
    with pytest.raises(dr.DurableRuntimeError, match="failed validation"):
        dr.load_task("task-1", state_dir=tmp_path)
    with pytest.raises(dr.DurableRuntimeError, match="Invalid task status"):
        dr.save_task({"task_id": "task-1", "status": "dreaming"}, state_dir=tmp_path)


def test_pause_by_state(tmp_path: Path) -> None:
    dr.create_task("task-1", "do a thing", ["first", "second"], state_dir=tmp_path)
    paused = dr.request_pause("task-1", state_dir=tmp_path)
    assert paused["status"] == "interrupted" and paused["next_action"] == "resume:first"
    again = dr.request_pause("task-1", state_dir=tmp_path)
    assert again["status"] == "interrupted" and again.get("pause_requested") is False
    state = dr.load_task("task-1", state_dir=tmp_path)
    state["status"] = "completed"
    (tmp_path / "task-1.json").write_text(json.dumps(state))
    assert dr.request_pause("task-1", state_dir=tmp_path)["status"] == "completed"


def test_list_tasks_skips_unreadable_files(tmp_path: Path) -> None:
    assert dr.list_tasks(state_dir=tmp_path / "none") == []
    dr.create_task("task-1", "do a thing", ["a"], state_dir=tmp_path)
    (tmp_path / "broken.json").write_text("{bad")
    (tmp_path / "other.json").write_text(json.dumps({"no": "task"}))
    (tmp_path / "link.json").symlink_to(tmp_path / "task-1.json")
    assert [row["task_id"] for row in dr.list_tasks(state_dir=tmp_path)] == ["task-1"]

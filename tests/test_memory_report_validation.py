"""Each fail-closed check in grounded_memory._validate_development_report, one mutation at a time."""
from __future__ import annotations

import copy
import importlib.util
from pathlib import Path

import pytest

from solaceo_autonomous import grounded_memory as gm

_spec = importlib.util.spec_from_file_location(
    "memory_policy_fixtures", Path(__file__).with_name("test_memory_learning_policy.py"))
_fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixtures)


def _set(path, value):
    def mutate(report):
        target = report
        for key in path[:-1]:
            target = target[key]
        if value is _DELETE:
            del target[path[-1]]
        else:
            target[path[-1]] = value
    return mutate


_DELETE = object()

MUTATIONS = {
    "report_version": _set(["report_version"], "v1"),
    "claim_level": _set(["claim_level"], "other"),
    "evidence": _set(["model_capability_evidence"], False),
    "suite_id": _set(["suite_id"], ""),
    "suite_sha": _set(["suite_sha256"], "xyz"),
    "evaluator_sha": _set(["evaluator_sha256"], "0" * 63),
    "agent": _set(["agent_id"], "  "),
    "created_missing": _set(["created_utc"], 5),
    "created_naive": _set(["created_utc"], "2026-12-17T00:00:00"),
    "unregistered": _set(["suite_id"], "no-such-suite"),
    "version": _set(["suite_version"], "999"),
    "exposure": _set(["exposure_status"], "held_back"),
    "wrong_evaluator": _set(["evaluator_sha256"], "0" * 64),
    "episodes_type": _set(["episodes"], {}),
    "episode_not_dict": lambda r: r["episodes"].__setitem__(0, "x"),
    "episode_task": lambda r: r["episodes"][0].__setitem__("task_id", "nope"),
    "episode_dup": lambda r: r["episodes"].__setitem__(1, copy.deepcopy(r["episodes"][0])),
    "overall_type": _set(["overall"], []),
    "overall_calls": lambda r: r["overall"].__setitem__("mean_tool_calls", 99.0),
    "calibration_type": _set(["calibration"], []),
    "episode_confidence": lambda r: [e.__setitem__("confidence", 2.0) for e in r["episodes"]
                                     if e["confidence"] is not None],
    "episode_brier": lambda r: [e.__setitem__("brier_error", 0.5) for e in r["episodes"]
                                if e["confidence"] is not None],
    "calibration_count": lambda r: r["calibration"].__setitem__("count", True),
    "calibration_brier": lambda r: r["calibration"].__setitem__("brier_score", 0.9),
    "taxonomy_type": _set(["failure_taxonomy"], []),
    "taxonomy_outside": lambda r: r["failure_taxonomy"].setdefault(
        "wrong_answer", {"count": 0, "task_ids": []})["task_ids"].append("ghost-task"),
    "taxonomy_mismatch": lambda r: r["failure_taxonomy"].__setitem__(
        "made_up_tag", {"count": 1, "task_ids": [r["episodes"][0]["task_id"]]}),
    "by_dimension_type": _set(["by_dimension"], []),
    "by_dimension_k": lambda r: next(iter(r["by_dimension"].values())).__setitem__("k", 10_000),
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_each_mutation_is_rejected(name: str) -> None:
    report = _fixtures._report()
    gm._validate_development_report(copy.deepcopy(report), role="candidate")  # the fixture itself is valid
    MUTATIONS[name](report)
    with pytest.raises(gm.GroundedMemoryError, match="Cannot distill from invalid candidate report"):
        gm._validate_development_report(report, role="candidate")


def test_unverifiable_manifest_and_non_object(tmp_path: Path) -> None:
    with pytest.raises(gm.GroundedMemoryError, match="must be an object"):
        gm._validate_development_report([], role="candidate")
    with pytest.raises(gm.GroundedMemoryError, match="manifest could not be verified"):
        gm._validate_development_report(_fixtures._report(), role="candidate",
                                        manifest_path=tmp_path / "missing.json")
    with pytest.raises(gm.GroundedMemoryError, match="provenance_signature"):
        gm._validate_development_report(_fixtures._report(), role="candidate", require_signature=True)

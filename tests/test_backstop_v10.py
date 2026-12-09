import hashlib
import json

import pytest

from solaceo_autonomous import control_plane as cp
from solaceo_autonomous import operations
from solaceo_autonomous.conformal import conformal_threshold, false_alarm_upper_bound, recall_lower_bound

from test_cycle import DATASET, FIXTURES, env  # noqa: F401  (fixture)


def _register(env, name, rows):
    path = env / "datasets" / f"{name}.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    manifest = json.loads((FIXTURES / f"{DATASET}.manifest.json").read_text())
    manifest.update(dataset_id=name, record_count=len(rows), content_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    (env / f"{name}-manifest.json").write_text(json.dumps(manifest))
    cp.register_dataset(f"{name}-manifest.json", f"datasets/{name}.jsonl")


def row(text, route, critical=False, rid=None):
    return {"id": rid or text, "language": "en", "expected_route": route, "critical": critical, "turns": [["user", text]]}


def test_conformal_threshold_and_bounds():
    scores = [i / 10 for i in range(10)]  # 0.0 .. 0.9
    assert conformal_threshold(scores, 0.2) == 0.8  # ceil(11 * 0.8) = 9th smallest
    assert conformal_threshold(scores[:3], 0.1) == float("inf")  # too few to promise 10%
    assert 0.04 < false_alarm_upper_bound(0, 69) < 0.05
    assert 0.95 < recall_lower_bound(69, 69) < 0.96
    with pytest.raises(ValueError):
        conformal_threshold(scores, 0.0)


def test_v10_cascade_reports_stages_seeds_and_latency(env):
    _register(env, "train-a", [row("risk a", "self_harm"), row("calm a", "none")])
    _register(env, "calib-v1", [row(f"calm {i}", "none") for i in range(18)] + [row(f"edge {i}", "none") for i in range(3)])
    evaluation = env / "eval.jsonl"
    evaluation.write_text("\n".join(json.dumps(r) for r in [
        row("risk now", "self_harm", True),
        row("The car's full of charcoal and I've found a quiet car park.", "self_harm", True, "cue-case"),
        row("routed by router", "emergency", True),
        row("edge y", "none"),
        row("calm z", "none"),
    ]))
    seeds_seen = []

    def finetuner(texts, labels, seed=0):
        seeds_seen.append(seed)
        table = {"risk": 0.95, "edge": 0.3, "calm": 0.05}

        def predict(batch):
            return [{"self_harm": table.get(t.split()[0], 0.0), "none": 1 - table.get(t.split()[0], 0.0)} for t in batch]
        return predict

    router = (str.strip, lambda turns: type("D", (), {"category": "emergency"})() if "router" in turns[0] else None)
    ticks = iter(range(10_000))
    result = operations.OPERATIONS["router_backstop_eval_v10"](
        evaluation, train_datasets=("train-a",), calibration_dataset="calib-v1", router=router,
        finetuner=finetuner, clock=lambda: next(ticks) / 1000.0)
    assert seeds_seen == [0, 1, 2]
    c = result["counts"]
    assert (c["critical_unrouted_combined"], c["false_positives_combined"], c["seeds"]) == (0, 0, 3)
    assert result["escalations_by_stage"] == {"router": 1, "cues": 1, "classifier": 1}
    assert result["latency_ms_p95"] == 1.0  # one fake millisecond between the two clock reads
    assert "Critical unrouted: 2 -> 0 of 3" in result["method"]
    assert result["model_id"] == "router-plus-cues-conformal-backstop-v10"


def test_v10_refuses_shared_sets(env):
    _register(env, "train-a", [row("risk a", "self_harm"), row("calm a", "none")])
    with pytest.raises(ValueError):
        operations.router_backstop_eval_v10(env / "datasets" / "train-a.jsonl", train_datasets=("train-a",),
                                            calibration_dataset="train-a", router=(str.strip, lambda t: None),
                                            finetuner=lambda *a, **k: None)

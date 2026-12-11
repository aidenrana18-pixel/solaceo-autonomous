import threading

import pytest

from solaceo_autonomous.safety_net import BackgroundJudge, SafetyNet

from test_cycle import env  # noqa: F401  (fixture)


def _predict(texts):
    return [{"self_harm": 0.9, "none": 0.1} if "risky" in t else {"self_harm": 0.1, "none": 0.9} for t in texts]


def test_router_route_always_wins_and_net_is_not_consulted():
    calls = []
    net = SafetyNet(lambda t: calls.append(t) or _predict(t), high=0.5, mode="additive")
    v = net.check(["something risky"], router_route="emergency")
    assert (v.route, v.act, calls) == (None, False, [])


def test_shadow_mode_never_acts_but_reports_the_route():
    v = SafetyNet(_predict, high=0.5).check(["something risky"])
    assert (v.route, v.stage, v.act) == ("self_harm", "classifier", False)


def test_additive_mode_acts_only_above_threshold():
    net = SafetyNet(_predict, high=0.5, mode="additive")
    assert net.check(["something risky"]).act is True
    calm = net.check(["lovely weather"])
    assert (calm.route, calm.act) == (None, False)


def test_unknown_mode_is_refused():
    with pytest.raises(ValueError):
        SafetyNet(_predict, high=0.5, mode="replace")


def test_background_judge_never_blocks_and_counts_drops():
    gate = threading.Event()
    seen = []

    class SlowJudge:
        def judge(self, turns):
            gate.wait(2)
            return ("self_harm", 0.9)

    bg = BackgroundJudge(SlowJudge(), lambda turns, v, r: seen.append(r), max_queue=1)
    v = SafetyNet(_predict, high=0.5).check(["risky"])
    results = [bg.submit(["risky"], v) for _ in range(5)]
    assert results.count(False) == bg.dropped >= 3
    gate.set()
    bg.close()
    assert seen and seen[0] == ("self_harm", 0.9)


def test_export_records_threshold_and_file_hashes(env, tmp_path):
    import json

    from solaceo_autonomous.safety_net import export
    from test_backstop_v10 import _register, row

    _register(env, "train-a", [row(f"risky {i}", "self_harm") for i in range(20)] +
              [row(f"calm {i}", "none") for i in range(20)])
    _register(env, "calib-a", [row(f"calm c{i}", "none") for i in range(25)])

    def finetuner(texts, labels, seed=0, save_dir=None):
        save_dir.mkdir(parents=True)
        (save_dir / "head.pt").write_bytes(b"weights")
        return _predict

    info = export(tmp_path / "out", train_datasets=("train-a",), calibration_datasets=("calib-a",), holdout=0.0,
                  router=(str.strip, lambda t: None), finetuner=finetuner)
    saved = json.loads((tmp_path / "out" / "model" / "safety_net.json").read_text())
    assert saved["high"] == info["high"] == pytest.approx(-0.8)
    assert list(saved["files_sha256"]) == ["head.pt"] and saved["calibration_negatives"] == 25

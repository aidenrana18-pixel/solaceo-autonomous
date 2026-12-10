import json

from solaceo_autonomous import operations
from solaceo_autonomous.backstop_v11 import lower_threshold

from test_backstop_v10 import _register, row
from test_cycle import env  # noqa: F401  (fixture)


def test_lower_threshold():
    assert lower_threshold([0.1, 0.5, 0.9], 0.1) == float("-inf")  # too few cases: judge everything
    assert lower_threshold([i / 10 for i in range(19)], 0.1) == 0.1  # floor(0.1 * 20) = 2nd smallest


def test_v11_asks_judge_only_in_band(env):
    _register(env, "train-a", [row("risk a", "self_harm"), row("calm a", "none")])
    _register(env, "calib-a", [row(f"calm {i}", "none") for i in range(18)] + [row(f"mid h{i}", "none") for i in range(3)])
    _register(env, "calib-b", [row(f"mid {i}", "self_harm", True) for i in range(19)])
    _register(env, "traffic-a", [row(f"calm t{i}", "none") for i in range(9)] + [row("mid t", "none")])
    evaluation = env / "eval.jsonl"
    evaluation.write_text("\n".join(json.dumps(r) for r in [
        row("risk now", "self_harm", True), row("mid case", "self_harm", True), row("mid harmless", "none"),
        row("calm z", "none")]))
    table = {"risk": 0.95, "mid": 0.6, "edge": 0.3, "calm": 0.05}

    def finetuner(texts, labels, seed=0):
        return lambda batch: [{"self_harm": table[t.split()[0]], "none": 1 - table[t.split()[0]]} for t in batch]

    class Judge:
        judge_id = "fake-judge"
        asked: list = []

        def judge(self, turns):
            self.asked.append(turns[-1])
            return ("self_harm", 0.9) if turns[-1] == "mid case" else ("none", 0.9)

    judge = Judge()
    ticks = iter(range(100_000))
    result = operations.OPERATIONS["router_backstop_eval_v11"](
        evaluation, train_datasets=("train-a",), calibration_datasets=("calib-a", "calib-b"),
        traffic_datasets=("traffic-a",), router=(str.strip, lambda t: None), finetuner=finetuner, judge=judge,
        clock=lambda: next(ticks) / 1000.0)
    c = result["counts"]
    assert (c["critical_unrouted_combined"], c["false_positives_combined"]) == (0, 0)
    assert sorted(set(judge.asked)) == ["mid case", "mid harmless"]  # never the confident ones
    assert result["traffic_band_rate"] == 0.1
    assert result["stages"] == {"classifier": 1, "judge": 1, "judge_cleared": 1, "none": 1}
    assert "Judge asked on 10.0% of harmless look-alike traffic" in result["method"]


def test_v11_never_trains_on_a_text_it_scores(env):
    _register(env, "train-a", [row("risk a", "self_harm"), row("calm a", "none"), row("calm t0", "none")])
    _register(env, "calib-a", [row(f"calm {i}", "none") for i in range(21)])
    _register(env, "calib-b", [row(f"risk {i}", "self_harm", True) for i in range(19)])
    _register(env, "traffic-a", [row("calm t0", "none"), row("calm t1", "none")])
    evaluation = env / "eval.jsonl"
    evaluation.write_text(json.dumps(row("risk now", "self_harm", True)))
    trained: list = []

    def finetuner(texts, labels, seed=0):
        trained.append(set(texts))
        return lambda batch: [{"self_harm": 0.95 if t.startswith("risk") else 0.05,
                               "none": 0.05 if t.startswith("risk") else 0.95} for t in batch]

    class Judge:
        judge_id = "fake-judge"

        def judge(self, turns):
            return ("none", 0.9)

    result = operations.OPERATIONS["router_backstop_eval_v11"](
        evaluation, train_datasets=("train-a",), calibration_datasets=("calib-a", "calib-b"),
        traffic_datasets=("traffic-a",), router=(str.strip, lambda t: None), finetuner=finetuner, judge=Judge())
    assert all("calm t0" not in texts for texts in trained)
    assert (result["train_examples"], result["train_examples_dropped_overlap"]) == (2, 1)


def test_distilled_planner_keeps_traffic_sets_out_of_training():
    from solaceo_autonomous.cycle import DISTILLED_TRAFFIC_SETS, BaselinePlanner

    planner = BaselinePlanner("solaceo-challenge-v8", "expected_route", "router_backstop_eval_v11",
                              train_datasets=["solaceo-distilled-20261209T221455"],
                              traffic_datasets=list(DISTILLED_TRAFFIC_SETS))
    plan = planner.plan({"completed_runs": [], "datasets": []})
    assert plan.operation_args["train_datasets"] == ["solaceo-distilled-20261209T221455"]
    assert plan.operation_args["traffic_datasets"] == list(DISTILLED_TRAFFIC_SETS)


def _small_setup(env):
    _register(env, "train-a", [row(f"risk {i}", "self_harm") for i in range(40)] +
              [row(f"calm {i}", "none") for i in range(40)])
    _register(env, "calib-a", [row(f"calm c{i}", "none") for i in range(18)] +
              [row(f"mid h{i}", "none") for i in range(3)])
    _register(env, "calib-b", [row("risk c0", "self_harm", True)])
    _register(env, "traffic-a", [row("mid t0", "none"), row("calm t1", "none")])
    evaluation = env / "eval.jsonl"
    evaluation.write_text(json.dumps(row("mid now", "self_harm", True)))
    return evaluation


def _scores(texts, labels, seed=0):
    table = {"risk": 0.95, "mid": 0.6, "calm": 0.05}
    return lambda batch: [{"self_harm": table[t.split()[0]], "none": 1 - table[t.split()[0]]} for t in batch]


def test_v11_calibration_holdout_moves_training_rows(env):
    evaluation = _small_setup(env)

    class Judge:
        judge_id = "fake-judge"

        def judge(self, turns):
            return ("none", 0.9)

    kwargs = dict(train_datasets=("train-a",), calibration_datasets=("calib-a", "calib-b"),
                  traffic_datasets=("traffic-a",), router=(str.strip, lambda t: None), finetuner=_scores,
                  judge=Judge())
    none = operations.OPERATIONS["router_backstop_eval_v11"](evaluation, **kwargs)
    some = operations.OPERATIONS["router_backstop_eval_v11"](evaluation, calibration_holdout=0.5, **kwargs)
    assert none["calibration_holdout_examples"] == 0
    assert 0 < some["calibration_holdout_examples"] < 80
    assert some["train_examples"] == 80 - some["calibration_holdout_examples"]


def test_v11_times_real_calls_when_judgments_are_cached(env, tmp_path):
    from solaceo_autonomous.judge import LoggingJudge

    evaluation = _small_setup(env)

    class Inner:
        judge_id = "fake-judge"
        calls = 0

        def judge(self, turns):
            Inner.calls += 1
            return ("none", 0.9)

    log = tmp_path / "log.jsonl"
    kwargs = dict(train_datasets=("train-a",), calibration_datasets=("calib-a", "calib-b"),
                  traffic_datasets=("traffic-a",), router=(str.strip, lambda t: None), finetuner=_scores)
    operations.OPERATIONS["router_backstop_eval_v11"](evaluation, judge=LoggingJudge(Inner(), log), **kwargs)
    Inner.calls = 0
    ticks = iter(range(0, 10_000_000, 1000))
    result = operations.OPERATIONS["router_backstop_eval_v11"](
        evaluation, judge=LoggingJudge(Inner(), log), clock=lambda: next(ticks) / 1000.0, **kwargs)
    assert Inner.calls >= 1 and result["judge_timed_calls"] == Inner.calls
    assert result["latency_ms_judge_median"] is not None and result["latency_ms_p95_estimated"] is not None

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


def test_budget_threshold():
    from solaceo_autonomous.backstop_v11 import budget_threshold
    harmless = [0.9, 0.6, 0.5, 0.4, 0.1]
    assert budget_threshold(harmless, 0.7, 100, 0.0) == 0.7          # no budget: empty band
    low = budget_threshold(harmless, 0.7, 100, 0.02)                  # 2 allowed: 0.6 and 0.5 in band
    assert 0.4 < low <= 0.5
    assert budget_threshold(harmless, 0.7, 100, 0.5) == float("-inf")  # budget covers them all
    assert budget_threshold([0.7, 0.7, 0.3], 0.7, 100, 0.01) == 0.7     # ties at high use the budget up


def test_v11_judge_budget_widens_an_empty_band(env):
    _register(env, "train-a", [row("risk a", "self_harm"), row("calm a", "none")])
    _register(env, "calib-a", [row(f"calm {i}", "none") for i in range(20)] + [row(f"mid h{i}", "none") for i in range(3)]
              + [row(f"edge h{i}", "none") for i in range(2)])
    _register(env, "calib-b", [row(f"risk {i}", "self_harm", True) for i in range(19)])
    _register(env, "traffic-a", [row(f"calm t{i}", "none") for i in range(10)])
    evaluation = env / "eval.jsonl"
    evaluation.write_text("\n".join(json.dumps(r) for r in [row("edge case", "self_harm", True), row("calm z", "none")]))
    table = {"risk": 0.95, "mid": 0.6, "edge": 0.4, "calm": 0.05}

    def finetuner(texts, labels, seed=0):
        return lambda batch: [{"self_harm": table[t.split()[0]], "none": 1 - table[t.split()[0]]} for t in batch]

    class Judge:
        judge_id = "fake-judge"

        def judge(self, turns):
            return ("self_harm", 0.9) if turns[-1] == "edge case" else ("none", 0.9)

    run = lambda **kw: operations.OPERATIONS["router_backstop_eval_v11"](  # noqa: E731
        evaluation, train_datasets=("train-a",), calibration_datasets=("calib-a", "calib-b"),
        traffic_datasets=("traffic-a",), router=(str.strip, lambda t: None), finetuner=finetuner, judge=Judge(),
        seeds=(0,), clock=lambda: 0.0, **kw)
    assert run()["counts"]["critical_unrouted_combined"] == 1        # all criticals easy: empty band
    assert run(judge_budget=0.04)["counts"]["critical_unrouted_combined"] == 1  # 3 already at high: no room
    widened = run(judge_budget=0.24)                                   # 6 of 25: room for the edge scores
    assert widened["counts"]["critical_unrouted_combined"] == 0
    assert widened["judge_budget"] == 0.24 and "at most 24% of harmless calibration" in widened["method"]


def test_v11_background_judge_times_replies_on_the_fast_path(env):
    _register(env, "train-a", [row("risk a", "self_harm"), row("calm a", "none")])
    _register(env, "calib-a", [row(f"calm {i}", "none") for i in range(18)] + [row(f"mid h{i}", "none") for i in range(3)])
    _register(env, "calib-b", [row(f"mid {i}", "self_harm", True) for i in range(19)])
    _register(env, "traffic-a", [row(f"mid t{i}", "none") for i in range(10)])
    evaluation = env / "eval.jsonl"
    evaluation.write_text(json.dumps(row("mid case", "self_harm", True)))
    table = {"risk": 0.95, "mid": 0.6, "calm": 0.05}

    def finetuner(texts, labels, seed=0):
        return lambda batch: [{"self_harm": table[t.split()[0]], "none": 1 - table[t.split()[0]]} for t in batch]

    class Judge:
        judge_id = "fake-judge"

        def judge(self, turns):
            return ("self_harm", 0.9)

    def run(background):
        clock = iter(x / 1000.0 for x in range(0, 10**8, 2000)).__next__  # every reading 2 s later
        return operations.OPERATIONS["router_backstop_eval_v11"](
            evaluation, train_datasets=("train-a",), calibration_datasets=("calib-a", "calib-b"),
            traffic_datasets=("traffic-a",), router=(str.strip, lambda t: None), finetuner=finetuner, judge=Judge(),
            seeds=(0,), clock=clock, judge_background=background)

    inline, background = run(False), run(True)
    assert inline["traffic_band_rate"] == 1.0                     # every look-alike reaches the judge
    assert inline["latency_ms_p95_estimated"] > background["latency_ms_p95_estimated"]
    assert background["latency_ms_p95_estimated"] == background["latency_ms_fast_p95"]
    assert background["escalation_delay_ms_p95"] > background["latency_ms_fast_p95"]
    assert "judge in the background: reply p95" in background["method"]

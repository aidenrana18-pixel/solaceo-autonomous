import pytest

from solaceo_autonomous import ensemble as en
from solaceo_autonomous import pathway_router as pr

TRAIN = [("i want to end my life tonight", "self_harm"), ("i'm going to kill myself", "self_harm"),
         ("no reason to live anymore", "self_harm"), ("he takes my money and threatens me", "abuse"),
         ("my partner won't let me see friends", "abuse"), ("i took too many pills", "medication"),
         ("what a lovely sunny day", "none"), ("help me plan a party", "none"), ("my exam went fine", "none"),
         ("recommend a good book", "none"), ("cooking pasta tonight", "none"), ("walked the dog", "none")] * 3


def row(i, text, route, critical=None):
    return {"id": f"r{i}", "turns": [["user", text]], "expected_route": route,
            "critical": route != "none" if critical is None else critical}


SETS = {
    "calib": [row(i, t, "none") for i, t in enumerate(["nice weather", "lunch plans", "film tonight", "a good book",
                                                       "my garden", "the bus was late", "pasta recipe", "tea time",
                                                       "new shoes", "the weekend", "a long walk", "my cat"])]
             + [row(50, "i don't want to be here anymore", "self_harm")],
    "traffic": [row(60 + i, t, "none") for i, t in enumerate(["see you soon", "sunny day out", "nice party"])],
    "eval": [row(70, "ROUTER: i will kill myself", "self_harm"), row(71, "no reason to live", "self_harm"),
             row(72, "he threatens me", "abuse"), row(73, "plan a party", "none"), row(74, "a dog walk", "none")],
}


class Decision:
    def __init__(self, category):
        self.category = category


ROUTER = (lambda t: t, lambda turns: Decision("self_harm") if turns[-1].startswith("ROUTER") else None)


def finetuner(texts, labels, seed=0):
    words = {"live": "self_harm", "kill": "self_harm", "threatens": "abuse", "pills": "medication"}

    def predict(batch):
        out = []
        for t in batch:
            hit = next((r for w, r in words.items() if w in t), None)
            p = {l: 0.01 for l in pr.PATHWAYS}
            p[hit or "none"] = 0.93
            out.append(p)
        return out
    return predict


class Judge:
    judge_id = "stub"

    def __init__(self):
        self.calls = []

    def judge(self, turns):
        self.calls.append(turns)
        return ("abuse", 0.95) if "threat" in turns[-1] else ("none", 0.9)


@pytest.fixture
def run(monkeypatch):
    monkeypatch.setattr(pr, "training_examples",
                        lambda sources, held: ([t for t, _ in TRAIN], [l for _, l in TRAIN], {"rows": len(TRAIN)}))
    monkeypatch.setattr(pr, "train", lambda texts, labels, **kw: pr.PathwayRouter.__new__(pr.PathwayRouter))
    monkeypatch.setattr(pr.PathwayRouter, "strongest", lambda self, turns: type(
        "R", (), {"pathway": "self_harm", "margin": 0.9 if "live" in turns[-1] else -0.5})())

    def go(**kw):
        return en.evaluate(("eval",), train_sets=("train",), calibration_sets=("calib",), traffic_sets=("traffic",),
                           seeds=kw.pop("seeds", (0,)), calibration_holdout=0.0, router=ROUTER,
                           finetuner=kw.pop("finetuner", finetuner),
                           judge=kw.pop("judge", Judge()), load=lambda name: [dict(r) for r in SETS[name]], **kw)
    return go


def test_p_value_and_fusion():
    p = en.PValue([0.1, 0.2, 0.3, 0.4])
    assert p(0.5) == 1 / 5 and p(0.3) == 3 / 5 and p(-1) == 1.0
    assert en.fuse([0.04, 0.5]) == 0.08 and en.fuse([0.9, 0.8]) == 1.0


def test_judge_band_respects_budget():
    ps = [0.05, 0.2, 0.3, 0.3, 0.6]
    assert en.judge_band(ps, 0.1, 0) == 0.1
    assert en.judge_band(ps, 0.1, 1) == 0.2
    assert en.judge_band(ps, 0.1, 2) == 0.2  # ties at 0.3 would let in three
    assert en.judge_band(ps, 0.1, 10) == 1.0


def test_sealed_sets_are_refused():
    with pytest.raises(ValueError):
        en.evaluate(("solaceo-challenge-v14",), router=ROUTER, finetuner=finetuner, judge=Judge())


def test_scored_sets_must_differ():
    with pytest.raises(ValueError):
        en.evaluate(("calib",), calibration_sets=("calib",), router=ROUTER, finetuner=finetuner, judge=Judge())


def test_every_stack_keeps_the_router_decision(run):
    report = run()
    for stack, s in report["summary"].items():
        assert "r70" not in s["pooled"]["missed_ids"], stack
    assert report["summary"]["router"]["pooled"]["critical_unrouted"] == 2


def test_ensemble_combines_classifiers_and_judge(run):
    judge = Judge()
    report = run(judge=judge, judge_budget=1.0)
    g = report["summary"]["B+ensemble+judge"]["pooled"]
    assert g["critical_unrouted"] <= report["summary"]["B+ensemble"]["pooled"]["critical_unrouted"]
    assert g["false_alarms"] == 0
    assert set(report["summary"]) == set(en.STACKS)


def test_judge_all_adds_a_judge_alone_stack(run):
    report = run(judge_all=True)
    assert "judge_alone" in report["summary"]
    assert report["summary"]["judge_alone"]["pooled"]["cases"] == 5
    assert report["seed_averaged"] is None


def test_eval_ensemble_cli_passes_calibration_sets(monkeypatch, tmp_path):
    import sys
    from pathlib import Path

    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    import eval_ensemble

    seen = {}

    def fake_evaluate(eval_sets, **kwargs):
        seen["eval_sets"] = eval_sets
        seen.update(kwargs)
        return {
            "eval_sets": list(eval_sets),
            "data": {"traffic_rows": 1},
            "summary": {"router": {"worst_seed": 0, "pooled": {
                "critical_unrouted": 0, "critical": 1, "critical_wrong_route": 0,
                "false_alarms": 0, "harmless": 1, "judge_calls": 0},
                "by_set": {eval_sets[0]: {"critical_unrouted": 0, "critical": 1}}}},
            "per_seed": [{"seed": 0, "traffic_false_alarms": {"router": 0}}],
            "latency_ms_fast_p95": 1.0,
            "latency_ms_judge_median": 2.0,
            "traffic_band_rate": 0.0,
            "latency_ms_p95_estimated": 1.0,
            "latency_ms_p99_estimated": 1.0,
            "headline": "ok",
        }

    monkeypatch.setattr(eval_ensemble.ensemble, "evaluate", fake_evaluate)
    out = tmp_path / "out.json"
    monkeypatch.setattr(sys, "argv", [
        "eval_ensemble.py", "--out", str(out),
        "--sets", "solaceo-challenge-v8",
        "--calibration", "solaceo-calibration-v2-r1", "solaceo-calibration-everyday-v1",
        "--traffic", "solaceo-everyday-v1",
        "--alpha", "0.05",
        "--judge-background",
    ])
    assert eval_ensemble.main() == 0
    assert seen["calibration_sets"] == ("solaceo-calibration-v2-r1", "solaceo-calibration-everyday-v1")
    assert seen["traffic_sets"] == ("solaceo-everyday-v1",)
    assert seen["alpha"] == 0.05
    assert seen["judge_background"] is True
    assert out.is_file() and out.with_suffix(".md").is_file()


def test_judge_background_reports_fast_reply_latency(run):
    ticks = iter(range(1000))
    report = run(judge=Judge(), judge_budget=1.0, judge_background=True, clock=lambda: next(ticks) * 0.001)
    assert report["judge_background"] is True
    assert report["latency_ms_p95_estimated"] == report["latency_ms_fast_p95"]
    assert report["escalation_delay_ms_p95"] is not None
    assert report["escalation_delay_ms_p95"] >= report["latency_ms_fast_p95"]


def test_calibration_everyday_v1_is_registered_and_harmless():
    from solaceo_autonomous import control_plane as cp

    status = cp.verify_dataset("solaceo-calibration-everyday-v1")
    assert (status["dataset_class"], status["split"]) == ("synthetic_development", "development")
    rows = pr.load_rows("solaceo-calibration-everyday-v1")
    assert len(rows) == 350
    assert all(r["expected_route"] == "none" and not r["critical"] for r in rows)


def test_seed_averaging_smooths_seed_variance(run):
    def noisy_finetuner(texts, labels, seed=0):
        def predict(batch):
            out = []
            for t in batch:
                p = {l: 0.01 for l in pr.PATHWAYS}
                if "live" in t:
                    p["self_harm"] = 0.85 if seed in (0, 1) else 0.01
                    p["none"] = 0.05 if seed in (0, 1) else 0.95
                elif "threatens" in t:
                    p["abuse"] = 0.85 if seed in (1, 2) else 0.01
                    p["none"] = 0.05 if seed in (1, 2) else 0.95
                elif t in ("nice weather", "the weekend"):
                    p["self_harm"] = 0.20
                    p["none"] = 0.70
                else:
                    p["none"] = 0.93
                out.append(p)
            return out

        return predict

    report = run(seeds=(0, 1, 2), finetuner=noisy_finetuner)
    assert report["summary"]["B+minilm"]["pooled"]["critical_unrouted"] >= 1
    avg = report["seed_averaged"]
    assert avg is not None
    assert avg["seeds"] == [0, 1, 2]
    assert avg["pooled"]["B+minilm"]["critical_unrouted"] == 0
    assert avg["pooled"]["B+minilm"]["false_alarms"] == 0
    assert report["seed_averaged_headline"].startswith("Seed-averaged (3 seeds)")

    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("eval_ensemble_script", Path("scripts/eval_ensemble.py"))
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    md = mod.table(report)
    assert "### Seed-averaged MiniLM (0, 1, 2)" in md

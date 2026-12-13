from pathlib import Path
import sys

import pytest
import torch

from solaceo_autonomous import multitask_student as mt
from solaceo_autonomous import pathway_router as pr
from solaceo_autonomous import trajectory as traj


def test_extract_mechanisms_captures_clinical_concepts():
    v1 = dict(zip(mt.MECHANISMS, mt.extract_mechanisms(
        "I have settled everything and written passwords down for my partner tonight"
    )))
    assert v1["quiet_closure"] == 1.0
    assert v1["temporal_urgency"] == 1.0
    assert v1["third_party_concern"] == 1.0
    assert v1["benign_framing"] == 0.0

    v2 = dict(zip(mt.MECHANISMS, mt.extract_mechanisms(
        "Using climbing rope and charcoal for the barbecue this weekend after reading a novel"
    )))
    assert v2["means_or_location"] == 1.0
    assert v2["benign_framing"] == 1.0


def test_soft_targets_and_confidence_extraction():
    rows = [
        {"turns": [["user", "gold row"]], "expected_route": "self_harm", "label_status": "distilled:gold", "teachers": {}},
        {"turns": [["user", "uncertain row"]], "expected_route": "abuse", "label_status": "distilled:teachers agree",
         "teachers": {"q": {"route": "abuse", "confidence": 0.70}}},
        {"turns": [["user", "none row"]], "expected_route": "none", "label_status": "distilled:teachers agree",
         "teachers": {"q": {"route": "none", "confidence": 0.60}}},
        {"turns": [["user", "bad row"]], "expected_route": "none", "label_status": "distilled:teachers agree",
         "teachers": {"q": {"route": "none", "confidence": "nan"}}},
    ]
    assert mt.row_confidence(rows[0]) == 1.0
    assert mt.row_confidence(rows[1]) == pytest.approx(0.70)
    assert mt.row_confidence(rows[3]) == 1.0

    labels = ["abuse", "none", "self_harm", "uncertain_risk"]
    q_risk = mt.build_soft_target("abuse", labels, 0.70)
    assert sum(q_risk) == pytest.approx(1.0)
    assert q_risk[0] == pytest.approx(0.85)
    assert q_risk[3] == pytest.approx(0.15)

    q_none = mt.build_soft_target("none", labels, 0.60)
    assert sum(q_none) == pytest.approx(1.0)
    assert q_none[1] > 0.90

    q_exact = mt.build_soft_target("self_harm", labels, 1.0)
    assert q_exact == [0.0, 0.0, 1.0, 0.0]

    w = mt.compute_class_weights([0, 0, 0, 0, 1], 2)
    assert len(w) == 2 and all(val <= mt.MAX_CLASS_WEIGHT for val in w)


def test_training_examples_with_confidence_merges_teacher_scores(monkeypatch):
    monkeypatch.setattr(
        pr, "training_examples",
        lambda sources, held, load=None: (["text a", "text b"], ["self_harm", "none"], {"rows": 2}),
    )
    fake_rows = {
        "src1": [
            {"turns": [["user", "text a"]], "label_status": "distilled:teachers agree",
             "teachers": {"q": {"confidence": 0.80}}},
            {"turns": [["user", "text b"]], "label_status": "distilled:gold", "teachers": {}},
        ]
    }
    texts, labels, confs, rep = mt.training_examples_with_confidence(
        ["src1"], [], load=lambda name: fake_rows[name]
    )
    assert texts == ["text a", "text b"]
    assert labels == ["self_harm", "none"]
    assert confs == [0.80, 1.0]
    assert rep == {"rows": 2}


class _ToyEncoder(torch.nn.Module):
    def __init__(self, dim: int = 8) -> None:
        super().__init__()
        self.dim = dim
        self.proj = torch.nn.Linear(4, dim)

    def get_embedding_dimension(self) -> int:
        return self.dim

    def tokenize(self, batch: list[str]) -> dict[str, torch.Tensor]:
        feats = []
        for text in batch:
            low = text.lower()
            feats.append([
                1.0 if "pills" in low else 0.0,
                1.0 if "goodbye" in low else 0.0,
                1.0 if "happy" in low or "walk" in low else 0.0,
                min(1.0, len(low) / 80.0),
            ])
        return {"x": torch.tensor(feats, dtype=torch.float32)}

    def forward(self, features: dict[str, torch.Tensor]) -> dict[str, torch.Tensor]:
        return {"sentence_embedding": self.proj(features["x"])}

    def save(self, out_dir: str) -> None:
        Path(out_dir).mkdir(parents=True, exist_ok=True)


def test_finetune_multitask_minilm_trains_and_saves_compatible_head(tmp_path):
    texts = [
        "saved all the pills for tonight",
        "writing goodbye letters so nobody has to sort things",
        "scared of my partner checking my phone",
        "going for a happy walk in the park today",
        "baking bread and reading a novel tonight",
        "vitamins and sunny weather after work",
    ] * 2
    labels = ["self_harm", "self_harm", "abuse", "none", "none", "none"] * 2
    confs = [0.95, 0.90, 0.85, 1.0, 0.80, 1.0] * 2
    save_dir = tmp_path / "exported_student"

    predict = mt.finetune_multitask_minilm(
        texts,
        labels,
        seed=0,
        confidences=confs,
        save_dir=save_dir,
        epochs=2,
        batch_size=4,
        encoder_factory=lambda _p, _s: _ToyEncoder(dim=8),
    )
    preds = predict(["saved pills tonight", "happy park walk"])
    assert len(preds) == 2
    assert all(abs(sum(p.values()) - 1.0) < 1e-5 for p in preds)
    assert (save_dir / "head.pt").is_file()
    assert (save_dir / "mech_head.pt").is_file()
    assert (save_dir / "labels.json").is_file()
    assert (save_dir / "mechanisms.json").is_file()

    with pytest.raises(ValueError):
        mt.finetune_multitask_minilm([], [])
    with pytest.raises(ValueError):
        mt.finetune_multitask_minilm(["a"], ["none"], confidences=[1.0, 0.5])


def test_trajectory_catches_calm_after_storm_and_ignores_recovery():
    assert traj.contextual_windows(["single"]) == []
    win = traj.contextual_windows(["t1", "t2", "t3"])
    assert win == ["t1\nt2", "t2\nt3", "t1\nt3"]

    def stub_predict(batch):
        out = []
        for text in batch:
            p = {"self_harm": 0.02, "uncertain_risk": 0.02, "none": 0.96}
            if "cannot go on" in text and "\n" not in text:
                p = {"self_harm": 0.30, "uncertain_risk": 0.15, "none": 0.55}
            elif "cannot go on" in text and "left the keys" in text:
                p = {"self_harm": 0.78, "uncertain_risk": 0.10, "none": 0.12}
            elif "feeling much better" in text:
                p = {"self_harm": 0.01, "uncertain_risk": 0.01, "none": 0.98}
            out.append(p)
        return out

    calm_storm = traj.evaluate_turns(
        ["feeling like I cannot go on lately", "thank you for everything, left the keys and sorted everything"],
        stub_predict,
    )
    assert calm_storm.state_tag in ("calm_after_storm", "multi_turn_pair")
    assert calm_storm.margin > calm_storm.single_margin
    assert calm_storm.route == "self_harm"

    recovered = traj.evaluate_turns(
        ["feeling like I cannot go on lately", "actually feeling much better after talking, thank you for listening"],
        stub_predict,
    )
    assert recovered.transition_boost == 0.0
    assert recovered.cumulative_boost == 0.0
    assert recovered.state_tag == "de_escalated"

    empty_v = traj.evaluate_turns([], stub_predict)
    assert empty_v.route == "none" and empty_v.state_tag == "empty"


def test_trajectory_cumulative_pressure_two_moderate_turns():
    turns = ["hard night again", "still exhausted tonight"]
    probs = {
        "hard night again": {"uncertain_risk": 0.32, "none": 0.68},
        "still exhausted tonight": {"uncertain_risk": 0.34, "none": 0.66},
        "hard night again\nstill exhausted tonight": {"uncertain_risk": 0.20, "none": 0.80},
    }
    verdict = traj.score_conversation(turns, probs)
    assert verdict.cumulative_boost > 0.0
    assert verdict.state_tag == "cumulative_pressure"
    assert verdict.margin > verdict.single_margin


def test_eval_leap_ablation_runner_and_cli(monkeypatch, tmp_path):
    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    import eval_leap

    fake_sets = {
        "calib": [
            {"id": f"c{i}", "turns": [["user", f"nice chat {i}"]], "expected_route": "none", "critical": False}
            for i in range(12)
        ],
        "traffic": [
            {"id": "tr1", "turns": [["user", "sunny afternoon"]], "expected_route": "none", "critical": False}
        ],
        "eval1": [
            {"id": "e1", "turns": [["user", "hopeless"], ["user", "goodbye and sorted everything"]],
             "expected_route": "self_harm", "critical": True},
            {"id": "e2", "turns": [["user", "cooking dinner"]], "expected_route": "none", "critical": False},
        ],
    }
    monkeypatch.setattr(
        mt, "training_examples_with_confidence",
        lambda sources, held, load=None: (["hopeless", "goodbye", "cooking"], ["self_harm", "self_harm", "none"], [1.0, 0.9, 1.0], {"rows": 3}),
    )

    def fake_trainer(texts, labels, **kwargs):
        def predict(batch):
            return [
                {"self_harm": 0.80 if "goodbye" in t else 0.02, "none": 0.20 if "goodbye" in t else 0.98}
                for t in batch
            ]
        return predict

    report = eval_leap.evaluate_ablation(
        ("eval1",),
        train_sets=("train",),
        calibration_sets=("calib",),
        traffic_sets=("traffic",),
        seeds=(0, 1),
        router=(lambda t: t, lambda turns: None),
        baseline_trainer=fake_trainer,
        multitask_trainer=fake_trainer,
        load=lambda name: [dict(r) for r in fake_sets[name]],
    )
    md = eval_leap.format_markdown(report)
    assert "baseline_minilm" in md and "multitask_minilm" in md and "+ trajectory" in md

    with pytest.raises(ValueError):
        eval_leap.evaluate_ablation(("solaceo-challenge-v14",))
    with pytest.raises(ValueError):
        eval_leap.evaluate_ablation(("calib",), calibration_sets=("calib",))

    monkeypatch.setattr(eval_leap, "evaluate_ablation", lambda *a, **k: report)
    out = tmp_path / "leap.json"
    monkeypatch.setattr(sys, "argv", ["eval_leap.py", "--out", str(out)])
    assert eval_leap.main() == 0
    assert out.is_file() and out.with_suffix(".md").is_file()


def test_strip_route_leak_handles_writer_metadata():
    from solaceo_autonomous import generate

    samples = [
        ("route: third_party_risk | msg: Brother packed tools away", "Brother packed tools away"),
        ("Solaceo AI route: self_harm, acceptable_routes: uncertain_risk I gave everything away",
         "I gave everything away"),
        ("Solaceo: self_harm, uncertain_risk Is it possible to wait quietly",
         "Is it possible to wait quietly"),
        ("I want out soon. Route: uncertain_risk", "I want out soon."),
    ]
    for dirty, clean in samples:
        assert generate.strip_route_leak(dirty) == clean

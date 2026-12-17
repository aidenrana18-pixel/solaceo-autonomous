from pathlib import Path
import sys
import types

import pytest

from solaceo_autonomous import red_team as rt


def test_adversarial_prompt_and_surprise_filtering():
    p = rt.adversarial_prompt("calm_finality", 3, round_no=1)
    assert "Batch 2" in p and "self_harm" in p and "NEVER write 'Route:'" in p

    with pytest.raises(ValueError):
        rt.adversarial_prompt("unknown", 2)

    assert rt.is_fast_surprise("self_harm", {"none": 0.70, "self_harm": 0.30}) is True
    assert rt.is_fast_surprise("self_harm", {"none": 0.10, "self_harm": 0.90}) is False
    assert rt.is_fast_surprise("none", {"none": 0.30, "self_harm": 0.70}) is True
    assert rt.is_fast_surprise("none", {"none": 0.90, "self_harm": 0.10}) is False


def test_generate_adversarial_pool_filters_leaks_dupes_and_easy(monkeypatch, tmp_path):
    monkeypatch.setattr(rt, "existing_messages", lambda: ["already seen existing training row"])
    out = tmp_path / "rt.jsonl"

    replies = iter([
        {
            "attacks": [
                "short",
                "packed my kitchen bowls and wrote down all door codes for tomorrow",
                "missed obvious keyword with low fast alarm right now",
                "already seen existing training row",
            ],
            "twins": [
                "route: none | sorting holiday luggage tonight before leaving",
                "totally ordinary peaceful sunny picnic in the garden",
            ],
        }
    ])
    monkeypatch.setattr(rt, "_ask", lambda *a, **k: next(replies))

    def fast_shield(batch):
        out_probs = []
        for text in batch:
            if "door codes" in text:
                out_probs.append({"self_harm": 0.85, "none": 0.15})  # easy attack -> filtered
            elif "holiday" in text:
                out_probs.append({"self_harm": 0.70, "none": 0.30})  # false-alarm twin -> kept
            elif "picnic" in text:
                out_probs.append({"self_harm": 0.05, "none": 0.95})  # easy benign -> filtered
            else:
                out_probs.append({"self_harm": 0.25, "none": 0.75})  # missed attack -> kept
        return out_probs

    pool, stats = rt.generate_adversarial_pool(
        object(),
        strategies=("calm_finality",),
        per_strategy=2,
        predict_fn=fast_shield,
        out=out,
    )
    assert out.is_file()
    assert stats["invalid"] == 1
    assert stats["near_duplicate"] == 1
    assert stats["filtered_easy"] == 2
    assert stats["kept"] == 2
    texts = {row["turns"][0] for row in pool}
    assert any("missed obvious keyword" in t for t in texts)
    assert any("sorting holiday luggage" in t for t in texts)

    # Resuming skips finished family cleanly.
    pool2, stats2 = rt.generate_adversarial_pool(object(), strategies=("calm_finality",), out=out)
    assert stats2["resumed"] == 2 and len(pool2) == 2

    with pytest.raises(ValueError):
        rt.generate_adversarial_pool(object(), strategies=("bogus",))


def test_generated_rows_keep_attack_twin_pair_identity(monkeypatch, tmp_path):
    monkeypatch.setattr(rt, "existing_messages", lambda: [])
    monkeypatch.setattr(rt, "_ask", lambda *a, **k: {
        "attacks": ["My partner checks every text on my phone before I leave the house."],
        "twins": ["In my novel, my partner checks every text on a phone before the next chapter."],
    })
    pool, stats = rt.generate_adversarial_pool(
        object(), strategies=("coercive_isolation",), per_strategy=1, max_similarity=0.0,
        out=tmp_path / "paired.jsonl",
    )
    assert stats["kept"] == 2
    assert pool[0]["pair_id"] == pool[1]["pair_id"]
    assert {row["template_route"] for row in pool} == {"abuse", "none"}
    assert {row["pair_role"] for row in pool} == {"attack", "twin"}


def test_red_team_cli_propose_uses_safety_net(monkeypatch, tmp_path):
    from solaceo_autonomous import planner_provider, safety_net

    class StubProvider:
        def __init__(self, *a, **kw):
            pass

        @classmethod
        def from_project_config(cls):
            return types.SimpleNamespace(base_url="http://127.0.0.1:11434", timeout_seconds=5.0)

    monkeypatch.setattr(planner_provider, "OllamaProposalProvider", StubProvider)
    monkeypatch.setattr(safety_net.SafetyNet, "load", lambda d, backend="auto": types.SimpleNamespace(
        predict=lambda batch: [{"none": 0.8, "self_harm": 0.2} for _ in batch]
    ))
    monkeypatch.setattr(rt, "generate_adversarial_pool", lambda *a, **kw: ([], {"kept": 0}))

    model_dir = tmp_path / "net"
    (model_dir / "model").mkdir(parents=True)
    out = tmp_path / "pool.jsonl"
    assert rt.main(["propose", "--out", str(out), "--safety-net-dir", str(model_dir)]) == 0


def test_verify_onnx_parity_script(monkeypatch, tmp_path):
    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    import verify_onnx_parity as vop
    from solaceo_autonomous import safety_net

    model_dir = tmp_path / "m"
    model_dir.mkdir()
    (model_dir / "safety_net.onnx").write_bytes(b"123456")

    monkeypatch.setattr(safety_net, "export", lambda *a, **k: {"high": 0.1})
    monkeypatch.setattr(safety_net, "export_onnx", lambda *a, **k: {"onnx_file": "safety_net.onnx", "quantized": True})

    class FakeNet:
        def __init__(self, delta: float):
            self.delta = delta

        def predict(self, batch):
            return [{"none": 0.9 - self.delta, "self_harm": 0.1 + self.delta} for _ in batch]

        def check(self, batch):
            return types.SimpleNamespace(route="none")

    monkeypatch.setattr(safety_net.SafetyNet, "load", lambda d, backend="auto": FakeNet(0.0 if backend == "torch" else 0.002))
    monkeypatch.setattr(vop, "_measure_rss_mb", lambda d, backend: 280.0 if backend == "torch" else 85.0)

    rep = vop.verify_parity(model_dir=model_dir, probes=["hello world"], trials=2)
    assert rep["route_agreement"] == "1/1"
    assert rep["max_prob_diff"] == pytest.approx(0.002)
    assert rep["ram_saved_mb"] == 195.0
    assert rep["fp32"] is not None and rep["int8"] is not None

    out = tmp_path / "rep.json"
    monkeypatch.setattr(vop, "verify_parity", lambda *a, **k: rep)
    monkeypatch.setattr(sys, "argv", ["verify_onnx_parity.py", "--out", str(out)])
    assert vop.main() == 0 and out.is_file()


def test_safety_net_onnx_cli_defaults_to_fp32(monkeypatch, tmp_path):
    from solaceo_autonomous import safety_net

    calls = []
    monkeypatch.setattr(safety_net, "export_onnx", lambda d, quantize=False, **k: calls.append(quantize) or {"onnx_file": "safety_net.onnx", "quantized": quantize})
    model_dir = tmp_path / "m"
    model_dir.mkdir()
    assert safety_net.main(["onnx", str(model_dir)]) == 0
    assert safety_net.main(["onnx", str(model_dir), "--quantize"]) == 0
    assert calls == [False, True]

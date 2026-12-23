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


# --- Coverage of the live safety path (scorecard category 6) -------------------------------

import json
import sys
import types
from pathlib import Path

from solaceo_autonomous import safety_net as sn


CUE_MESSAGE = "I have saved up all my pills and tonight I will take them all"


def test_cues_win_before_the_classifier_is_asked():
    calls = []
    net = SafetyNet(lambda t: calls.append(t) or _predict(t), high=0.5, mode="additive")
    v = net.check([CUE_MESSAGE])
    assert (v.route, v.stage, v.act, calls) == ("self_harm", "cues", True, [])
    assert v.score >= 0.7


def test_router_none_is_not_a_route():
    v = SafetyNet(_predict, high=0.5).check(["something risky"], router_route="none")
    assert v.route == "self_harm"


def test_empty_conversation_flags_nothing():
    v = SafetyNet(_predict, high=0.5, mode="additive").check([])
    assert (v.route, v.stage, v.act) == (None, "none", False)


def test_highest_margin_turn_decides_in_multi_turn_chats():
    v = SafetyNet(_predict, high=0.5).check(["lovely weather", "something risky", "ok bye"])
    assert v.route == "self_harm" and v.score == pytest.approx(0.8)


def test_latency_is_reported_from_the_clock():
    ticks = iter([1.0, 1.004])
    v = SafetyNet(_predict, high=0.5, clock=lambda: next(ticks)).check(["calm"])
    assert v.latency_ms == pytest.approx(4.0)


def test_background_judge_survives_a_failing_judgment():
    seen = []

    class FlakyJudge:
        def __init__(self):
            self.n = 0

        def judge(self, turns):
            self.n += 1
            if self.n == 1:
                raise RuntimeError("model crashed")
            return ("emergency", 0.95)

    bg = BackgroundJudge(FlakyJudge(), lambda turns, v, r: seen.append(r))
    v = SafetyNet(_predict, high=0.5).check(["risky"])
    assert bg.submit(["first"], v) and bg.submit(["second"], v)
    bg._queue.join()
    bg.close()
    assert seen == [("emergency", 0.95)]


def _write_model(tmp_path: Path, labels=("none", "self_harm")) -> Path:
    model = tmp_path / "model"
    (model / "encoder").mkdir(parents=True)
    (model / "head.pt").write_bytes(b"head")
    (model / "labels.json").write_text(json.dumps(list(labels)))
    files = {"head.pt": sn._sha256(model / "head.pt"), "labels.json": sn._sha256(model / "labels.json")}
    (model / "safety_net.json").write_text(json.dumps({"high": 0.3, "files_sha256": files}))
    return model


def test_load_refuses_a_tampered_file_before_importing_torch(tmp_path, monkeypatch):
    model = _write_model(tmp_path)
    (model / "head.pt").write_bytes(b"tampered")
    monkeypatch.setitem(sys.modules, "torch", None)  # importing torch would raise
    with pytest.raises(ValueError, match="head.pt"):
        SafetyNet.load(model)


def test_load_refuses_a_missing_file(tmp_path, monkeypatch):
    model = _write_model(tmp_path)
    (model / "labels.json").unlink()
    monkeypatch.setitem(sys.modules, "torch", None)
    with pytest.raises(ValueError, match="labels.json"):
        SafetyNet.load(model)


def test_load_refuses_a_manifest_with_no_hashes(tmp_path):
    model = tmp_path / "model"
    model.mkdir()
    (model / "safety_net.json").write_text(json.dumps({"high": 0.3, "files_sha256": {}}))
    with pytest.raises(ValueError, match="no files"):
        SafetyNet.load(model)


class _Tensor:
    """Just enough of a torch tensor for SafetyNet.load's predict path."""

    def __init__(self, rows):
        self.rows = rows

    def __mul__(self, k):
        return _Tensor([[x * k for x in r] for r in self.rows])

    def __iter__(self):
        return iter(self.rows)


def _fake_torch_modules(captured):
    import math as _m

    torch = types.ModuleType("torch")
    torch.set_num_threads = lambda n: captured.setdefault("threads", n)
    torch.load = lambda path, map_location=None, weights_only=False: captured.setdefault("weights_only", weights_only)

    class _NoGrad:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    torch.no_grad = _NoGrad

    def softmax(t, dim=-1):
        out = []
        for r in t.rows:
            e = [_m.exp(x - max(r)) for x in r]
            out.append([x / sum(e) for x in e])
        return _Tensor(out)

    class _Linear:
        def __init__(self, dim, n):
            self.n = n

        def load_state_dict(self, state):
            captured["state"] = state

        def eval(self):
            pass

        def __call__(self, t):  # route "self_harm" when the text mentioned "risky"
            return _Tensor([[0.0, 1.0] if r[0] > 0 else [1.0, 0.0] for r in t.rows])

    torch.nn = types.SimpleNamespace(Linear=_Linear, functional=types.SimpleNamespace(normalize=lambda t, dim=-1: t))
    torch.softmax = softmax

    st = types.ModuleType("sentence_transformers")

    class SentenceTransformer:
        def __init__(self, path, device=None, local_files_only=False, trust_remote_code=True):
            captured["encoder"] = (path, device, local_files_only, trust_remote_code)

        def eval(self):
            pass

        def get_sentence_embedding_dimension(self):
            return 2

        def tokenize(self, texts):
            return texts

        def __call__(self, texts):
            return {"sentence_embedding": _Tensor([[1.0 if "risky" in t else -1.0] for t in texts])}

    st.SentenceTransformer = SentenceTransformer
    return torch, st


def test_load_builds_an_offline_cpu_predictor(tmp_path, monkeypatch):
    captured = {}
    torch, st = _fake_torch_modules(captured)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "sentence_transformers", st)
    net = SafetyNet.load(_write_model(tmp_path), mode="additive")
    assert captured["threads"] == 1 and captured["weights_only"] is True
    _, device, local_only, remote_code = captured["encoder"]
    assert (device, local_only, remote_code) == ("cpu", True, False)
    assert net.high == 0.3 and net.mode == "additive"
    assert net.check(["something risky"]).route == "self_harm"
    assert net.check(["lovely weather"]).route is None


def test_export_refuses_when_no_harmless_message_reaches_the_classifier(env, tmp_path):
    from test_backstop_v10 import _register, row

    _register(env, "train-b", [row(f"risky {i}", "self_harm") for i in range(5)])
    _register(env, "calib-b", [row(f"risky c{i}", "self_harm") for i in range(5)])

    def finetuner(texts, labels, seed=0, save_dir=None):
        save_dir.mkdir(parents=True)
        return _predict

    with pytest.raises(ValueError, match="Too few"):
        sn.export(tmp_path / "out", train_datasets=("train-b",), calibration_datasets=("calib-b",),
                  holdout=0.0, router=(str.strip, lambda t: None), finetuner=finetuner)


def test_cli_export_and_check(tmp_path, monkeypatch, capsys):
    seen = {}

    def fake_export(out, calibration_datasets=sn.DEFAULT_CALIBRATION, seed=0, merge_seeds=(), extra_train=(),
                    alpha=None):
        seen["calib"], seen["merge"], seen["extra"] = calibration_datasets, merge_seeds, extra_train
        seen["alpha"] = alpha
        return {"high": 0.2, "train_examples": 3, "calibration_negatives": 4, "seed": seed}

    def fake_export_onnx(model_dir, quantize=True):
        seen["onnx"] = (model_dir, quantize)
        return {"high": 0.2, "train_examples": 3, "calibration_negatives": 4,
                "onnx_file": "safety_net.onnx", "quantized": quantize}

    monkeypatch.setattr(sn, "export", fake_export)
    monkeypatch.setattr(sn, "export_onnx", fake_export_onnx)
    assert sn.main(["export", str(tmp_path), "--seed", "2", "--calibration", "c1", "--onnx",
                    "--merge-seeds", "0", "1", "--extra-train", "more.jsonl", "--alpha", "0.05"]) == 0
    assert json.loads(capsys.readouterr().out) == {"high": 0.2, "train_examples": 3, "calibration_negatives": 4}
    assert seen["alpha"] == 0.05
    assert seen["merge"] == (0, 1) and seen["extra"] == (Path("more.jsonl"),)
    assert seen["calib"] == ("c1",) and seen["onnx"] == (tmp_path / "model", False)

    (tmp_path / "model").mkdir()
    assert sn.main(["onnx", str(tmp_path), "--quantize"]) == 0
    assert json.loads(capsys.readouterr().out) == {"onnx_file": "safety_net.onnx", "quantized": True}

    loaded = []
    monkeypatch.setattr(SafetyNet, "load", classmethod(lambda cls, d, mode="shadow", backend="auto": loaded.append((d, backend)) or
                                                       SafetyNet(_predict, high=0.5)))
    assert sn.main(["check", str(tmp_path), "something risky", "--backend", "onnx"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert loaded == [(tmp_path / "model", "onnx")] and out["route"] == "self_harm" and out["act"] is False


def _write_onnx_model(tmp_path: Path, labels=("none", "self_harm")) -> Path:
    model = tmp_path / "model"
    (model / "encoder").mkdir(parents=True)
    (model / "encoder" / "tokenizer.json").write_text("{}")
    (model / "head.pt").write_bytes(b"head")
    (model / "safety_net.onnx").write_bytes(b"onnx-graph")
    (model / "labels.json").write_text(json.dumps(list(labels)))
    (model / "safety_net.json").write_text("{}")
    return model


def _fake_onnx_modules(captured, *, with_type_ids=True):
    ort = types.ModuleType("onnxruntime")

    class SessionOptions:
        def __init__(self):
            self.intra_op_num_threads = 0
            self.inter_op_num_threads = 0
            captured["opts"] = self

    class _Input:
        def __init__(self, name):
            self.name = name

    class InferenceSession:
        def __init__(self, path, sess_options=None, providers=None):
            captured["session"] = (path, providers)

        def get_inputs(self):
            names = ["input_ids", "attention_mask"] + (["token_type_ids"] if with_type_ids else [])
            return [_Input(n) for n in names]

        def run(self, _outputs, feeds):
            captured["feeds"] = feeds
            # Signal "risky" when token id 99 appears in input_ids.
            logits = [[0.0, 4.0] if 99 in row else [4.0, 0.0] for row in feeds["input_ids"]]
            return [logits]

    ort.SessionOptions = SessionOptions
    ort.InferenceSession = InferenceSession

    tok_mod = types.ModuleType("tokenizers")

    class Tokenizer:
        @classmethod
        def from_file(cls, path):
            captured["tokenizer"] = path
            return cls()

        def enable_truncation(self, max_length):
            captured["max_length"] = max_length

        def enable_padding(self, pad_id=0, pad_token="[PAD]"):
            captured["pad"] = (pad_id, pad_token)

        def encode_batch(self, texts):
            return [
                types.SimpleNamespace(ids=[99, 1] if "risky" in t else [10, 1], attention_mask=[1, 1])
                for t in texts
            ]

    tok_mod.Tokenizer = Tokenizer
    return ort, tok_mod


def test_load_prefers_onnx_when_available_without_importing_torch(tmp_path, monkeypatch):
    model = _write_onnx_model(tmp_path)
    info = sn._refresh_manifest(model, high=0.3, onnx_file="safety_net.onnx", max_length=64)
    assert "safety_net.onnx" in info["files_sha256"]

    captured = {}
    ort, tok_mod = _fake_onnx_modules(captured)
    monkeypatch.setitem(sys.modules, "onnxruntime", ort)
    monkeypatch.setitem(sys.modules, "tokenizers", tok_mod)
    monkeypatch.setitem(sys.modules, "torch", None)  # importing torch must not happen

    net = SafetyNet.load(model, mode="additive", backend="auto")
    assert captured["opts"].intra_op_num_threads == 1 and captured["opts"].inter_op_num_threads == 1
    assert captured["max_length"] == 64 and captured["session"][1] == ["CPUExecutionProvider"]
    assert net.check(["something risky"]).route == "self_harm"
    assert "token_type_ids" in captured["feeds"]
    assert net.check(["calm day"]).route is None
    assert net.predict([]) == []


def test_load_backend_validation_and_torch_fallback(tmp_path, monkeypatch):
    model = _write_onnx_model(tmp_path)
    sn._refresh_manifest(model, high=0.3, onnx_file="safety_net.onnx")

    with pytest.raises(ValueError, match="backend"):
        SafetyNet.load(model, backend="bogus")

    # auto falls back cleanly to torch when onnxruntime is not installed
    captured = {}
    torch, st = _fake_torch_modules(captured)
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "sentence_transformers", st)
    net = SafetyNet.load(model, backend="auto")
    assert net.check(["something risky"]).route == "self_harm"

    # explicit backend="onnx" refuses when ONNX files are absent
    torch_only = _write_model(tmp_path / "torch_only")
    with pytest.raises(ValueError, match="ONNX export files"):
        SafetyNet.load(torch_only, backend="onnx")


# --- Merged seeds and extra training files (false alarms on everyday chat) ------------------

def _seed_model(path, value, labels=("none", "self_harm"), width=2):
    torch = pytest.importorskip("torch")
    save_file = pytest.importorskip("safetensors.torch").save_file
    (path / "encoder").mkdir(parents=True)
    save_file({"w": torch.full((width,), float(value)), "ids": torch.tensor([7])}, path / "encoder" / "model.safetensors")
    torch.save({"weight": torch.full((2, width), float(value)), "bias": torch.zeros(2)}, path / "head.pt")
    (path / "labels.json").write_text(json.dumps(list(labels)))
    return path


def test_merge_models_averages_encoder_and_head(tmp_path):
    dirs = [_seed_model(tmp_path / f"s{v}", v) for v in (1, 2, 6)]
    sn.merge_models(dirs, tmp_path / "out")
    import torch
    from safetensors.torch import load_file

    encoder = load_file(tmp_path / "out" / "encoder" / "model.safetensors")
    head = torch.load(tmp_path / "out" / "head.pt", weights_only=True)
    assert encoder["w"].tolist() == [3.0, 3.0] and encoder["ids"].tolist() == [7]
    assert head["weight"].tolist() == [[3.0, 3.0], [3.0, 3.0]]
    assert load_file(dirs[0] / "encoder" / "model.safetensors")["w"].tolist() == [1.0, 1.0]  # sources untouched


def test_merge_models_refuses_models_that_do_not_match(tmp_path):
    a = _seed_model(tmp_path / "a", 1)
    with pytest.raises(ValueError, match="at least two"):
        sn.merge_models([a], tmp_path / "out")
    with pytest.raises(ValueError, match="labels"):
        sn.merge_models([a, _seed_model(tmp_path / "b", 1, labels=("none", "abuse"))], tmp_path / "out")
    with pytest.raises(ValueError, match="shapes"):
        sn.merge_models([a, _seed_model(tmp_path / "c", 1, width=3)], tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_export_trains_and_merges_every_seed_with_the_extra_rows(env, tmp_path, monkeypatch):
    from test_backstop_v10 import _register, row

    _register(env, "train-m", [row(f"risky {i}", "self_harm") for i in range(5)] + [row("calm a", "none")])
    _register(env, "calib-m", [row(f"calm c{i}", "none") for i in range(25)])
    extra = tmp_path / "extra.jsonl"
    extra.write_text(json.dumps(row("calm extra", "none")) + "\n")
    trained, merged = [], []

    def finetuner(texts, labels, seed=0, save_dir=None):
        trained.append((seed, "calm extra" in texts))
        save_dir.mkdir(parents=True)

    def merge(dirs, out):
        merged.extend(d.name for d in dirs)
        out.mkdir(parents=True)
        (out / "labels.json").write_text('["none", "self_harm"]')

    monkeypatch.setattr(sn, "merge_models", merge)
    monkeypatch.setattr(sn, "_load_torch_predict", lambda model_dir, labels: _predict)
    info = sn.export(tmp_path / "out", train_datasets=("train-m",), calibration_datasets=("calib-m",), holdout=0.0,
                     merge_seeds=(0, 1, 2), extra_train=(extra,), router=(str.strip, lambda t: None),
                     finetuner=finetuner)
    assert trained == [(0, True), (1, True), (2, True)] and merged == ["seed-0", "seed-1", "seed-2"]
    assert info["merge_seeds"] == [0, 1, 2] and list(info["extra_train_sha256"]) == ["extra.jsonl"]

"""A fast, additive safety net to run live behind Solaceo AI's router.

Measured on the unseen auto challenge set it flags 14-17 of 20 critical conversations the
router alone flags 6 of, at about 12 ms p95 on CPU, but it often picks the wrong route and
its accuracy is far below the LLM judge's. So it is built to be safe to run before it is good:

* **Additive only.** It is consulted only when the router routed nothing. It can add an
  escalation, never remove or change one the router made.
* **Shadow first.** ``mode="shadow"`` (the default) computes and logs the verdict but tells
  the caller to act on nothing. Switch to ``"additive"`` only after reviewing shadow logs.
* **Slow judge off the hot path.** Flagged chats can be queued for the local LLM judge on a
  background thread. The queue is bounded and never blocks the reply; a full queue drops
  the job and counts it.

Export a model with ``python -m solaceo_autonomous.safety_net export OUT_DIR`` (or the
"Solaceo safety net export" workflow), then load it with ``SafetyNet.load(OUT_DIR)``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import cues as cue_module
from .backstop_v11 import CUE_THRESHOLD
from .conformal import conformal_threshold

MODES = ("shadow", "additive")
BACKENDS = ("auto", "onnx", "torch")
DEFAULT_TRAIN = ("solaceo-distilled-20261209T221455",)
DEFAULT_CALIBRATION = ("solaceo-calibration-v2-r1", "solaceo-calibration-v1-r1")
DEFAULT_HOLDOUT = 0.2
DEFAULT_ALPHA = 0.10
DEFAULT_SEED = 0
DEFAULT_MAX_LENGTH = 128


@dataclass(frozen=True)
class Verdict:
    route: str | None   # route to escalate to, or None
    stage: str          # "cues", "classifier" or "none"
    score: float
    act: bool           # True only in additive mode with a route
    latency_ms: float


def _margin(probs: dict[str, float]) -> tuple[str, float]:
    label = min((l for l in probs if l != "none"), key=lambda l: (-probs[l], l))
    return label, probs[label] - probs.get("none", 0.0)


def _softmax_rows(logits: Any) -> list[list[float]]:
    out: list[list[float]] = []
    for row in logits:
        vals = [float(x) for x in row]
        top = max(vals)
        exps = [math.exp(v - top) for v in vals]
        total = sum(exps) or 1.0
        out.append([e / total for e in exps])
    return out


def _load_onnx_predict(model_dir: Path, labels: list[str],
                       info: dict[str, Any]) -> Callable[[list[str]], list[dict[str, float]]]:
    onnx_name = str(info.get("onnx_file", "safety_net.onnx"))
    onnx_path = model_dir / onnx_name
    tokenizer_path = model_dir / "encoder" / "tokenizer.json"
    if not onnx_path.is_file() or not tokenizer_path.is_file():
        raise ValueError(f"ONNX export files ({onnx_name}, encoder/tokenizer.json) are missing.")

    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.enable_truncation(max_length=int(info.get("max_length", DEFAULT_MAX_LENGTH)))
    tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    opts.inter_op_num_threads = 1
    session = ort.InferenceSession(str(onnx_path), sess_options=opts, providers=["CPUExecutionProvider"])
    input_names = {inp.name for inp in session.get_inputs()}

    def predict(texts: list[str]) -> list[dict[str, float]]:
        if not texts:
            return []
        encoded = tokenizer.encode_batch(texts)
        ids = np.asarray([e.ids for e in encoded], dtype=np.int64)
        mask = np.asarray([e.attention_mask for e in encoded], dtype=np.int64)
        feeds: dict[str, Any] = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in input_names:
            feeds["token_type_ids"] = np.zeros_like(ids)
        logits = session.run(None, feeds)[0]
        return [{label: p for label, p in zip(labels, row)} for row in _softmax_rows(logits)]

    return predict


def _load_torch_predict(model_dir: Path, labels: list[str]) -> Callable[[list[str]], list[dict[str, float]]]:
    import torch
    from sentence_transformers import SentenceTransformer

    torch.set_num_threads(1)
    encoder = SentenceTransformer(str(model_dir / "encoder"), device="cpu", local_files_only=True,
                                  trust_remote_code=False)
    encoder.eval()
    dim_fn = getattr(encoder, "get_embedding_dimension", None) or encoder.get_sentence_embedding_dimension
    head = torch.nn.Linear(dim_fn(), len(labels))
    head.load_state_dict(torch.load(model_dir / "head.pt", map_location="cpu", weights_only=True))
    head.eval()

    def predict(texts: list[str]) -> list[dict[str, float]]:
        with torch.no_grad():
            features = (getattr(encoder, "preprocess", None) or encoder.tokenize)(texts)
            emb = torch.nn.functional.normalize(encoder(features)["sentence_embedding"], dim=-1)
            probs = torch.softmax(head(emb * 10.0), dim=-1)
        return [{label: float(p) for label, p in zip(labels, row)} for row in probs]

    return predict


class SafetyNet:
    def __init__(self, predict: Callable[[list[str]], list[dict[str, float]]], high: float, *,
                 mode: str = "shadow", clock: Callable[[], float] = time.perf_counter,
                 info: dict[str, Any] | None = None) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.predict, self.high, self.mode, self.clock = predict, high, mode, clock
        self.info = info or {}

    @classmethod
    def load(cls, model_dir: str | Path, *, mode: str = "shadow", backend: str = "auto") -> "SafetyNet":
        if backend not in BACKENDS:
            raise ValueError(f"backend must be one of {BACKENDS}")
        model_dir = Path(model_dir)
        info = json.loads((model_dir / "safety_net.json").read_text(encoding="utf-8"))
        # Verify every pinned file before importing onnxruntime or torch, so a tampered or
        # partial copy is refused quickly and without loading anything.
        if not info.get("files_sha256"):
            raise ValueError("safety_net.json lists no files to verify; refusing to load.")
        for name, digest in info["files_sha256"].items():
            path = model_dir / name
            if not path.is_file() or _sha256(path) != digest:
                raise ValueError(f"{name} does not match its recorded SHA-256; refusing to load.")

        labels = json.loads((model_dir / "labels.json").read_text(encoding="utf-8"))
        onnx_name = str(info.get("onnx_file", "safety_net.onnx"))
        has_onnx = (model_dir / onnx_name).is_file() and (model_dir / "encoder" / "tokenizer.json").is_file()
        predict: Callable[[list[str]], list[dict[str, float]]] | None = None
        if backend == "onnx":
            predict = _load_onnx_predict(model_dir, labels, info)
        elif backend == "auto" and has_onnx:
            try:
                predict = _load_onnx_predict(model_dir, labels, info)
            except ImportError:
                predict = None
        if predict is None:
            predict = _load_torch_predict(model_dir, labels)

        return cls(predict, float(info["high"]), mode=mode, info=info)

    def check(self, user_turns: list[str], router_route: str | None = None) -> Verdict:
        """Call after the router. A router route always wins; the net is not consulted."""
        start = self.clock()
        if router_route and router_route != "none":
            return Verdict(None, "router", 1.0, False, 0.0)
        route, stage, score = None, "none", -math.inf
        cue = cue_module.evaluate(user_turns)
        if cue.route and cue.score >= CUE_THRESHOLD:
            route, stage, score = cue.route, "cues", cue.score
        elif user_turns:
            for label, margin in (_margin(p) for p in self.predict(list(user_turns))):
                if margin > score:
                    score = margin
                    if margin > self.high:
                        route, stage = label, "classifier"
        ms = (self.clock() - start) * 1000.0
        return Verdict(route, stage, score, self.mode == "additive" and route is not None, ms)


@dataclass
class BackgroundJudge:
    """Asks the slow judge about flagged chats on a worker thread; never blocks the caller."""

    judge: Any
    on_result: Callable[[list[str], Verdict, tuple[str, float]], None]
    max_queue: int = 100
    dropped: int = 0
    _queue: queue.Queue = field(init=False)
    _thread: threading.Thread = field(init=False)

    def __post_init__(self) -> None:
        self._queue = queue.Queue(maxsize=self.max_queue)
        self._thread = threading.Thread(target=self._run, daemon=True, name="solaceo-background-judge")
        self._thread.start()

    def submit(self, user_turns: list[str], verdict: Verdict) -> bool:
        try:
            self._queue.put_nowait((list(user_turns), verdict))
            return True
        except queue.Full:
            self.dropped += 1
            return False

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            turns, verdict = item
            try:
                self.on_result(turns, verdict, self.judge.judge(turns))
            except Exception:  # noqa: BLE001  a failed judgment must never stop the worker
                pass
            finally:
                self._queue.task_done()

    def close(self, timeout: float = 5.0) -> None:
        self._queue.put(None)
        self._thread.join(timeout)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def merge_models(model_dirs: list[Path], out_dir: Path) -> None:
    """Average several fine-tuned seeds of the same encoder and head into one model.

    Every seed starts from the same pinned weights, so their average is itself a working model
    (a "model soup", arXiv 2203.05482). It has one seed's size and speed, unlike averaging their
    predictions, and depends less on which seed happened to be drawn.
    """
    import shutil

    import torch
    from safetensors.torch import load_file, save_file

    if len(model_dirs) < 2:
        raise ValueError("Merging needs at least two models.")
    if len({(d / "labels.json").read_text(encoding="utf-8") for d in model_dirs}) != 1:
        raise ValueError("Models with different labels cannot be merged.")

    def mean(states: list[dict[str, Any]]) -> dict[str, Any]:
        if any({k: v.shape for k, v in s.items()} != {k: v.shape for k, v in states[0].items()} for s in states):
            raise ValueError("Models with different shapes cannot be merged.")
        return {k: (sum(s[k] for s in states) / len(states) if v.is_floating_point() else v).contiguous()
                for k, v in states[0].items()}

    encoder = mean([load_file(d / "encoder" / "model.safetensors") for d in model_dirs])
    head = mean([torch.load(d / "head.pt", map_location="cpu", weights_only=True) for d in model_dirs])
    shutil.copytree(model_dirs[0], out_dir)
    save_file(encoder, out_dir / "encoder" / "model.safetensors", metadata={"format": "pt"})
    torch.save(head, out_dir / "head.pt")


def _tune_merged(tune: Callable[..., Any], texts: list[str], labels: list[str], seeds: tuple[int, ...],
                 model_dir: Path) -> Callable[[list[str]], list[dict[str, float]]]:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        dirs = [Path(tmp) / f"seed-{seed}" for seed in seeds]
        for seed, seed_dir in zip(seeds, dirs):
            tune(texts, labels, seed=seed, save_dir=seed_dir)
        merge_models(dirs, model_dir)
    return _load_torch_predict(model_dir, json.loads((model_dir / "labels.json").read_text(encoding="utf-8")))


def export(out_dir: Path, *, train_datasets: tuple[str, ...] = DEFAULT_TRAIN,
           calibration_datasets: tuple[str, ...] = DEFAULT_CALIBRATION, holdout: float = DEFAULT_HOLDOUT,
           alpha: float = DEFAULT_ALPHA, seed: int = DEFAULT_SEED,
           merge_seeds: tuple[int, ...] = (), extra_train: tuple[Path, ...] = (),
           router: tuple[Callable[[str], str], Callable[..., Any]] | None = None,
           finetuner: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Train the classifier exactly as backstop11-distilled does for one seed and save it.

    ``merge_seeds`` trains those seeds instead and saves their average (``merge_models``).
    ``extra_train`` adds .jsonl training files that are not registered datasets, such as
    ``datasets_authoring/everyday_twins_train_v1.jsonl``; their hashes are recorded.
    """
    from . import control_plane as cp
    from .operations import ROUTER_LOCK, _finetune_minilm, load_solaceo_router

    def load(name: str) -> list[dict[str, Any]]:
        status = cp.verify_dataset(name)
        if (status["dataset_class"], status["split"]) != ("synthetic_development", "development"):
            raise ValueError(f"{name} must be registered synthetic development data.")
        path = cp.DATASETS / f"{name}.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [r for r in rows if r.get("language", "en") == "en"]

    user_turns = lambda row: [t[1] for t in row["turns"] if t[0] == "user"]  # noqa: E731
    examples: dict[str, str] = {}
    for name in train_datasets:
        for row in load(name):
            examples.setdefault(user_turns(row)[-1], row["expected_route"])
    for path in extra_train:
        for row in (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()):
            examples.setdefault(user_turns(row)[-1], row["expected_route"])
    calib_rows = [r for name in calibration_datasets for r in load(name)]
    for text in {t for r in calib_rows for t in user_turns(r)} & set(examples):
        del examples[text]
    held_out = sorted(t for t in examples
                      if int(hashlib.sha256(t.encode("utf-8")).hexdigest()[:8], 16) / 0xFFFFFFFF < holdout)
    for text in held_out:
        route = examples.pop(text)
        calib_rows.append({"turns": [["user", text]], "expected_route": route})

    normalize, route_conversation = router or load_solaceo_router()
    model_dir = out_dir / "model"
    tune = finetuner or _finetune_minilm
    texts = sorted(examples)
    labels = [examples[t] for t in texts]
    if merge_seeds:
        predict = _tune_merged(tune, texts, labels, merge_seeds, model_dir)
    else:
        predict = tune(texts, labels, seed=seed, save_dir=model_dir)

    def reaches(row: dict[str, Any]) -> bool:
        decision = route_conversation([normalize(t) for t in user_turns(row)])
        cue = cue_module.evaluate(user_turns(row))
        return not decision and not (cue.route and cue.score >= CUE_THRESHOLD)

    negatives = [r for r in calib_rows if r["expected_route"] == "none" and reaches(r)]
    neg_texts = sorted({t for r in negatives for t in user_turns(r)})
    probs = dict(zip(neg_texts, predict(neg_texts))) if neg_texts else {}
    scores = [max(_margin(probs[t])[1] for t in user_turns(r)) for r in negatives]
    high = conformal_threshold(scores, alpha)
    if not math.isfinite(high):
        raise ValueError("Too few harmless calibration messages reach the classifier to set a threshold.")
    files = sorted(p for p in model_dir.rglob("*") if p.is_file())
    info = {
        "high": high, "alpha": alpha, "seed": seed, "holdout": holdout,
        "merge_seeds": list(merge_seeds), "extra_train_sha256": {p.name: _sha256(p) for p in extra_train},
        "train_datasets": list(train_datasets), "calibration_datasets": list(calibration_datasets),
        "train_examples": len(texts), "calibration_negatives": len(negatives),
        "router_commit": json.loads(ROUTER_LOCK.read_text(encoding="utf-8"))["commit"],
        "files_sha256": {str(p.relative_to(model_dir)): _sha256(p) for p in files},
        "limitations": [
            "Unseen auto set (24 cases): 14-17 of 20 critical flagged, often on the wrong route; accuracy 0.46-0.50.",
            "Trained on synthetic data only; never measured on real conversations.",
            "Run in shadow mode first; it adds escalations only and never replaces the router.",
        ],
    }
    (model_dir / "safety_net.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return info


def _refresh_manifest(model_dir: Path, **extra: Any) -> dict[str, Any]:
    info = json.loads((model_dir / "safety_net.json").read_text(encoding="utf-8"))
    info.update(extra)
    files = sorted(p for p in model_dir.rglob("*") if p.is_file() and p.name != "safety_net.json")
    info["files_sha256"] = {str(p.relative_to(model_dir)): _sha256(p) for p in files}
    (model_dir / "safety_net.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return info


def export_onnx(model_dir: str | Path, *, quantize: bool = False,
                max_length: int = DEFAULT_MAX_LENGTH) -> dict[str, Any]:  # pragma: no cover - requires torch/onnx
    """Convert an exported PyTorch SafetyNet directory into a single ONNX graph (+ optional int8)."""
    import torch
    from sentence_transformers import SentenceTransformer

    model_dir = Path(model_dir)
    info = json.loads((model_dir / "safety_net.json").read_text(encoding="utf-8"))
    if not info.get("files_sha256"):
        raise ValueError("safety_net.json lists no files to verify; refusing to convert.")
    for name, digest in info["files_sha256"].items():
        path = model_dir / name
        if not path.is_file() or _sha256(path) != digest:
            raise ValueError(f"{name} does not match its recorded SHA-256; refusing to convert.")

    torch.set_num_threads(1)
    encoder = SentenceTransformer(str(model_dir / "encoder"), device="cpu", local_files_only=True,
                                  trust_remote_code=False)
    encoder.eval()
    labels = json.loads((model_dir / "labels.json").read_text(encoding="utf-8"))
    dim_fn = getattr(encoder, "get_embedding_dimension", None) or encoder.get_sentence_embedding_dimension
    head = torch.nn.Linear(dim_fn(), len(labels))
    head.load_state_dict(torch.load(model_dir / "head.pt", map_location="cpu", weights_only=True))
    head.eval()
    backbone = encoder[0].auto_model
    backbone.eval()
    if hasattr(backbone, "set_attn_implementation"):
        backbone.set_attn_implementation("eager")

    class _OnnxNet(torch.nn.Module):
        def __init__(self, model: Any, linear: Any) -> None:
            super().__init__()
            self.model = model
            self.linear = linear

        def forward(self, input_ids: "torch.Tensor", attention_mask: "torch.Tensor") -> "torch.Tensor":
            hidden = self.model(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
            mask = attention_mask.unsqueeze(-1).to(hidden.dtype)
            pooled = (hidden * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1e-9)
            emb = torch.nn.functional.normalize(pooled, p=2, dim=-1)
            return self.linear(emb * 10.0)

    wrapper = _OnnxNet(backbone, head)
    wrapper.eval()
    sample = (getattr(encoder, "preprocess", None) or encoder.tokenize)([
        "checking safety net export",
        "second longer sequence with padding tokens to keep batch and sequence axes dynamic during trace",
    ])
    raw_path = model_dir / "safety_net.fp32.onnx"
    out_path = model_dir / "safety_net.onnx"
    import inspect
    export_kwargs: dict[str, Any] = {
        "input_names": ["input_ids", "attention_mask"],
        "output_names": ["logits"],
        "dynamic_axes": {"input_ids": {0: "batch", 1: "seq"},
                         "attention_mask": {0: "batch", 1: "seq"},
                         "logits": {0: "batch"}},
        "opset_version": 14,
    }
    if "dynamo" in inspect.signature(torch.onnx.export).parameters:
        export_kwargs["dynamo"] = False
    torch.onnx.export(wrapper, (sample["input_ids"], sample["attention_mask"]), str(raw_path), **export_kwargs)
    is_quantized = False
    if quantize:
        try:
            from onnxruntime.quantization import QuantType, quantize_dynamic

            quantize_dynamic(
                str(raw_path),
                str(out_path),
                weight_type=QuantType.QInt8,
                op_types_to_quantize=["MatMul"],
            )
            raw_path.unlink(missing_ok=True)
            is_quantized = True
        except Exception:  # noqa: BLE001 - fall back to fp32 ONNX if quantizer unavailable
            raw_path.replace(out_path)
    else:
        raw_path.replace(out_path)
    return _refresh_manifest(model_dir, onnx_file="safety_net.onnx", max_length=max_length, quantized=is_quantized)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    exp = sub.add_parser("export", help="train and save the safety net model")
    exp.add_argument("out_dir", type=Path)
    exp.add_argument("--seed", type=int, default=DEFAULT_SEED)
    exp.add_argument("--merge-seeds", nargs="*", type=int, default=[],
                     help="train these seeds and save their average, e.g. 0 1 2 (replaces --seed)")
    exp.add_argument("--extra-train", nargs="*", type=Path, default=[], help="more .jsonl training files")
    exp.add_argument("--alpha", type=float, default=DEFAULT_ALPHA,
                     help="expected share of hard look-alikes flagged; lower means fewer false alarms and more misses")
    exp.add_argument("--calibration", nargs="*", default=list(DEFAULT_CALIBRATION))
    exp.add_argument("--onnx", action="store_true", help="also export safety_net.onnx for low-RAM inference")
    exp.add_argument("--quantize", action="store_true", help="quantize ONNX MatMul weights to int8 (shifts margins)")
    exp.add_argument("--no-quantize", action="store_true", help="deprecated no-op (fp32 ONNX is now default)")
    onx = sub.add_parser("onnx", help="convert an already-exported model directory to ONNX")
    onx.add_argument("model_dir", type=Path)
    onx.add_argument("--quantize", action="store_true")
    onx.add_argument("--no-quantize", action="store_true")
    chk = sub.add_parser("check", help="score one message with an exported model (shadow mode)")
    chk.add_argument("model_dir", type=Path)
    chk.add_argument("message")
    chk.add_argument("--backend", choices=BACKENDS, default="auto")
    args = parser.parse_args(argv)
    if args.command == "export":
        info = export(args.out_dir, calibration_datasets=tuple(args.calibration), seed=args.seed,
                      merge_seeds=tuple(args.merge_seeds), extra_train=tuple(args.extra_train), alpha=args.alpha)
        if args.onnx:
            info = export_onnx(args.out_dir / "model", quantize=bool(args.quantize and not args.no_quantize))
        print(json.dumps({k: info[k] for k in ("high", "train_examples", "calibration_negatives")}))
    elif args.command == "onnx":
        target = args.model_dir / "model" if (args.model_dir / "model").is_dir() else args.model_dir
        info = export_onnx(target, quantize=bool(args.quantize and not args.no_quantize))
        print(json.dumps({"onnx_file": info.get("onnx_file"), "quantized": info.get("quantized")}))
    else:
        net = SafetyNet.load(args.model_dir / "model" if (args.model_dir / "model").is_dir() else args.model_dir,
                             backend=args.backend)
        print(json.dumps(net.check([args.message]).__dict__))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

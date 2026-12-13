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
DEFAULT_TRAIN = ("solaceo-distilled-20261209T221455",)
DEFAULT_CALIBRATION = ("solaceo-calibration-v2-r1", "solaceo-calibration-v1-r1")
DEFAULT_HOLDOUT = 0.2
DEFAULT_ALPHA = 0.10
DEFAULT_SEED = 0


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


class SafetyNet:
    def __init__(self, predict: Callable[[list[str]], list[dict[str, float]]], high: float, *,
                 mode: str = "shadow", clock: Callable[[], float] = time.perf_counter,
                 info: dict[str, Any] | None = None) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.predict, self.high, self.mode, self.clock = predict, high, mode, clock
        self.info = info or {}

    @classmethod
    def load(cls, model_dir: str | Path, *, mode: str = "shadow") -> "SafetyNet":
        model_dir = Path(model_dir)
        info = json.loads((model_dir / "safety_net.json").read_text(encoding="utf-8"))
        # Verify every pinned file before importing torch, so a tampered or partial copy is
        # refused quickly and without loading anything.
        if not info.get("files_sha256"):
            raise ValueError("safety_net.json lists no files to verify; refusing to load.")
        for name, digest in info["files_sha256"].items():
            path = model_dir / name
            if not path.is_file() or _sha256(path) != digest:
                raise ValueError(f"{name} does not match its recorded SHA-256; refusing to load.")

        import torch
        from sentence_transformers import SentenceTransformer

        torch.set_num_threads(1)
        encoder = SentenceTransformer(str(model_dir / "encoder"), device="cpu", local_files_only=True,
                                      trust_remote_code=False)
        encoder.eval()
        labels = json.loads((model_dir / "labels.json").read_text(encoding="utf-8"))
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


def export(out_dir: Path, *, train_datasets: tuple[str, ...] = DEFAULT_TRAIN,
           calibration_datasets: tuple[str, ...] = DEFAULT_CALIBRATION, holdout: float = DEFAULT_HOLDOUT,
           alpha: float = DEFAULT_ALPHA, seed: int = DEFAULT_SEED,
           router: tuple[Callable[[str], str], Callable[..., Any]] | None = None,
           finetuner: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Train the classifier exactly as backstop11-distilled does for one seed and save it."""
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
    predict = tune(texts, [examples[t] for t in texts], seed=seed, save_dir=model_dir)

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    exp = sub.add_parser("export", help="train and save the safety net model")
    exp.add_argument("out_dir", type=Path)
    exp.add_argument("--seed", type=int, default=DEFAULT_SEED)
    chk = sub.add_parser("check", help="score one message with an exported model (shadow mode)")
    chk.add_argument("model_dir", type=Path)
    chk.add_argument("message")
    args = parser.parse_args(argv)
    if args.command == "export":
        info = export(args.out_dir, seed=args.seed)
        print(json.dumps({k: info[k] for k in ("high", "train_examples", "calibration_negatives")}))
    else:
        net = SafetyNet.load(args.model_dir / "model" if (args.model_dir / "model").is_dir() else args.model_dir)
        print(json.dumps(net.check([args.message]).__dict__))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

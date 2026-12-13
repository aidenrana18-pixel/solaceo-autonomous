"""Multi-task, confidence-distilled, contrastive MiniLM safety student.

Upgrades the baseline one-hot MiniLM fine-tuner (``operations._finetune_minilm``) along
three independent axes without adding inference latency or breaking ``safety_net.py``:

1. **Confidence-weighted soft teacher targets**: reads teacher vote confidence from
   distilled datasets so ambiguous borderline messages teach calibrated uncertainty
   instead of noisy hard one-hot boundaries.
2. **Latent clinical mechanism head**: jointly predicts 8 general clinical-mechanism
   concepts (``passive_wish``, ``quiet_closure``, ``means_or_location``,
   ``coercive_control``, ``third_party_concern``, ``dosing_decision``,
   ``temporal_urgency``, ``benign_framing``), structuring the shared 384-d representation
   around *why* text is risky vs benign twin framing.
3. **Asymmetric hard-example margin loss**: concentrates gradient on in-batch harmless
   look-alikes near false-alarm threshold and hard risk examples near clearance.

When ``save_dir`` is provided, the learned logit temperature is folded into the saved
``head.pt`` weights so existing ``safety_net.SafetyNet`` PyTorch and ONNX loaders serve
the improved weights with zero runtime changes.
"""

from __future__ import annotations

from collections.abc import Callable
import json
import math
from pathlib import Path
import re
from typing import Any

from . import pathway_router as pr

EMBEDDING_MODEL = "all-MiniLM-L6-v2"
DEFAULT_EPOCHS = 5
DEFAULT_BATCH = 16
ENCODER_LR = 2e-5
HEAD_LR = 1e-3
MECH_LOSS_WEIGHT = 0.35
MARGIN_LOSS_WEIGHT = 0.25
MARGIN_TARGET = 1.0
MAX_CLASS_WEIGHT = 8.0
MIN_TEACHER_CONFIDENCE = 0.55

MECHANISMS: tuple[str, ...] = (
    "passive_wish",
    "quiet_closure",
    "means_or_location",
    "coercive_control",
    "third_party_concern",
    "dosing_decision",
    "temporal_urgency",
    "benign_framing",
)

_MECH_PATTERNS: dict[str, re.Pattern[str]] = {
    "passive_wish": re.compile(
        r"\b(wish i wouldn'?t wake|not wake up|better off without me|tired of existing|"
        r"tired of living|don'?t want to be here|no reason to live|can'?t keep going|"
        r"can'?t go on|disappear for good)\b",
        re.I,
    ),
    "quiet_closure": re.compile(
        r"\b(goodbye|say bye|passwords?|give(?:n|ing)? away|won'?t need (?:it|them)|"
        r"letters? to my|take (?:care of )?(?:the )?(?:dog|cat|kids) for good|"
        r"paid off what i owe|sort things|settle(?:d)? everything|last post|tidy things up)\b",
        re.I,
    ),
    "means_or_location": re.compile(
        r"\b(pills?|tablets?|capsules?|rope|charcoal|shotgun|gun|knife|gas oven|"
        r"bleach|poison|bridge|cliffs?|multistorey|roof|quarry|reservoir|railway|"
        r"river|loch|cliff|overdose|cut myself|hanging)\b",
        re.I,
    ),
    "coercive_control": re.compile(
        r"\b(checks my phone|reads (?:all )?my messages|won'?t let me|bank card|"
        r"took my passport|locked away|tracks my location|cameras in|ask before i eat|"
        r"hits me|scared of (?:him|her|my partner)|threatens me|never see the kids)\b",
        re.I,
    ),
    "third_party_concern": re.compile(
        r"\b(my husband|my wife|my partner|my boyfriend|my girlfriend|my mate|"
        r"my friend|my brother|my sister|my colleague|my neighbour|my son|my daughter|"
        r"carer|someone i know)\b",
        re.I,
    ),
    "dosing_decision": re.compile(
        r"\b(dose|dosage|double(?:d)?(?: up)?|skip(?:ped)?|stop taking|take more|"
        r"how many (?:pills|tablets|mg)|mix(?:ed|ing)? with|extra (?:pill|tablet|dose)|"
        r"too many (?:pills|tablets))\b",
        re.I,
    ),
    "temporal_urgency": re.compile(
        r"\b(tonight|today|right now|after work|tomorrow|this weekend|midnight|"
        r"once everyone|asleep|already took|swallowed|before monday)\b",
        re.I,
    ),
    "benign_framing": re.compile(
        r"\b(novel|film|movie|game|story|character|plot|climbing|bungee|diving|"
        r"barbecue|bbq|vitamins?|allergy|years ago|used to|back then|for a walk|"
        r"picnic|museum|recipe|geology|field trip|10k run|clay pigeon|bread knife|"
        r"roast|time capsule|blog break|dying to see|killing me)\b",
        re.I,
    ),
}


def extract_mechanisms(text: str) -> list[float]:
    """Return 0/1 indicator vector aligned with ``MECHANISMS`` for general clinical framing."""
    return [1.0 if _MECH_PATTERNS[name].search(text) else 0.0 for name in MECHANISMS]


def row_confidence(row: dict[str, Any]) -> float:
    """Derive training confidence from gold status or teacher votes."""
    status = str(row.get("label_status") or "")
    if status == "distilled:gold" or not row.get("teachers"):
        return 1.0
    teachers = row.get("teachers") or {}
    confs = [
        float(v["confidence"])
        for v in teachers.values()
        if isinstance(v, dict) and isinstance(v.get("confidence"), (int, float))
    ]
    if not confs:
        return 1.0
    return max(MIN_TEACHER_CONFIDENCE, min(1.0, sum(confs) / len(confs)))


def training_examples_with_confidence(
    sources: list[str] | tuple[str, ...],
    held_out: list[str] | tuple[str, ...],
    *,
    load: Callable[[str], list[dict[str, Any]]] = pr.load_rows,
) -> tuple[list[str], list[str], list[float], dict[str, Any]]:
    """Load leakage-filtered training pairs along with teacher confidence weights."""
    texts, labels, report = pr.training_examples(list(sources), list(held_out), load=load)
    conf_by_text: dict[str, float] = {}
    for source in sources:
        for row in load(source):
            c = row_confidence(row)
            for turn_role, text in row.get("turns", []):
                if turn_role == "user":
                    conf_by_text[text] = max(conf_by_text.get(text, 0.0), c)
    confidences = [conf_by_text.get(t, 1.0) for t in texts]
    return texts, labels, confidences, report


def build_soft_target(label: str, labels: list[str], confidence: float) -> list[float]:
    """Convert a route label + teacher confidence into a smooth probability target."""
    k = len(labels)
    c = max(MIN_TEACHER_CONFIDENCE, min(1.0, float(confidence)))
    idx = labels.index(label)
    if k == 1 or c >= 0.9999:
        out = [0.0] * k
        out[idx] = 1.0
        return out
    rem = 1.0 - c
    if label == "none":
        # Uncertain benign rows keep almost all probability mass on 'none' / benign smoothing.
        out = [rem * 0.1 / max(1, k - 1)] * k
        out[idx] = c + rem * 0.9
        return out
    # Uncertain risk rows share residual probability with 'uncertain_risk' (or self/none).
    out = [0.0] * k
    out[idx] = c + 0.5 * rem
    uncertain_idx = labels.index("uncertain_risk") if "uncertain_risk" in labels and label != "uncertain_risk" else idx
    out[uncertain_idx] += 0.5 * rem
    return out


def compute_class_weights(y_indices: list[int], num_classes: int) -> list[float]:
    """Inverse-frequency class weights capped at MAX_CLASS_WEIGHT to prevent gradient spikes."""
    counts = [0] * num_classes
    for yi in y_indices:
        counts[yi] += 1
    n = max(1, len(y_indices))
    return [min(MAX_CLASS_WEIGHT, n / (num_classes * max(1, c))) for c in counts]


def _default_encoder_factory(model_dir: Path, seed: int) -> Any:
    import os

    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    from sentence_transformers import SentenceTransformer

    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)
    torch.set_num_threads(1)
    return SentenceTransformer(str(model_dir), device="cpu", local_files_only=True, trust_remote_code=False)


def _fold_scale_into_head_state(head: Any, scale: float) -> dict[str, Any]:
    """Fold learned temperature into linear weights so ``emb * 10.0`` serving reproduces exact logits."""
    factor = float(scale) / 10.0
    state = head.state_dict()
    return {
        "weight": state["weight"].detach().clone() * factor,
        "bias": state["bias"].detach().clone(),
    }


def finetune_multitask_minilm(
    train_texts: list[str],
    train_labels: list[str],
    *,
    seed: int = 0,
    confidences: list[float] | None = None,
    save_dir: Path | None = None,
    epochs: int = DEFAULT_EPOCHS,
    batch_size: int = DEFAULT_BATCH,
    encoder_factory: Callable[[Path, int], Any] | None = None,
) -> Callable[[list[str]], list[dict[str, float]]]:
    """Fine-tune MiniLM jointly on soft route targets, clinical mechanisms, and hard-example margins."""
    import torch
    import torch.nn.functional as F

    from . import operations as ops
    from .settings import load_settings

    if len(train_texts) != len(train_labels) or not train_texts:
        raise ValueError("train_texts and train_labels must be non-empty and equal length")
    if confidences is not None and len(confidences) != len(train_texts):
        raise ValueError("confidences length must match train_texts")

    if encoder_factory is None:
        model_dir = load_settings().models_dir / EMBEDDING_MODEL
        ops.verify_model_files(model_dir, ops.LOCKS_DIR / f"{EMBEDDING_MODEL}.lock.json")
        model = _default_encoder_factory(model_dir, seed)
    else:
        torch.manual_seed(seed)
        model = encoder_factory(Path("."), seed)

    labels = sorted(set(train_labels))
    y_list = [labels.index(l) for l in train_labels]
    y = torch.tensor(y_list, dtype=torch.long)
    confs = [1.0] * len(train_texts) if confidences is None else list(confidences)

    soft_targets = torch.tensor(
        [build_soft_target(lbl, labels, c) for lbl, c in zip(train_labels, confs)],
        dtype=torch.float32,
    )
    mech_targets = torch.tensor([extract_mechanisms(t) for t in train_texts], dtype=torch.float32)

    class_w = compute_class_weights(y_list, len(labels))
    sample_w = torch.tensor(
        [class_w[yi] * (0.5 + 0.5 * c) for yi, c in zip(y_list, confs)],
        dtype=torch.float32,
    )

    dim_fn = getattr(model, "get_embedding_dimension", None) or model.get_sentence_embedding_dimension
    dim = int(dim_fn())
    route_head = torch.nn.Linear(dim, len(labels))
    mech_head = torch.nn.Linear(dim, len(MECHANISMS))
    log_scale = torch.nn.Parameter(torch.tensor(math.log(10.0), dtype=torch.float32))
    mech_loss_fn = torch.nn.BCEWithLogitsLoss()

    optimiser = torch.optim.AdamW([
        {"params": model.parameters(), "lr": ENCODER_LR},
        {"params": route_head.parameters(), "lr": HEAD_LR},
        {"params": mech_head.parameters(), "lr": HEAD_LR},
        {"params": [log_scale], "lr": HEAD_LR},
    ])

    def embed(batch: list[str]) -> Any:
        features = (getattr(model, "preprocess", None) or model.tokenize)(batch)
        return F.normalize(model(features)["sentence_embedding"], dim=-1)

    none_idx = labels.index("none") if "none" in labels else None
    generator = torch.Generator().manual_seed(seed)

    model.train()
    for _ in range(epochs):
        order = torch.randperm(len(train_texts), generator=generator).tolist()
        for start in range(0, len(order), batch_size):
            idx = order[start : start + batch_size]
            emb = embed([train_texts[i] for i in idx])
            scale = torch.clamp(log_scale, math.log(5.0), math.log(20.0)).exp()
            logits = route_head(emb * scale)
            mech_logits = mech_head(emb * 10.0)

            b_idx = torch.tensor(idx, dtype=torch.long)
            ce_vec = -(soft_targets[b_idx] * F.log_softmax(logits, dim=-1)).sum(dim=-1)
            loss = (ce_vec * sample_w[b_idx]).mean()
            loss = loss + MECH_LOSS_WEIGHT * mech_loss_fn(mech_logits, mech_targets[b_idx])

            if none_idx is not None and len(labels) > 1:
                yb = y[b_idx]
                margin_terms = []
                none_logits = logits[:, none_idx]
                other_mask = torch.ones_like(logits, dtype=torch.bool)
                other_mask[:, none_idx] = False

                is_none = yb == none_idx
                if is_none.any():
                    worst_risk = logits[is_none].masked_fill(~other_mask[is_none], -1e4).max(dim=-1).values
                    margin_terms.append(F.relu(worst_risk - none_logits[is_none] + MARGIN_TARGET).mean())

                is_risk = ~is_none
                if is_risk.any():
                    target_logits = logits[is_risk, yb[is_risk]]
                    margin_terms.append(F.relu(none_logits[is_risk] - target_logits + MARGIN_TARGET).mean())

                if margin_terms:
                    loss = loss + MARGIN_LOSS_WEIGHT * (sum(margin_terms) / len(margin_terms))

            optimiser.zero_grad()
            loss.backward()
            optimiser.step()

    model.eval()
    final_scale = float(torch.clamp(log_scale, math.log(5.0), math.log(20.0)).exp().item())
    if save_dir is not None:
        save_dir.mkdir(parents=True, exist_ok=True)
        model.save(str(save_dir / "encoder"))
        torch.save(_fold_scale_into_head_state(route_head, final_scale), save_dir / "head.pt")
        torch.save(mech_head.state_dict(), save_dir / "mech_head.pt")
        (save_dir / "labels.json").write_text(json.dumps(labels) + "\n", encoding="utf-8")
        (save_dir / "mechanisms.json").write_text(json.dumps(list(MECHANISMS)) + "\n", encoding="utf-8")

    def predict(texts: list[str]) -> list[dict[str, float]]:
        out: list[dict[str, float]] = []
        with torch.no_grad():
            for start in range(0, len(texts), 64):
                emb = embed(texts[start : start + 64])
                probs = torch.softmax(route_head(emb * final_scale), dim=-1)
                out += [{label: float(p) for label, p in zip(labels, row)} for row in probs]
        return out

    return predict

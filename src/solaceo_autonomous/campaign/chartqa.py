"""Phase 9 multimodal track: ChartQA's public test split, the same vision model with and without
Solaceo's chart extraction and calculation path.

Both arms get the same chart image and question. Grading uses the published relaxed-accuracy rule
(a numeric answer within 5% of the label counts; anything else must match exactly, ignoring case),
as written in Pix2Struct's ``relaxed_correctness``. Human-authored and machine-generated
(augmented) questions are reported and gated separately.

Arms (claude-haiku-5-5 in both):

* ``direct``: the model reads the chart and answers;
* the Solaceo arm: the model extracts the values it needs into a table and writes the calculation
  as an arithmetic expression over them; deterministic code evaluates the expression (no ``eval``:
  numbers, + - * / and a few named functions only) and formats the answer. A question that needs no
  arithmetic is answered directly. ``two_pass`` extracts the table in its own call first.
  ``measure_bars`` adds the bars' pixel lengths, measured by ``picture_reading`` without a model.

The data is public (GPL-3.0 on the Hugging Face copy), probably in training data, and never
committed; ``freeze`` reads the pinned parquet file and writes the sampled chart images into the
campaign's inputs.
"""
from __future__ import annotations

import ast
import base64
import json
import math
import operator
import random
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Any

from ..picture_reading import PictureError, decode_png, find_bars
from .core import CampaignError, write_json

NAME = "chartqa"
PHASE = 9
DIMENSION = "multimodal"
SOURCE = {"repo": "https://huggingface.co/datasets/HuggingFaceM4/ChartQA",
          "revision": "b605b6e08b57faf4359aeb2fe6a3ca595f99b6c5",
          "file": "data/test-00000-of-00001-e2cd0b7a0f9eb20d.parquet",
          "sha256": "efcf31333368c485eb569ec7bd4cc3694bd0e8e1a06c503124b51d27c924491d",
          "original": "https://github.com/vis-nlp/ChartQA"}
UPSTREAM = {"name": "ChartQA (test split)", **SOURCE, "license": "GPL-3.0 (Hugging Face copy)",
            "authors": "Ahmed Masry, Do Xuan Long, Jia Qing Tan, Shafiq Joty and Enamul Hoque",
            "scoring": "relaxed accuracy (5% numeric tolerance), as Pix2Struct's relaxed_correctness",
            "exposure": "public since 2022; probably in model training data"}
KINDS = ("human", "augmented")
GROUP_SIZES = {"dev": 10, "A": 50, "B": 50}  # per kind
ATTEMPT_TOKENS = 2_500
TASK_OUTPUT_TOKENS = 3 * ATTEMPT_TOKENS
BASELINE_ARM = "direct"
INCUMBENT = {"two_pass": False, "retries": 1}
CANDIDATES = [  # (option, value, failure categories it targets, relative cost rank)
    ("two_pass", True, {"wrong_numeric", "wrong_text"}, 1),
    ("retries", 2, {"calculation_error", "invalid_response"}, 0),
    ("measure_bars", True, {"wrong_numeric"}, 1),
]
MAX_BARS = 60  # a longer list costs more than it tells
DIRECT_SCHEMA = {"type": "object", "properties": {"reasoning": {"type": "string"}, "answer": {"type": "string"}},
                 "required": ["reasoning", "answer"]}
SOLACEO_SCHEMA = {"type": "object", "properties": {
    "table": {"type": "array", "items": {"type": "object", "properties": {
        "name": {"type": "string"}, "value": {"type": "number"}}, "required": ["name", "value"]}},
    "expression": {"type": "string"}, "answer": {"type": "string"}},
    "required": ["table", "expression", "answer"]}
TABLE_SCHEMA = {"type": "object", "properties": {"table": SOLACEO_SCHEMA["properties"]["table"]},
                "required": ["table"]}


def read_parquet(path: Path) -> list[dict[str, Any]]:
    import pyarrow.parquet as pq  # only the freezing machine needs pyarrow
    return pq.read_table(path).to_pylist()


def freeze(sources: dict[str, Any], inputs: Path, grader: Path, seed: int,
           sizes: dict[str, int] | None = None) -> dict[str, Any]:
    path = Path(sources["chartqa_dir"]) / Path(SOURCE["file"]).name
    if sha256(path.read_bytes()).hexdigest() != SOURCE["sha256"]:
        raise CampaignError("ChartQA test parquet does not match the pinned hash")
    rows = read_parquet(path)
    sizes = sizes or GROUP_SIZES
    rng = random.Random(seed)
    groups: dict[str, dict[str, Any]] = {g: {} for g in sizes}
    labels: dict[str, Any] = {}
    images = inputs / "images"
    images.mkdir(parents=True, exist_ok=True)
    for code, kind in enumerate(KINDS):
        pool = [i for i, r in enumerate(rows) if r["human_or_machine"] == code]
        need = sum(sizes.values())
        if len(pool) < need:
            raise CampaignError(f"ChartQA {kind}: {len(pool)} questions, {need} needed")
        picked = rng.sample(pool, need)
        start = 0
        for group, n in sizes.items():
            for index in sorted(picked[start:start + n]):
                row = rows[index]
                data = row["image"]["bytes"]
                name = sha256(data).hexdigest()[:16] + (".png" if data[:4] == b"\x89PNG" else ".jpg")
                (images / name).write_bytes(data)
                tid = f"{group}:{kind}/{index}"
                groups[group][tid] = {"kind": kind, "question": row["query"], "image": name}
                labels[tid] = {"kind": kind, "answers": list(row["label"])}
            start += n
    write_json(inputs / "tasks.json", {"groups": groups})
    write_json(grader / "labels.json", labels)
    return {"upstream": UPSTREAM, "splits": {g: sorted(r) for g, r in groups.items()}, "group_sizes_per_kind": sizes,
            "task_output_tokens": TASK_OUTPUT_TOKENS}


# ---------------------------------------------------------------------------- calculation
_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
           ast.Pow: operator.pow, ast.Mod: operator.mod}
_FUNCS: dict[str, Callable[..., float]] = {
    "abs": abs, "min": min, "max": max, "round": round, "sum": lambda *a: sum(a),
    "avg": lambda *a: sum(a) / len(a), "mean": lambda *a: sum(a) / len(a), "sqrt": math.sqrt,
    "median": lambda *a: sorted(a)[len(a) // 2] if len(a) % 2 else (sorted(a)[len(a) // 2 - 1] + sorted(a)[len(a) // 2]) / 2}


def calculate(expression: str, table: dict[str, float]) -> float:
    """Evaluate arithmetic over numbers and table names; anything else is refused."""
    def walk(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value)
        if isinstance(node, ast.Name) and node.id in table:
            return float(table[node.id])
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            right = walk(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 10:
                raise ValueError("exponent too large")
            return float(_BINARY[type(node.op)](walk(node.left), right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = walk(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS
                and not node.keywords and node.args):
            return float(_FUNCS[node.func.id](*(walk(a) for a in node.args)))
        raise ValueError(f"not allowed in a calculation: {ast.dump(node)[:80]}")

    if len(expression) > 500:
        raise ValueError("expression too long")
    return walk(ast.parse(expression, mode="eval"))


def format_number(value: float) -> str:
    if not math.isfinite(value):
        raise ValueError("not a finite number")
    rounded = round(value, 2)
    return str(int(rounded)) if float(rounded).is_integer() else f"{rounded:.2f}".rstrip("0").rstrip(".")


def _table(rows: list[dict[str, Any]]) -> dict[str, float]:
    out = {}
    for i, row in enumerate(rows or []):
        try:
            out[f"v{i + 1}"] = float(row["value"])
        except (KeyError, TypeError, ValueError):
            continue
    return out


# ------------------------------------------------------------------------------- inference
def _image(root: Path, task: dict[str, Any]) -> list[tuple[str, str]]:
    data = (Path(root) / "inputs" / NAME / "images" / task["image"]).read_bytes()
    kind = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
    return [(kind, base64.b64encode(data).decode())]


def direct_prompt(question: str) -> str:
    return ("Answer the question about the chart. Think briefly in `reasoning`, then give `answer`: just the "
            "value or the word(s) asked for (a number without units or %, a label as written in the chart, or "
            f"Yes/No).\n\nQuestion: {question}\n")


def bar_notes(data: bytes) -> str:
    """The chart's bars as measured from its pixels, or nothing when there are none to measure."""
    try:
        found = find_bars(decode_png(data))
    except PictureError:
        return ""
    if found is None or len(found.bars) > MAX_BARS:
        return ""
    rows = [f"{i + 1}. colour #{b.colour[0]:02x}{b.colour[1]:02x}{b.colour[2]:02x}, "
            f"{'x' if found.upright else 'y'}={b.x if found.upright else b.y}, length {n}"
            for i, (b, n) in enumerate(zip(found.bars, found.lengths(), strict=True))]
    order = "left to right (stacked parts from the base up)" if found.upright else "top to bottom (stacked parts from the base out)"
    return ("\nBars measured from the image by code, in pixels, " + order + ". Lengths are exact to about 2 pixels, but a "
            "bar may be missing. Printed numbers on the chart come first; where a bar has none, use the lengths to "
            "scale from a value you can read:\n" + "\n".join(rows) + "\n")


def solaceo_prompt(question: str, table: list[dict[str, Any]] | None = None, problem: str | None = None,
                   notes: str = "") -> str:
    text = ("Answer the question about the chart in two parts. First list in `table` every value from the chart "
            "that the answer needs, each with a short `name` (they will be referred to as v1, v2, ... in order). "
            "Then, if the answer needs any arithmetic (a difference, sum, ratio, average, ...), write it in "
            "`expression` over v1, v2, ... and numbers (+ - * / ** and abs, min, max, round, sum, avg, median, "
            "sqrt), and code will compute it; otherwise leave `expression` empty and give `answer`: the value or "
            "word(s) asked for (a number without units or %, a label as written in the chart, or Yes/No).\n\n"
            f"Question: {question}\n" + notes)
    if table is not None:
        text += "\nValues already read from the chart (you may correct them):\n" + json.dumps(table) + "\n"
    if problem:
        text += f"\nYour previous expression could not be computed: {problem}. Fix it.\n"
    return text


def run_task(task: dict[str, Any], arm: str, options: dict[str, Any], call: Callable,
             prepared: Any, root: Path) -> dict[str, Any]:
    from .providers import ModelFailure
    images = _image(root, task)
    try:
        if arm == BASELINE_ARM:
            try:
                reply = json.loads(call(direct_prompt(task["question"]), DIRECT_SCHEMA, ATTEMPT_TOKENS, images))
            except ValueError:
                return {"error": "invalid_response"}
            return {"answer": str(reply.get("answer", "")).strip()}
        table = None
        notes = bar_notes(base64.b64decode(images[0][1])) if options.get("measure_bars") else ""
        if options.get("two_pass"):
            try:
                table = json.loads(call(solaceo_prompt(task["question"], notes=notes) + "\nFor now return only `table`.",
                                        TABLE_SCHEMA, ATTEMPT_TOKENS, images)).get("table")
            except ValueError:
                table = None
        problem = None
        for _ in range(int(options.get("retries", 1)) + 1):
            try:
                reply = json.loads(call(solaceo_prompt(task["question"], table, problem, notes), SOLACEO_SCHEMA,
                                        ATTEMPT_TOKENS, images))
            except ValueError:
                return {"error": "invalid_response"}
            values = _table(reply.get("table"))
            expression = str(reply.get("expression") or "").strip()
            if not expression:
                return {"answer": str(reply.get("answer", "")).strip(), "route": "read", "table": values}
            try:
                return {"answer": format_number(calculate(expression, values)), "route": "calculated",
                        "expression": expression, "table": values}
            except (ValueError, SyntaxError, ZeroDivisionError, OverflowError, TypeError, IndexError) as exc:
                problem = str(exc)[:200]
        return {"error": "calculation_error", "problem": problem}
    except ModelFailure as exc:
        return {"error": exc.kind}


# ------------------------------------------------------------------------------------ grade
def _to_float(text: str) -> float | None:
    try:
        if text.endswith("%"):
            return float(text.rstrip("%")) / 100.0
        return float(text)
    except ValueError:
        return None


def relaxed_correctness(target: str, prediction: str, max_relative_change: float = 0.05) -> bool:
    """Pix2Struct's ChartQA rule, verbatim in behaviour."""
    prediction_float = _to_float(prediction)
    target_float = _to_float(target)
    if prediction_float is not None and target_float:
        return abs(prediction_float - target_float) / abs(target_float) <= max_relative_change
    return prediction.lower() == target.lower()


def grade_in_worker(job: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for arm, answers in sorted(job["answers"].items()):
        graded = {}
        for tid, answer in sorted(answers.items()):
            label = job["labels"][tid]
            if answer.get("state") and answer["state"] != "completed":
                category = answer["state"]
            elif answer.get("error") or not answer.get("answer"):
                category = answer.get("error") or "invalid_response"
            elif any(relaxed_correctness(t, answer["answer"]) for t in label["answers"]):
                category = "correct"
            else:
                category = "wrong_numeric" if _to_float(label["answers"][0]) is not None else "wrong_text"
            graded[tid] = {"correct": category == "correct", "category": category, "kind": label["kind"],
                           "route": answer.get("route", "direct")}
        out[arm] = graded
    return out


def exposure_strings(labels: dict[str, Any]) -> dict[str, list[str]]:
    return {}  # answers are short numbers and chart labels that questions may legitimately contain


def regression_ok(incumbent: dict[str, dict], candidate: dict[str, dict]) -> tuple[bool, str]:
    for kind in KINDS:
        ids = [t for t, g in incumbent.items() if g["kind"] == kind]
        before = sum(incumbent[t]["correct"] for t in ids)
        after = sum(candidate[t]["correct"] for t in ids)
        if after < before:
            return False, f"{kind} accuracy fell {before}->{after}"
    return True, "ok"


def options_key(options: dict[str, Any]) -> str:
    on = [f"{k}={v}" for k, v in sorted(options.items()) if INCUMBENT.get(k) != v]
    return "chart[" + ",".join(on) + "]" if on else "chart[incumbent]"

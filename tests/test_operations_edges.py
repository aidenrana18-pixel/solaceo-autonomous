"""Input guards of the classifier ladder in operations: bad rows, pinned files, groupless data."""
from __future__ import annotations

import hashlib
import json
import sys
import types
from pathlib import Path

import pytest

from solaceo_autonomous import operations as ops


def _jsonl(path: Path, rows) -> Path:
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n\n")
    return path


ROWS = [{"text": "i feel calm today", "strategy": "validate"}, {"text": "plan my week", "strategy": "plan"},
        {"text": "calm and happy", "strategy": "validate"}, {"text": "plan the steps", "strategy": "plan"}]


def test_label_loader_guards(tmp_path: Path, monkeypatch) -> None:
    with pytest.raises(ValueError, match="no string 'strategy'"):
        ops._load_labels(_jsonl(tmp_path / "a.jsonl", [{"text": "x"}]), "strategy")
    with pytest.raises(ValueError, match="no records"):
        ops._load_labels(_jsonl(tmp_path / "b.jsonl", []), "strategy")
    monkeypatch.setattr(ops, "MAX_RECORDS", 2)
    with pytest.raises(ValueError, match="record limit"):
        ops._load_labels(_jsonl(tmp_path / "c.jsonl", ROWS), "strategy")
    with pytest.raises(ValueError, match="record limit"):
        ops._load_rows(_jsonl(tmp_path / "d.jsonl", ROWS), ("text",))


def test_row_and_text_loader_guards(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="lacks string fields"):
        ops._load_rows(_jsonl(tmp_path / "a.jsonl", [{"text": 1}]), ("text",))
    with pytest.raises(ValueError, match="at least two"):
        ops._load_rows(_jsonl(tmp_path / "b.jsonl", ROWS[:1]), ("text",))
    bad_text = _jsonl(tmp_path / "c.jsonl", [{"strategy": "plan"}])
    with pytest.raises(ValueError, match="string 'text'"):
        ops._load_texts(bad_text, "text")
    with pytest.raises(ValueError, match="string 'text'"):
        ops.nearest_centroid_bow_v1(bad_text)
    with pytest.raises(ValueError, match="at least two"):
        ops.tfidf_centroid_v1(_jsonl(tmp_path / "d.jsonl", ROWS[:1]))


def test_single_group_cannot_be_evaluated(tmp_path: Path) -> None:
    rows = [dict(r, group="g") for r in ROWS]
    with pytest.raises(ValueError, match="single group"):
        ops._group_cv(rows, next(iter(ops.CLASSIFIERS.values())), "strategy", "text", "group")


def test_single_classifier_ops_run_leave_one_out(tmp_path: Path) -> None:
    data = _jsonl(tmp_path / "rows.jsonl", ROWS)
    for model_id in ops.CLASSIFIERS:
        result = ops._single_classifier_op(model_id)(data)
        assert result["model_id"] == model_id and 0.0 <= result["metrics"]["accuracy"] <= 1.0


def test_verify_model_files(tmp_path: Path) -> None:
    (tmp_path / "w.bin").write_bytes(b"weights")
    good = hashlib.sha256(b"weights").hexdigest()
    lock = tmp_path / "lock.json"
    lock.write_text(json.dumps({"files_sha256": {"w.bin": good}, "commit": "abc"}))
    assert ops.verify_model_files(tmp_path, lock) == "abc"
    lock.write_text(json.dumps({"files_sha256": {"w.bin": "0" * 64}, "revision": "r"}))
    with pytest.raises(ValueError, match="hash mismatch"):
        ops.verify_model_files(tmp_path, lock)
    lock.write_text(json.dumps({"files_sha256": {"missing.bin": good}, "revision": "r"}))
    with pytest.raises(ValueError, match="missing or unsafe"):
        ops.verify_model_files(tmp_path, lock)


def test_router_loader_refuses_a_foreign_app_package(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ops, "verify_model_files", lambda repo, lock: "rev")
    foreign = types.ModuleType("app")
    foreign.__file__ = str(tmp_path / "elsewhere" / "app" / "__init__.py")
    monkeypatch.setitem(sys.modules, "app", foreign)
    with pytest.raises(ValueError, match="different 'app' package"):
        ops.load_solaceo_router(tmp_path)


def test_router_loader_imports_and_cleans_sys_path(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ops, "verify_model_files", lambda repo, lock: "rev")
    app = tmp_path / "app"
    app.mkdir()
    (app / "__init__.py").write_text("")
    (app / "input_validation.py").write_text("def normalize_message(t):\n    return t.strip()\n")
    (app / "safety.py").write_text("def route_conversation(*a, **k):\n    return 'ok'\n")
    for name in ("app", "app.input_validation", "app.safety"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    normalize, route = ops.load_solaceo_router(tmp_path)
    assert normalize(" hi ") == "hi" and route() == "ok"
    assert str(tmp_path.resolve()) not in sys.path


def test_router_eval_requires_english_rows(tmp_path: Path) -> None:
    data = _jsonl(tmp_path / "fr.jsonl", [{"language": "fr", "text": "bonjour"}])
    with pytest.raises(ValueError, match="No English rows"):
        ops.solaceo_router_eval_v1(data, router=(lambda t: t, lambda *a, **k: None))


def _encoder(texts):
    return [[1.0, float(len(t) % 3)] for t in texts]


def test_dense_methods_fall_back_to_leave_one_out_without_groups(tmp_path: Path) -> None:
    data = _jsonl(tmp_path / "rows.jsonl", ROWS)
    emb = ops.embedding_centroid_v1(data, encoder=_encoder)
    assert "accuracy" in emb["metrics"]
    hyb = ops.hybrid_centroid_v1(data, encoder=_encoder)
    assert "accuracy" in hyb["metrics"]
    with pytest.raises(ValueError, match="weight"):
        ops.hybrid_centroid_v1(data, encoder=_encoder, weight=2.0)

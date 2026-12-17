"""Command-line entry points of small modules: argument handling and output files only."""
from __future__ import annotations

import dataclasses
import importlib.util
import json
from pathlib import Path

from solaceo_autonomous import neural_status, perturb, promotion_gate, spelling_evaluation


def test_spelling_review_cli_reports_insufficient_evidence(tmp_path: Path, capsys) -> None:
    report, package = tmp_path / "r.json", tmp_path / "p.json"
    report.write_text("{}")
    package.write_text("{}")
    assert spelling_evaluation.main([str(report), str(package)]) == 2
    assert json.loads(capsys.readouterr().out) == {"decision": "insufficient_evidence"}


def test_neural_status_cli_writes_a_file(tmp_path: Path) -> None:
    out = tmp_path / "s" / "status.json"
    assert neural_status.main(["--out", str(out)]) == 0
    assert "note" in json.loads(out.read_text())


def test_perturb_cli_writes_each_kind(tmp_path: Path, capsys) -> None:
    kinds = list(perturb.KINDS)[:2]
    assert perturb.main(["solaceo-v1-dev", "--out-dir", str(tmp_path), "--kinds", ",".join(kinds)]) == 0
    for kind in kinds:
        rows = [json.loads(line) for line in (tmp_path / f"solaceo-v1-dev~{kind}.jsonl").read_text().splitlines()]
        assert rows and all(r["perturbation"] == kind and r["id"].endswith(f"~{kind}") for r in rows)


def test_promotion_gate_cli(tmp_path: Path, monkeypatch, capsys) -> None:
    assert promotion_gate.main([]) == 2
    spec = importlib.util.spec_from_file_location("pg_fixtures", Path(__file__).with_name("test_promotion_gate.py"))
    fixtures = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixtures)
    request = dataclasses.asdict(fixtures._request(decision_id="cli-decision-001"))
    path = tmp_path / "request.json"
    path.write_text(json.dumps(request))
    monkeypatch.setattr(promotion_gate, "DECISIONS_DIR", tmp_path / "decisions")
    code = promotion_gate.main([str(path)])
    out = json.loads(capsys.readouterr().out)
    assert code == (0 if out["approved"] else 1)
    assert Path(out["path"]).parent == tmp_path / "decisions"

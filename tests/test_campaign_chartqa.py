"""Phase 9 ChartQA track: pinned data, images reach the model, safe calculation, the published
relaxed-accuracy rule, per-kind gates and a reproducible end-to-end campaign."""
from __future__ import annotations

import json
import re
from hashlib import sha256

import pytest

from solaceo_autonomous.campaign import chartqa, runner
from solaceo_autonomous.campaign.budget import Budget
from solaceo_autonomous.campaign.core import CampaignError
from solaceo_autonomous.campaign.providers import ModelFailure, ScriptedModel
from solaceo_autonomous.campaign.worker import handle

PNG = b"\x89PNG\r\n\x1a\n"


def _rows(n=150):
    rows = []
    for i in range(2 * n):
        a, b = i + 10, 2 * i + 3
        rows.append({"image": {"bytes": PNG + f"chart {a} {b}".encode(), "path": None},
                     "query": f"[{i}] What is the difference between the two bars?", "label": [str(b - a)],
                     "human_or_machine": i % 2})
    return rows


@pytest.fixture()
def chart_dir(tmp_path, monkeypatch):
    path = tmp_path / "cq" / "test-00000-of-00001-e2cd0b7a0f9eb20d.parquet"
    path.parent.mkdir()
    path.write_bytes(b"stand-in")
    monkeypatch.setitem(chartqa.SOURCE, "sha256", sha256(path.read_bytes()).hexdigest())
    monkeypatch.setattr(chartqa, "read_parquet", lambda p: _rows())
    return path.parent


class ImageModel(ScriptedModel):
    """Reads the two bar values from the stand-in image; does the subtraction wrong on its own on
    every third chart, but reads values correctly, so a computed expression is always right."""

    def __init__(self):
        super().__init__(lambda p, s: None, model_id="claude-haiku-5-5")
        self.images_seen = 0

    def complete(self, prompt, schema, max_tokens, images=None):
        import base64

        from solaceo_autonomous.campaign.providers import Reply
        self.images_seen += bool(images)
        a, b = map(int, re.search(rb"chart (\d+) (\d+)", base64.b64decode(images[0][1])).groups())
        i = int(re.search(r"\[(\d+)\]", prompt).group(1))
        props = schema["properties"]
        if "expression" in props:
            value = {"table": [{"name": "a", "value": a}, {"name": "b", "value": b}], "expression": "v2 - v1",
                     "answer": ""}
        elif "table" in props:
            value = {"table": [{"name": "a", "value": a}]}
        else:
            value = {"reasoning": "", "answer": str(b - a + (5 if i % 3 == 0 else 0))}
        return Reply(json.dumps(value), 10, 10, self.usd_per_call)


class InProcessBackend:
    name = "in-process-test"

    def run(self, job, timeout_s):
        if job["kind"] == "probe_network":
            return {"network": False}, 0.0
        return json.loads(json.dumps(handle(job))), 0.0


def test_chartqa_track_end_to_end(tmp_path, chart_dir):
    root = tmp_path / "c"
    backend = InProcessBackend()
    caps = {"chartqa": {"paid_usd": "1", "modal_usd": "1"}}
    manifest = runner.freeze_campaign(
        root, name="cq", seed=4, proofwriter_archive=None, quixbugs_repo=None, original_manifest=None,
        run_job=lambda j: backend.run(j, 60)[0], model_id="claude-haiku-5-5", track_caps=caps,
        sizes={"chartqa": {"dev": 4, "A": 20, "B": 20}}, extra_sources={"chartqa_dir": chart_dir})
    section = manifest["tracks"]["chartqa"]
    assert section["phase"] == 9 and len(section["splits"]["A"]) == 40
    tasks = json.loads((root / "inputs/chartqa/tasks.json").read_text())["groups"]
    assert "label" not in json.dumps(tasks) and len(list((root / "inputs/chartqa/images").iterdir())) == 88
    model = ImageModel()
    ctx = runner.Context(root=root, manifest=manifest, model=model, backend=backend, budget=Budget({}, caps), workers=2)
    ev = runner.run_campaign(ctx, ["chartqa"])["tracks"]["chartqa"]
    assert ev["state"] == "completed", ev.get("reason")
    assert model.images_seen == model.calls or model.images_seen > 0
    for kind in chartqa.KINDS:
        for group in ("A", "B"):
            g = ev["by_category"][kind]["groups"][group]
            assert g["candidate"]["k"] == 20 and g["baseline"]["k"] < 20
    assert ev["gate_passed"] and ev["solaceo_routes"] == {"calculated": {"correct": 80, "n": 80}}
    prompts = (root / "receipts/chartqa.prompts.jsonl").read_text()
    assert "images_sha256" in prompts and "iVBOR" not in prompts  # image hashes logged, not image data
    assert runner.verify_reproduction(ctx)["byte_identical"]


def test_freeze_refusals(tmp_path, chart_dir):
    with pytest.raises(CampaignError, match="needed"):
        chartqa.freeze({"chartqa_dir": chart_dir}, tmp_path / "i", tmp_path / "g", 1, {"dev": 200})
    (chart_dir / "test-00000-of-00001-e2cd0b7a0f9eb20d.parquet").write_bytes(b"x")
    with pytest.raises(CampaignError, match="pinned hash"):
        chartqa.freeze({"chartqa_dir": chart_dir}, tmp_path / "i", tmp_path / "g", 1)


def test_calculation_is_arithmetic_only():
    table = {"v1": 10.0, "v2": 4.0}
    assert chartqa.calculate("(v1 - v2) / v2 * 100", table) == 150.0
    assert chartqa.calculate("avg(v1, v2) + median(1, 2, 3, 4) + max(v1, 3) + -v2", table) == 15.5
    assert chartqa.calculate("round(sqrt(16)) + abs(-1) + sum(1, 2) + 7 % 4 + mean(2, 4) + median(1, 5, 9)", {}) == 19
    for bad in ("__import__('os')", "v3", "v1.real", "2 ** 99", "'a'", "x" * 501, "min()", "v1 if v2 else 1"):
        with pytest.raises((ValueError, SyntaxError)):
            chartqa.calculate(bad, table)
    assert chartqa.format_number(3.0) == "3" and chartqa.format_number(0.456) == "0.46"
    assert chartqa.format_number(2.5) == "2.5"
    with pytest.raises(ValueError):
        chartqa.format_number(float("inf"))
    assert chartqa._table([{"name": "a", "value": 2}, {"name": "b"}, {"value": "x"}]) == {"v1": 2.0}


def test_relaxed_accuracy_and_grading():
    assert chartqa.relaxed_correctness("100", "104") and not chartqa.relaxed_correctness("100", "106")
    assert chartqa.relaxed_correctness("50%", "0.51") and chartqa.relaxed_correctness("Yes", "yes")
    assert not chartqa.relaxed_correctness("0", "0.01") and chartqa.relaxed_correctness("0", "0")
    labels = {t: {"kind": "human", "answers": ["12"]} for t in "abcde"}
    labels["f"] = {"kind": "augmented", "answers": ["Asia"]}
    answers = {"a": {"answer": "12.4", "route": "calculated"}, "b": {"answer": "15"}, "c": {"error": "refusal"},
               "d": {"state": "infra_failed"}, "e": {"answer": ""}, "f": {"answer": "Europe"}}
    graded = chartqa.grade_in_worker({"labels": labels, "answers": {"x": answers}})["x"]
    assert {t: g["category"] for t, g in graded.items()} == {
        "a": "correct", "b": "wrong_numeric", "c": "refusal", "d": "infra_failed", "e": "invalid_response",
        "f": "wrong_text"}
    assert graded["a"]["route"] == "calculated" and graded["b"]["route"] == "direct"
    assert chartqa.regression_ok(graded, graded) == (True, "ok")
    assert not chartqa.regression_ok(graded, {**graded, "a": {**graded["a"], "correct": False}})[0]
    assert chartqa.options_key(chartqa.INCUMBENT) == "chart[incumbent]"
    assert chartqa.options_key({**chartqa.INCUMBENT, "two_pass": True}) == "chart[two_pass=True]"
    assert chartqa.exposure_strings(labels) == {}


def test_run_task_paths(tmp_path):
    (tmp_path / "inputs/chartqa/images").mkdir(parents=True)
    (tmp_path / "inputs/chartqa/images/x.jpg").write_bytes(b"\xff\xd8jpeg")
    task = {"question": "q", "image": "x.jpg", "kind": "human"}
    seen = []

    def replying(*values):
        it = iter(values)

        def call(prompt, schema, tokens, images=None):
            seen.append(images[0][0])
            v = next(it)
            return v if isinstance(v, str) else json.dumps(v)
        return call

    assert chartqa.run_task(task, "direct", {}, replying("bad"), None, tmp_path) == {"error": "invalid_response"}
    assert seen == ["image/jpeg"]
    read = chartqa.run_task(task, "s", {"retries": 0}, replying({"table": [], "expression": "", "answer": "Asia"}),
                            None, tmp_path)
    assert read["answer"] == "Asia" and read["route"] == "read"
    fixed = chartqa.run_task(task, "s", {"retries": 1, "two_pass": True}, replying(
        "oops", {"table": [{"name": "a", "value": 3}], "expression": "v9", "answer": ""},
        {"table": [{"name": "a", "value": 3}], "expression": "v1 * 2", "answer": ""}), None, tmp_path)
    assert fixed["answer"] == "6" and fixed["route"] == "calculated"
    failed = chartqa.run_task(task, "s", {"retries": 0}, replying({"table": [], "expression": "1/0", "answer": ""}),
                              None, tmp_path)
    assert failed["error"] == "calculation_error"
    assert chartqa.run_task(task, "s", {}, replying("bad"), None, tmp_path) == {"error": "invalid_response"}

    def refuse(*_a, **_k):
        raise ModelFailure("refusal")

    assert chartqa.run_task(task, "direct", {}, refuse, None, tmp_path) == {"error": "refusal"}


def test_claude_provider_sends_images_before_text(monkeypatch):
    from solaceo_autonomous import planner_provider as pp
    sent = {}

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            return json.dumps({"content": [{"type": "text", "text": '{"answer": "7"}'}], "stop_reason": "end_turn",
                               "usage": {"input_tokens": 1700, "output_tokens": 5}}).encode()

    def opener(request, timeout):
        sent["body"] = json.loads(request.data)
        return Response()

    monkeypatch.setattr(pp.urllib.request, "urlopen", opener)
    provider = pp.ClaudeCodingProvider("k" * 30, pp.CHEAPEST_CLAUDE_MODEL)
    big = "A" * 300_000  # an image larger than the text limit still fits: it is budgeted as image tokens
    text = provider.complete_json_text("Read the chart.", {"type": "object", "properties": {"answer": {"type": "string"}}},
                                       max_tokens=200, images=[("image/png", big)])
    assert json.loads(text) == {"answer": "7"}
    content = sent["body"]["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[0]["source"]["media_type"] == "image/png"
    assert content[1] == {"type": "text", "text": "Read the chart."}
    with pytest.raises(pp.PlannerError, match="PNG or JPEG"):
        provider.complete_json_text("x", {"type": "object"}, max_tokens=200, images=[("image/gif", "AAAA")])
    plain = provider.complete_json_text("x", {"type": "object", "properties": {"answer": {"type": "string"}}},
                                        max_tokens=200)
    assert json.loads(plain) == {"answer": "7"} and sent["body"]["messages"][0]["content"] == "x"

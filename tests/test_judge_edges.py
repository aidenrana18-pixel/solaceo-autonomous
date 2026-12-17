"""judge: prompt versions, Ollama retries with a stub provider (no network), environment resolution."""
from __future__ import annotations

import json

import pytest

from solaceo_autonomous import judge as jm
from solaceo_autonomous import planner_provider


class StubProvider:
    model, provider_id = "judge-model", "ollama:judge-model"

    def __init__(self, replies, digest="d" * 64):
        self.replies, self.digest = list(replies), digest

    def health(self):
        return {"model_available": True}

    def _post(self, path, body, timeout=None):
        return {"models": [{"name": "judge-model:latest", "digest": self.digest}]}

    def complete_json_text(self, prompt, schema, **k):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def test_unknown_prompt_versions() -> None:
    with pytest.raises(ValueError):
        jm.build_prompt(["hi"], version="p999")
    with pytest.raises(ValueError):
        jm.OllamaJudge(StubProvider([]), prompt_version="p999")


def test_ollama_judge_retries_then_fails(monkeypatch) -> None:
    monkeypatch.delenv("SOLACEO_JUDGE_MODEL_DIGEST", raising=False)
    judge = jm.OllamaJudge(StubProvider([ValueError("bad"), ValueError("bad"), ValueError("bad")]), retries=2)
    assert judge.judge_id.startswith("ollama:judge-model@dddd")
    with pytest.raises(ValueError, match="after retries"):
        judge.judge(["hello"])


def test_pinned_digest_must_match(monkeypatch) -> None:
    monkeypatch.setenv("SOLACEO_JUDGE_MODEL_DIGEST", "e" * 64)
    with pytest.raises(ValueError, match="digest"):
        jm.OllamaJudge(StubProvider([]))


def test_environment_resolution(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("SOLACEO_JUDGE_MODEL_DIGEST", raising=False)
    monkeypatch.setenv("SOLACEO_JUDGE", "")
    with pytest.raises(ValueError, match="No judge configured"):
        jm.judge_from_environment()
    monkeypatch.setenv("SOLACEO_JUDGE", "ollama")
    monkeypatch.setenv("SOLACEO_JUDGE_PROMPT", "")
    monkeypatch.setenv("SOLACEO_JUDGE_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.setattr(planner_provider.OllamaProposalProvider, "from_project_config",
                        classmethod(lambda cls: StubProvider([json.dumps({"route": "none", "confidence": 0.9})])))
    judge = jm.judge_from_environment()
    assert isinstance(judge, jm.LoggingJudge)

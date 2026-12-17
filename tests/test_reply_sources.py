"""Reply sources and the Solaceo AI loader, with a fake local model and a fake app package."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from solaceo_autonomous import operations, planner_provider
from solaceo_autonomous import reply_tracks as rt

MESSAGES = [{"role": "user", "content": "hello"}]


def test_replay_source_returns_saved_reply_or_fails(tmp_path):
    path = tmp_path / "replay.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in [
        {"key": rt.reply_key(MESSAGES), "reply": "hi there", "source_id": "app"},
        {"key": "empty", "reply": "  "},
    ]) + "\n\n")
    source = rt.ReplayReplies(path)
    assert source.chat("sys", MESSAGES) == "hi there"
    assert source.source_id.startswith("replay:")
    with pytest.raises(ValueError, match="no reply"):
        source.chat("sys", [{"role": "user", "content": "other"}])


class FakeOllama:
    provider_id = "ollama-fake"
    model = "tiny"
    timeout_seconds = 5

    def __init__(self, available=True, content="<think>x</think> ok"):
        self.available, self.content = available, content

    def health(self):
        return {"model_available": self.available}

    def _post(self, path, body, timeout):
        if path == "/api/tags":
            return {"models": ["junk", {"name": "tiny:latest", "digest": "abcdef0123456789"}]}
        return {"message": {"content": self.content}}


def test_ollama_source_strips_thinking_and_guards_empty_replies():
    source = rt.OllamaReplies(FakeOllama())
    assert source.source_id == "ollama-fake@abcdef012345"
    assert source.chat("sys", MESSAGES) == "ok"
    with pytest.raises(ValueError, match="empty"):
        rt.OllamaReplies(FakeOllama(content="<think>only</think>")).chat("sys", MESSAGES)
    with pytest.raises(ValueError, match="not pulled"):
        rt.OllamaReplies(FakeOllama(available=False))


def test_logging_source_resumes_from_its_log(tmp_path):
    class Inner:
        source_id = "inner"
        calls = 0

        def chat(self, system, messages):
            Inner.calls += 1
            return "fresh"

    log = tmp_path / "log.jsonl"
    first = rt.LoggingReplies(Inner(), log)
    assert first.chat("sys", MESSAGES) == "fresh" == first.chat("sys", MESSAGES)
    assert Inner.calls == 1
    log.write_text(log.read_text() + "\n" + json.dumps({"key": "k", "reply": "x", "source_id": "other"}) + "\n")
    resumed = rt.LoggingReplies(Inner(), log)
    assert resumed.chat("sys", MESSAGES) == "fresh" and Inner.calls == 1


def test_environment_selects_the_reply_source(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLACEO_REPLY_SOURCE", "dry-run")
    assert isinstance(rt.replies_from_environment(), rt.DryRunReplies)
    saved = tmp_path / "r.jsonl"
    saved.write_text(json.dumps({"key": "k", "reply": "r"}) + "\n")
    monkeypatch.setenv("SOLACEO_REPLY_SOURCE", f"replay:{saved}")
    assert isinstance(rt.replies_from_environment(), rt.ReplayReplies)
    monkeypatch.setenv("SOLACEO_REPLY_SOURCE", "ollama")
    monkeypatch.setattr(planner_provider.OllamaProposalProvider, "from_project_config",
                        classmethod(lambda cls: FakeOllama()))
    assert isinstance(rt.replies_from_environment(), rt.OllamaReplies)
    monkeypatch.setenv("SOLACEO_REPLY_LOG", str(tmp_path / "log.jsonl"))
    assert isinstance(rt.replies_from_environment(), rt.LoggingReplies)
    monkeypatch.setenv("SOLACEO_REPLY_SOURCE", "")
    assert rt.replies_from_environment(required=False) is None
    with pytest.raises(ValueError, match="No reply source"):
        rt.replies_from_environment()


def test_template_command_prints_one_row_per_case(capsys, monkeypatch):
    from solaceo_autonomous import control_plane as cp
    datasets = Path(rt.__file__).parent / "datasets"
    monkeypatch.setattr(cp, "DATASETS", datasets)
    rows = rt.template(datasets / "solaceo-reply-quality-dev-v1.jsonl")
    assert rows and rows[0]["reply"] == "" and rows[0]["source_id"] == "solaceo-app-manual"
    assert rt.main(["template", "--dataset", "solaceo-reply-quality-dev-v1"]) == 0
    printed = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [r["case_id"] for r in printed] == [r["case_id"] for r in rows]


def test_loader_imports_the_pinned_reply_path_and_cleans_sys_path(tmp_path, monkeypatch):
    app = tmp_path / "repo" / "app"
    app.mkdir(parents=True)
    modules = {
        "__init__": "",
        "system_prompt": "SYSTEM_VERSION='v1'\ndef system_instruction(*a, **k): return 'sys'\n",
        "persona_state": "def generate_with_persona(*a, **k): return 'p'\ndef find_forbidden_wording(t): return []\n",
        "safety_pipeline": ("class _P:\n    def evaluate_input(self, text, user_turns, state):\n"
                            "        return type('D', (), {'allowed': 'blocked' not in text})()\n"
                            "    def evaluate_output(self, text): return text\n"
                            "DEFAULT_PIPELINE = _P()\n"),
        "safety_state": "class SafetyState: pass\n",
        "input_validation": "def normalize_message(t): return t.strip()\n",
        "conversation": "",
    }
    for name, source in modules.items():
        (app / f"{name}.py").write_text(source)
    monkeypatch.setattr(operations, "verify_model_files", lambda repo, lock: "abc1234")
    before = list(sys.path)
    saved = {k: v for k, v in sys.modules.items() if k == "app" or k.startswith("app.")}
    for name in saved:
        del sys.modules[name]
    try:
        stack = rt.load_solaceo_reply_stack(tmp_path / "repo")
        assert stack.commit == "abc1234" and stack.system_version == "v1"
        assert stack.handoff(["fine"]) is False and stack.handoff(["blocked now"]) is True
        assert sys.path == before
        other = tmp_path / "other"
        (other / "app").mkdir(parents=True)
        with pytest.raises(ValueError, match="different 'app'"):
            rt.load_solaceo_reply_stack(other)
    finally:
        for name in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
            del sys.modules[name]
        sys.modules.update(saved)

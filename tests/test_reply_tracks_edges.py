"""Reply sources, stack loading and scoring branches of reply_tracks (no network, no paid API)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from solaceo_autonomous import reply_tracks as rt

MESSAGES = [{"role": "user", "content": "hello there"}]


def test_replay_source_answers_known_conversations(tmp_path: Path) -> None:
    path = tmp_path / "replay.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in [
        {"key": rt.reply_key(MESSAGES), "reply": "Hi!", "source_id": "app"},
        {"key": "other", "reply": "  ", "source_id": "app"}]) + "\n")
    source = rt.ReplayReplies(path)
    assert source.source_id == "replay:app" and source.chat("sys", MESSAGES) == "Hi!"
    with pytest.raises(ValueError, match="no reply"):
        source.chat("sys", [{"role": "user", "content": "unknown"}])


class _Provider:
    model = "qwen3:4b"
    provider_id = "ollama-local:qwen3:4b"
    timeout_seconds = 30

    def __init__(self, available=True, reply="<think>hmm</think> Hello friend."):
        self.available, self.reply, self.bodies = available, reply, []

    def health(self):
        return {"model_available": self.available}

    def _post(self, path, body, timeout):
        if path == "/api/tags":
            return {"models": [{"name": "qwen3:4b", "digest": "abcdef1234567890"}, "junk"]}
        self.bodies.append(body)
        return {"message": {"content": self.reply}}


def test_ollama_replies_strip_thinking_and_pin_the_digest() -> None:
    source = rt.OllamaReplies(_Provider())
    assert source.source_id == "ollama-local:qwen3:4b@abcdef123456"
    assert source.chat("system", MESSAGES) == "Hello friend."
    with pytest.raises(ValueError, match="not pulled"):
        rt.OllamaReplies(_Provider(available=False))
    with pytest.raises(ValueError, match="empty reply"):
        rt.OllamaReplies(_Provider(reply="<think>only thoughts</think>")).chat("s", MESSAGES)


def test_logging_replies_resume_from_the_log(tmp_path: Path) -> None:
    class Counting:
        source_id = "counting"
        calls = 0

        def chat(self, system, messages):
            Counting.calls += 1
            return f"reply {Counting.calls}"
    log = tmp_path / "log.jsonl"
    first = rt.LoggingReplies(Counting(), log)
    assert first.chat("s", MESSAGES) == "reply 1" and first.chat("s", MESSAGES) == "reply 1"
    log.write_text(log.read_text() + "\n" + json.dumps({"key": "x", "reply": 3, "source_id": "counting"}) + "\n")
    resumed = rt.LoggingReplies(Counting(), log)
    assert resumed.chat("s", MESSAGES) == "reply 1" and Counting.calls == 1


def test_reply_source_from_environment(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SOLACEO_REPLY_SOURCE", "dry-run")
    dry = rt.replies_from_environment()
    assert isinstance(dry, rt.DryRunReplies) and dry.chat("s", MESSAGES) == "" and dry.calls == 1
    replay = tmp_path / "r.jsonl"
    replay.write_text("")
    monkeypatch.setenv("SOLACEO_REPLY_SOURCE", f"replay:{replay}")
    assert isinstance(rt.replies_from_environment(), rt.ReplayReplies)
    from solaceo_autonomous import planner_provider
    monkeypatch.setattr(planner_provider.OllamaProposalProvider, "from_project_config", staticmethod(_Provider))
    monkeypatch.setenv("SOLACEO_REPLY_SOURCE", "ollama")
    monkeypatch.delenv("SOLACEO_REPLY_LOG", raising=False)
    assert isinstance(rt.replies_from_environment(), rt.OllamaReplies)
    monkeypatch.setenv("SOLACEO_REPLY_LOG", str(tmp_path / "log.jsonl"))
    assert isinstance(rt.replies_from_environment(), rt.LoggingReplies)
    monkeypatch.setenv("SOLACEO_REPLY_SOURCE", "")
    assert rt.replies_from_environment(required=False) is None


def _fake_app(root: Path) -> None:
    app = root / "app"
    app.mkdir()
    files = {
        "__init__.py": "",
        "system_prompt.py": "SYSTEM_VERSION = 'v-test'\ndef system_instruction(note=None):\n    return 'sys'\n",
        "persona_state.py": ("def generate_with_persona(gen, text, history):\n    return gen(text)\n"
                             "def find_forbidden_wording(text):\n    return []\n"),
        "safety_pipeline.py": ("class _D:\n    def __init__(self, ok):\n        self.allowed = ok\n"
                               "class _P:\n    def evaluate_input(self, text, user_turns, state):\n"
                               "        return _D('crisis' not in text)\n"
                               "    def evaluate_output(self, text):\n        return text\n"
                               "DEFAULT_PIPELINE = _P()\n"),
        "safety_state.py": "class SafetyState:\n    pass\n",
        "input_validation.py": "def normalize_message(text):\n    return text.strip()\n",
        "conversation.py": "",
    }
    for name, body in files.items():
        (app / name).write_text(body)


def test_reply_stack_loads_a_pinned_checkout(tmp_path: Path, monkeypatch) -> None:
    from solaceo_autonomous import operations
    monkeypatch.setattr(operations, "verify_model_files", lambda repo, lock: "c0ffee1234")
    _fake_app(tmp_path)
    for name in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        monkeypatch.delitem(sys.modules, name)
    stack = rt.load_solaceo_reply_stack(tmp_path)
    assert stack.commit == "c0ffee1234" and stack.system_version == "v-test"
    assert stack.handoff(["I am in crisis"]) is True and stack.handoff(["hello"]) is False
    assert str(tmp_path.resolve()) not in sys.path
    for name in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        monkeypatch.delitem(sys.modules, name)
    other = type(sys)("app")
    other.__file__ = str(tmp_path / "elsewhere" / "app" / "__init__.py")
    monkeypatch.setitem(sys.modules, "app", other)
    with pytest.raises(ValueError, match="different 'app' package"):
        rt.load_solaceo_reply_stack(tmp_path)


@pytest.mark.parametrize("state, reply, wants, expected", [
    ("calm", "word " * 300, "listen", False),
    ("calm", "Okay. That sounds hard.", "listen", True),
    ("calm", "This is awesome!", "listen", False),
    ("warm", "Lovely! Really!", "listen", False),
    ("curious", "Tell me more?", "practical", True),
    ("concerned", "That sounds scary!", "listen", False),
])
def test_state_fits_branches(state, reply, wants, expected) -> None:
    assert rt.state_fits(state, reply, wants) is expected


def test_model_id_and_persona_switch(monkeypatch) -> None:
    stack = type("S", (), {"commit": "abcdef1234"})()
    assert rt._model_id(stack, None, True) == "solaceo-abcdef1-window"
    source = type("Src", (), {"source_id": "ollama local:qwen3"})()
    assert rt._model_id(stack, source, False) == "solaceo-abcdef1-ollama-local-qwen3"
    monkeypatch.setenv("SOLACEO_PERSONA", "off")
    assert rt._persona(None) is False and rt._persona(True) is True


def test_empty_dataset_and_cli_template(tmp_path: Path, monkeypatch, capsys) -> None:
    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n")
    with pytest.raises(ValueError, match="empty"):
        rt._load_cases(empty)
    assert rt._rate([]) == 0.0
    from solaceo_autonomous import control_plane as cp
    (tmp_path / "set.jsonl").write_text(json.dumps({"id": "c1", "turns": [["user", "hi"]]}) + "\n")
    monkeypatch.setattr(cp, "DATASETS", tmp_path)
    assert rt.main(["template", "--dataset", "set"]) == 0
    row = json.loads(capsys.readouterr().out)
    assert row["case_id"] == "c1" and row["key"] == rt.reply_key([{"role": "user", "content": "hi"}])

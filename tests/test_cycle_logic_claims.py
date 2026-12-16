from __future__ import annotations

from typing import Any

import pytest

from solaceo_autonomous import agent_brain as brain
from solaceo_autonomous.claim_schema import SCHEMA_VERSION as V


def c(mode: str, payload: dict) -> dict:
    return {"schema": V, "mode": mode, "payload": payload}


GOOD = c("entailment", {"premises": [["implies", "p", "q"], "p"], "conclusion": "q", "claim": "entails"})
BAD = c("entailment", {"premises": [["implies", "p", "q"], "q"], "conclusion": "p", "claim": "entails"})
PROB = c("posterior", {"prior": {"a": "1/2", "b": "1/2"}, "likelihood": {"a": "1", "b": "0"},
                       "posterior": {"a": "1", "b": "0"}})


def test_off_by_default_and_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOLACEO_VERIFY_CLAIMS", raising=False)
    monkeypatch.setattr(brain, "_setting", lambda name, default="": default)
    assert brain.verify_logic_claims([GOOD]) is None
    assert brain.verify_logic_claims(None, enabled=True) is None
    assert brain.verify_logic_claims([], enabled=True) is None


def test_logic_only_and_never_a_silent_pass() -> None:
    out = brain.verify_logic_claims([GOOD, BAD, PROB, "junk"], enabled=True)
    assert [o["status"] for o in out] == ["verified", "refuted", "skipped_mode", "skipped_mode"]
    assert brain.verify_logic_claims({"not": "a list"}, enabled=True)[0]["status"] == "unverifiable"
    assert brain._claim_summary(out) == " Logic claims: refuted=1, skipped_mode=2, verified=1."


def test_cycle_attaches_verdicts_and_logs_them(monkeypatch: pytest.MonkeyPatch) -> None:
    class AvailableProvider:
        @classmethod
        def from_project_config(cls) -> "AvailableProvider":
            return cls()

        def health(self) -> dict[str, bool]:
            return {"model_available": True}

    memories: list[dict[str, Any]] = []
    monkeypatch.setattr(brain, "OllamaProposalProvider", AvailableProvider)
    monkeypatch.setattr(brain, "claim_verification_enabled", lambda: True)
    monkeypatch.setattr(brain, "prepare_validated_durable", lambda goal, **kwargs: {
        "status": "awaiting_owner_approval", "package_id": "pkg-001", "reasoning_claims": [GOOD, BAD]})
    monkeypatch.setattr(brain.grounded_memory, "record_memory", lambda **kwargs: memories.append(kwargs))
    decision = {"action": "prepare_and_validate_candidate", "status": "ready_to_work",
                "goal": "Improve bounded research planning."}

    result = brain.execute_one_cycle(decision, provider_choice="local")

    assert [v["status"] for v in result["claim_verification"]] == ["verified", "refuted"]
    assert result["status"] == "awaiting_owner_approval"  # a verdict never changes the cycle outcome
    assert "Logic claims: refuted=1, verified=1." in memories[0]["claim"]


def test_cycle_without_claims_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    class AvailableProvider:
        @classmethod
        def from_project_config(cls) -> "AvailableProvider":
            return cls()

        def health(self) -> dict[str, bool]:
            return {"model_available": True}

    monkeypatch.setattr(brain, "OllamaProposalProvider", AvailableProvider)
    monkeypatch.setattr(brain, "claim_verification_enabled", lambda: True)
    monkeypatch.setattr(brain, "prepare_validated_durable", lambda goal, **kwargs: {"status": "awaiting_owner_approval"})
    monkeypatch.setattr(brain.grounded_memory, "record_memory", lambda **kwargs: None)
    decision = {"action": "prepare_and_validate_candidate", "status": "ready_to_work",
                "goal": "Improve bounded research planning."}
    assert "claim_verification" not in brain.execute_one_cycle(decision, provider_choice="local")

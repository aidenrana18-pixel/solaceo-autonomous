"""Model adapters. Every arm of a comparison uses the same frozen model through one adapter."""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from ..planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider, PlannerError
from .core import InfraError


class ModelFailure(Exception):
    """The model answered but the answer is unusable (graded as a failure, never retried)."""

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


@dataclass(frozen=True)
class Reply:
    text: str
    input_tokens: int
    output_tokens: int
    usd: Decimal


class Model(Protocol):
    model_id: str
    paid: bool

    def estimate(self, prompt: str, max_tokens: int) -> Decimal: ...

    def complete(self, prompt: str, schema: dict[str, Any], max_tokens: int,
                 images: list[tuple[str, str]] | None = None) -> Reply: ...


class ClaudeModel:
    """claude-haiku-5-5 through the repository's budget-capped Messages adapter."""

    paid = True

    def __init__(self, api_key: str):
        self._key = api_key
        self.model_id = CHEAPEST_CLAUDE_MODEL

    @classmethod
    def from_env_file(cls, path: Path) -> ClaudeModel:
        for line in Path(path).read_text().splitlines():
            if line.startswith("ANTHROPIC_API_KEY="):
                return cls(line.split("=", 1)[1].strip().strip("'\""))
        raise InfraError("ANTHROPIC_API_KEY is not in the env file")

    def estimate(self, prompt: str, max_tokens: int) -> Decimal:
        return ClaudeCodingProvider._estimate_request_cost(len(prompt.encode()) + 4096, max_tokens)

    def complete(self, prompt: str, schema: dict[str, Any], max_tokens: int,
                 images: list[tuple[str, str]] | None = None) -> Reply:
        provider = ClaudeCodingProvider(self._key, self.model_id, run_budget_usd=Decimal("0.50"))
        try:
            extra = {"images": images} if images else {}
            text = provider.complete_json_text(prompt, schema, max_tokens=max_tokens, **extra)
        except PlannerError as exc:
            detail = str(exc)
            if "output limit" in detail:
                raise _charged(ModelFailure("output_limit"), provider) from None
            if "refused" in detail:
                raise _charged(ModelFailure("refusal"), provider) from None
            if "HTTP" in detail or "request failed" in detail:
                raise _charged(InfraError(detail), provider) from None
            raise _charged(ModelFailure("invalid_response"), provider) from None
        return Reply(text, provider.input_tokens, provider.output_tokens, provider.spent_usd)


def _charged(exc: Exception, provider: ClaudeCodingProvider) -> Exception:
    exc.usd = provider.spent_usd  # type: ignore[attr-defined]
    exc.input_tokens = provider.input_tokens  # type: ignore[attr-defined]
    exc.output_tokens = provider.output_tokens  # type: ignore[attr-defined]
    return exc


class ScriptedModel:
    """Free, deterministic stand-in used only for integration and acceptance checks.

    ``respond(prompt, schema)`` returns a Python value that is serialized as the reply. Results
    produced with it are marked integration-only and never count as benchmark evidence.
    """

    paid = False

    def __init__(self, respond: Callable[[str, dict[str, Any]], Any], *, model_id: str = "scripted-integration",
                 infra_failures: dict[str, int] | None = None, usd_per_call: Decimal = Decimal(0)):
        self.model_id = model_id
        self._respond = respond
        self._failures = dict(infra_failures or {})
        self.usd_per_call = usd_per_call
        self.calls = 0

    def estimate(self, prompt: str, max_tokens: int) -> Decimal:
        return self.usd_per_call

    def complete(self, prompt: str, schema: dict[str, Any], max_tokens: int,
                 images: list[tuple[str, str]] | None = None) -> Reply:
        self.calls += 1
        for marker, remaining in self._failures.items():
            if remaining and marker in prompt:
                self._failures[marker] = remaining - 1
                error = InfraError("injected transport failure")
                error.usd = Decimal(0)  # type: ignore[attr-defined]
                raise error
        value = self._respond(prompt, schema)
        if isinstance(value, ModelFailure):
            value.usd = self.usd_per_call  # type: ignore[attr-defined]
            raise value
        return Reply(json.dumps(value), len(prompt) // 4, 10, self.usd_per_call)

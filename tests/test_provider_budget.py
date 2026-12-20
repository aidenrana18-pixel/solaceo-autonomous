"""Deterministic tests for the bounded Anthropic transport and spend accounting."""
from __future__ import annotations

import io
import json
import urllib.error
from decimal import Decimal

import pytest

from solaceo_autonomous.planner_provider import (
    CHEAPEST_CLAUDE_MODEL,
    CLAUDE_MAX_PROMPT_BYTES,
    ClaudeCodingProvider,
)
from solaceo_autonomous.research_planner import PlannerError


def _provider(*, budget: str = "5.00") -> ClaudeCodingProvider:
    return ClaudeCodingProvider("k" * 32, CHEAPEST_CLAUDE_MODEL,
                                run_budget_usd=Decimal(budget))


def _envelope(*, usage=None, stop_reason="end_turn", content=...) -> bytes:
    return json.dumps({
        "usage": usage if usage is not None else {"input_tokens": 100, "output_tokens": 40},
        "stop_reason": stop_reason,
        "content": ([{"type": "text", "text": "{\"ok\":true}"}]
                    if content is ... else content),
    }).encode("utf-8")


class _Response:
    status = 200

    def __init__(self, body: bytes, status: int = 200):
        self.body = body
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _limit: int) -> bytes:
        return self.body


def test_claude_provider_constructor_enforces_budget_model_and_bounds():
    for key, model, timeout, budget in (
        ("short", CHEAPEST_CLAUDE_MODEL, 180, "5.00"),
        ("k" * 32, "claude-opus", 180, "5.00"),
        ("k" * 32, CHEAPEST_CLAUDE_MODEL, 9, "5.00"),
        ("k" * 32, CHEAPEST_CLAUDE_MODEL, 180, "5.01"),
        ("k" * 32, CHEAPEST_CLAUDE_MODEL, 180, "NaN"),
    ):
        with pytest.raises(PlannerError):
            ClaudeCodingProvider(key, model, timeout_seconds=timeout, run_budget_usd=budget)


def test_claude_config_reads_project_settings_without_exposing_key(monkeypatch):
    from solaceo_autonomous import planner_provider

    configured = {
        "ANTHROPIC_API_KEY": "a" * 40,
        "SOLACEO_CLAUDE_MODEL": CHEAPEST_CLAUDE_MODEL,
        "SOLACEO_CLAUDE_TIMEOUT": "120",
        "SOLACEO_CLAUDE_RUN_BUDGET_USD": "1.25",
    }
    monkeypatch.setattr(planner_provider, "_setting", lambda key, default="": configured.get(key, default))
    provider = ClaudeCodingProvider.from_project_config()
    assert provider.timeout_seconds == 120
    assert provider.run_budget_usd == Decimal("1.25")
    assert provider.provider_id == f"anthropic-claude:{CHEAPEST_CLAUDE_MODEL}"
    assert "a" * 40 not in repr(provider.budget_report())


def test_claude_cost_estimates_and_actual_usage_are_bounded():
    low = ClaudeCodingProvider._estimate_request_cost(1000, 1000)
    high = ClaudeCodingProvider._estimate_request_cost(101_000, 1000)
    assert low == (Decimal(1000) * Decimal("0.10") + Decimal(1000) * Decimal("0.50")) / Decimal(1_000_000)
    assert high == (Decimal(101_000) * Decimal("0.50") + Decimal(1000) * Decimal("2.50")) / Decimal(1_000_000)
    with pytest.raises(PlannerError, match="prompt size limit"):
        ClaudeCodingProvider._estimate_request_cost(CLAUDE_MAX_PROMPT_BYTES + 16_001, 128)
    actual, input_tokens, output_tokens = ClaudeCodingProvider._actual_request_cost(
        {"input_tokens": 101_000, "output_tokens": 12}
    )
    assert actual > 0 and (input_tokens, output_tokens) == (101_000, 12)
    for usage in (None, [], {"input_tokens": True, "output_tokens": 1},
                  {"input_tokens": -1, "output_tokens": 0},
                  {"input_tokens": 0, "output_tokens": 1.5}):
        with pytest.raises(PlannerError, match="usage"):
            ClaudeCodingProvider._actual_request_cost(usage)


def test_claude_api_schema_removes_unsupported_constraints_recursively():
    schema = {
        "type": "object", "minLength": 1,
        "properties": {
            "name": {"type": "string", "minLength": 1, "maxLength": 20},
            "items": {"type": "array", "minItems": 2, "maxItems": 10,
                       "items": {"type": "object", "minimum": 1}},
        },
    }
    transformed = ClaudeCodingProvider._api_schema(schema)
    assert transformed["additionalProperties"] is False
    assert "minLength" not in transformed["properties"]["name"]
    assert "maxLength" not in transformed["properties"]["name"]
    assert "minItems" not in transformed["properties"]["items"]
    assert "maxItems" not in transformed["properties"]["items"]
    assert transformed["properties"]["items"]["items"]["additionalProperties"] is False
    assert "minimum" not in transformed["properties"]["items"]["items"]


def test_claude_success_sends_schema_request_and_records_actual_spend(monkeypatch):
    from solaceo_autonomous import planner_provider

    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return _Response(_envelope())

    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", fake_urlopen)
    provider = _provider()
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}},
              "required": ["ok"], "additionalProperties": False}
    result = provider.complete_json_text("return JSON", schema, max_tokens=256)
    request = captured["request"]
    body = json.loads(request.data.decode("utf-8"))
    assert result == "{\"ok\":true}"
    assert request.full_url == "https://api.anthropic.com/v1/messages"
    assert request.get_header("X-api-key") == "k" * 32
    assert request.get_header("Anthropic-version") == "2023-06-01"
    assert captured["timeout"] == 180
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert "tools" not in body
    assert provider.budget_report()["input_tokens"] == 100
    assert provider.budget_report()["output_tokens"] == 40
    assert provider.spent_usd == Decimal("0.00003")


def test_claude_rejects_bad_prompt_and_output_budgets_before_dispatch(monkeypatch):
    from solaceo_autonomous import planner_provider

    called = False

    def fake_urlopen(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError("network must not be called")

    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", fake_urlopen)
    provider = _provider()
    for prompt, max_tokens in (("x" * (CLAUDE_MAX_PROMPT_BYTES + 1), 128),
                               ("ok", 127), ("ok", 16_001)):
        with pytest.raises(PlannerError):
            provider.complete_json_text(prompt, {"type": "object"}, max_tokens=max_tokens)
    assert called is False


def test_claude_budget_reserves_before_dispatch_and_stops_next_request(monkeypatch):
    from solaceo_autonomous import planner_provider

    calls = 0

    def fake_urlopen(_request, _timeout):
        nonlocal calls
        calls += 1
        return _Response(_envelope(usage={"input_tokens": 10_000, "output_tokens": 10_000}))

    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", fake_urlopen)
    provider = _provider(budget="0.01")
    with pytest.raises(PlannerError, match="before the request"):
        provider.complete_json_text("x" * 50_000, {"type": "object"}, max_tokens=16_000)
    assert calls == 0
    assert provider.spent_usd == Decimal("0")


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (urllib.error.URLError("offline"), "URLError"),
        (TimeoutError("slow"), "TimeoutError"),
    ],
)
def test_claude_transport_failures_keep_reservation_and_hide_provider_body(monkeypatch, failure, message):
    from solaceo_autonomous import planner_provider

    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", lambda *_args, **_kwargs: (_ for _ in ()).throw(failure))
    provider = _provider()
    with pytest.raises(PlannerError, match=message) as raised:
        provider.complete_json_text("request", {"type": "object"})
    assert provider.spent_usd > 0
    assert "secret" not in str(raised.value) and "private body" not in str(raised.value)


def test_claude_malformed_and_oversized_responses_charge_reservation(monkeypatch):
    from solaceo_autonomous import planner_provider

    provider = _provider()
    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", lambda *_args, **_kwargs: _Response(b"not-json"))
    with pytest.raises(PlannerError, match="structured response"):
        provider.complete_json_text("request", {"type": "object"})
    assert provider.spent_usd > 0

    provider = _provider()
    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", lambda *_args, **_kwargs: _Response(b"x" * (512 * 1024 + 1)))
    with pytest.raises(PlannerError, match="512 KiB"):
        provider.complete_json_text("request", {"type": "object"})
    assert provider.spent_usd > 0


@pytest.mark.parametrize("code", [400, 401, 429, 500, 529])
def test_claude_http_error_responses_charge_nothing_and_hide_provider_body(monkeypatch, code):
    """An HTTP error status means the API generated nothing (e.g. 400 'credit balance is too
    low'), so it must not use up the run budget; campaign 4's cap was spent this way."""
    from solaceo_autonomous import planner_provider

    failure = urllib.error.HTTPError("https://api.anthropic.com/v1/messages", code, "private body", {},
                                     io.BytesIO(b"secret"))
    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", lambda *_args, **_kwargs: (_ for _ in ()).throw(failure))
    provider = _provider()
    with pytest.raises(PlannerError, match=f"HTTP {code}") as raised:
        provider.complete_json_text("request", {"type": "object"})
    assert provider.spent_usd == 0
    assert provider.budget_report()["spent_usd"] == 0
    assert "secret" not in str(raised.value) and "private body" not in str(raised.value)


def test_claude_non_200_and_unclassified_transport_failures_charge_reservation(monkeypatch):
    from solaceo_autonomous import planner_provider

    provider = _provider()
    monkeypatch.setattr(
        planner_provider.urllib.request, "urlopen",
        lambda *_args, **_kwargs: _Response(b"{}", status=503),
    )
    with pytest.raises(PlannerError, match="returned HTTP 503"):
        provider.complete_json_text("request", {"type": "object"})
    assert provider.spent_usd > 0

    provider = _provider()
    monkeypatch.setattr(
        planner_provider.urllib.request, "urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("post-dispatch failure")),
    )
    with pytest.raises(RuntimeError, match="post-dispatch failure"):
        provider.complete_json_text("request", {"type": "object"})
    assert provider.spent_usd > 0


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (_envelope(usage={"input_tokens": 1}), "token usage is invalid"),
        (_envelope(stop_reason="max_tokens"), "output limit"),
        (_envelope(stop_reason="refusal"), "refused"),
        (_envelope(content=[]), "text block"),
        (_envelope(content=[{"type": "tool_use"}]), "no text block"),
        (json.dumps({"usage": {"input_tokens": 2, "output_tokens": 1},
                     "stop_reason": "end_turn"}).encode(), "no content list"),
    ],
)
def test_claude_requires_usage_and_a_text_response(monkeypatch, body, message):
    from solaceo_autonomous import planner_provider

    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", lambda *_args, **_kwargs: _Response(body))
    provider = _provider()
    with pytest.raises(PlannerError, match=message):
        provider.complete_json_text("request", {"type": "object"})
    assert provider.spent_usd > 0

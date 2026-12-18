"""Unit tests for LLM provider adapters, retries, sanitization, and structured output."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from openai import APITimeoutError
from pydantic import BaseModel, SecretStr

from app.config import Settings
from app.exceptions import PaidApiBlockedError, ProviderError
from app.llm.deepseek import DeepSeekProvider
from app.llm.interfaces import ChatMessage, LLMRequest
from app.llm.mock import MockLLMProvider
from app.llm.ollama import OllamaProvider
from app.llm.router import LLMRouter


class _SampleOutput(BaseModel):
    plan: str
    steps: list[str]


def _fake_completion(content: str, prompt_tokens: int = 10, completion_tokens: int = 5) -> object:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        ),
    )


def test_ollama_provider_zero_cost_and_retry_on_timeout() -> None:
    cfg = Settings(_env_file=None, llm_provider="ollama", llm_max_retries=1)
    mock_client = MagicMock()
    req = httpx.Request("POST", "http://localhost:11434/v1/chat/completions")
    mock_client.chat.completions.create.side_effect = [
        APITimeoutError(request=req),
        _fake_completion("Hello from local model", 12, 6),
    ]

    provider = OllamaProvider(cfg, client=mock_client)
    resp = provider.complete(
        LLMRequest(messages=[ChatMessage(role="user", content="Hi")], model="qwen2.5-coder:7b")
    )
    assert resp.content == "Hello from local model"
    assert resp.estimated_cost_usd == 0.0
    assert resp.cost_unknown is False
    assert resp.usage.total_tokens == 18
    assert mock_client.chat.completions.create.call_count == 2


def test_deepseek_provider_blocks_when_paid_api_disabled() -> None:
    cfg = Settings(_env_file=None, llm_provider="ollama", allow_paid_api=False)
    provider = DeepSeekProvider(cfg, client=MagicMock())
    with pytest.raises(PaidApiBlockedError):
        provider.complete(
            LLMRequest(messages=[ChatMessage(role="user", content="Hi")], model="deepseek-chat")
        )


def test_deepseek_marks_cost_unknown_when_pricing_not_configured() -> None:
    cfg = Settings(
        _env_file=None,
        llm_provider="deepseek",
        allow_paid_api=True,
        deepseek_api_key=SecretStr("sk-test-1234567890123"),
        max_api_budget_usd=1.0,
    )
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _fake_completion("ok", 1000, 500)

    provider = DeepSeekProvider(cfg, client=mock_client)
    resp = provider.complete(
        LLMRequest(messages=[ChatMessage(role="user", content="Hi")], model="deepseek-chat")
    )
    assert resp.cost_unknown is True
    assert resp.estimated_cost_usd is None


def test_deepseek_calculates_cost_when_pricing_configured() -> None:
    cfg = Settings(
        _env_file=None,
        llm_provider="deepseek",
        allow_paid_api=True,
        deepseek_api_key=SecretStr("sk-test-1234567890123"),
        deepseek_input_cost_per_1m_usd=0.27,
        deepseek_output_cost_per_1m_usd=1.10,
        max_api_budget_usd=1.0,
    )
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _fake_completion("ok", 1_000_000, 1_000_000)

    provider = DeepSeekProvider(cfg, client=mock_client)
    resp = provider.complete(
        LLMRequest(messages=[ChatMessage(role="user", content="Hi")], model="deepseek-chat")
    )
    assert resp.cost_unknown is False
    assert resp.estimated_cost_usd == pytest.approx(1.37)


def test_router_sanitizes_secrets_and_caches_responses() -> None:
    cfg = Settings(_env_file=None, llm_provider="mock", max_llm_calls_per_task=5)
    mock_provider = MockLLMProvider(
        responder=lambda _r: '```json\n{"plan": "Use router", "steps": ["a", "b"]}\n```'
    )
    router = LLMRouter(cfg, provider=mock_provider)

    msg = ChatMessage(
        role="user",
        content="OPENAI_API_KEY=supersecretvalue123 and sk-abcdefghijklmnopqrstuvwxyz",
    )
    parsed1, resp1 = router.complete_structured(
        agent_name="architect",
        messages=[msg],
        schema=_SampleOutput,
    )
    parsed2, resp2 = router.complete_structured(
        agent_name="architect",
        messages=[msg],
        schema=_SampleOutput,
    )

    assert parsed1.plan == "Use router"
    assert parsed2.steps == ["a", "b"]
    assert resp1.cached is False
    assert resp2.cached is True
    assert router.tracker.calls_used == 1
    sent_text = mock_provider.requests[0].messages[0].content
    assert "supersecretvalue123" not in sent_text
    assert "sk-abcdefghijklmnopqrstuvwxyz" not in sent_text
    assert "[REDACTED]" in sent_text


def test_structured_output_raises_provider_error_on_invalid_json() -> None:
    cfg = Settings(_env_file=None, llm_provider="mock")
    bad_provider = MockLLMProvider(responder=lambda _r: "not json at all")
    router = LLMRouter(cfg, provider=bad_provider)
    with pytest.raises(ProviderError, match="Structured output validation failed"):
        router.complete_structured(
            agent_name="manager",
            messages=[ChatMessage(role="user", content="Plan")],
            schema=_SampleOutput,
        )

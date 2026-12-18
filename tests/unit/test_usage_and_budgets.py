"""Unit tests for token usage tracking and strict backend budget enforcement."""

from unittest.mock import MagicMock

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.exceptions import BudgetExceededError, PaidApiBlockedError
from app.llm.deepseek import DeepSeekProvider
from app.llm.interfaces import ChatMessage, LLMResponse, TokenUsageMetrics
from app.llm.mock import MockLLMProvider
from app.llm.router import LLMRouter
from app.llm.usage_tracker import UsageTracker


def test_budget_blocks_paid_provider_in_local_only_mode() -> None:
    cfg = Settings(_env_file=None, llm_provider="ollama", allow_paid_api=False)
    tracker = UsageTracker.from_settings(cfg)
    with pytest.raises(PaidApiBlockedError):
        tracker.assert_can_call(is_paid_provider=True, provider_name="deepseek")


def test_max_llm_calls_per_task_enforced() -> None:
    cfg = Settings(_env_file=None, llm_provider="mock", max_llm_calls_per_task=2)
    provider = MockLLMProvider(responder=lambda _r: "ok")
    router = LLMRouter(cfg, provider=provider)

    router.complete(
        agent_name="manager",
        messages=[ChatMessage(role="user", content="call 1")],
        use_cache=False,
    )
    router.complete(
        agent_name="architect",
        messages=[ChatMessage(role="user", content="call 2")],
        use_cache=False,
    )
    with pytest.raises(BudgetExceededError, match="Maximum LLM calls per task reached"):
        router.complete(
            agent_name="developer",
            messages=[ChatMessage(role="user", content="call 3")],
            use_cache=False,
        )


def test_max_api_budget_usd_stops_further_calls() -> None:
    cfg = Settings(
        _env_file=None,
        llm_provider="deepseek",
        allow_paid_api=True,
        deepseek_api_key=SecretStr("sk-test-1234567890123"),
        deepseek_input_cost_per_1m_usd=1.0,
        deepseek_output_cost_per_1m_usd=1.0,
        max_api_budget_usd=0.05,
        max_llm_calls_per_task=10,
    )
    tracker = UsageTracker.from_settings(cfg)
    # First call consumes $0.06 > $0.05 -> raises BudgetExceededError
    with pytest.raises(BudgetExceededError, match="API spending limit exceeded"):
        tracker.record_response(
            agent_name="developer",
            response=LLMResponse(
                content="code",
                model="deepseek-chat",
                provider="deepseek",
                usage=TokenUsageMetrics(
                    input_tokens=30_000, output_tokens=30_000, total_tokens=60_000
                ),
                estimated_cost_usd=0.06,
                cost_unknown=False,
            ),
        )


def test_zero_usd_budget_blocks_paid_provider_calls() -> None:
    cfg = Settings(
        _env_file=None,
        llm_provider="deepseek",
        allow_paid_api=True,
        deepseek_api_key=SecretStr("sk-test-1234567890123"),
        max_api_budget_usd=0.0,
    )
    router = LLMRouter(cfg, provider=DeepSeekProvider(cfg, client=MagicMock()))
    with pytest.raises(BudgetExceededError, match="Maximum API budget reached"):
        router.complete(
            agent_name="manager",
            messages=[ChatMessage(role="user", content="hello")],
        )
